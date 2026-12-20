// Configs-kluis (backlog 122): laden, ontsleutelen en versleuteld terugschrijven. Alles wat de
// server krijgt, gaat eerst door encryptText met de user key van de ontgrendelde kluis; het id zit
// mee in de versleutelde inhoud, zodat de server twee bestanden niet ongemerkt kan omwisselen.

import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, api, mutationHeaders } from "../api/client";
import { decryptText, encryptText, type UserKey } from "../vault/crypto";
import { MAX_CONTENT, parseConfigDoc, type ConfigDoc, type ConfigFile } from "./model";
import { t } from "../i18n";

const BASE = "/api/v1/me/configs";

interface EncryptedConfig {
  id: string;
  content: string;
  revision: number;
  created_at: string;
  updated_at: string;
  deleted_at: string | null;
}

export interface ConfigVersion {
  revision: number;
  saved_at: string;
  doc: ConfigDoc;
}

export type SaveResult = { ok: true; file: ConfigFile } | { ok: false; current: ConfigFile };

export class TooLargeError extends Error {
  constructor() {
    super(t("configsUi.store.thisFileIsTooBig"));
  }
}

async function openDoc(content: string, id: string, key: UserKey): Promise<ConfigDoc> {
  const doc = parseConfigDoc(await decryptText(content, key));
  if (doc.id !== id) throw new Error(t("configsUi.store.thisContentBelongsToAnother"));
  return { ...doc, id };
}

async function open(e: EncryptedConfig, key: UserKey): Promise<ConfigFile> {
  const doc = await openDoc(e.content, e.id, key);
  return { ...doc, revision: e.revision, created_at: e.created_at, updated_at: e.updated_at, deleted_at: e.deleted_at };
}

export async function seal(doc: ConfigDoc, key: UserKey): Promise<string> {
  const { v, id, kind, path, lang, body } = doc;
  const content = await encryptText(JSON.stringify({ v, id, kind, path, lang, body }), key);
  if (content.length > MAX_CONTENT) throw new TooLargeError();
  return content;
}

class ConflictError extends Error {
  constructor(public current: EncryptedConfig) {
    super(t("configsUi.store.changedElsewhereInTheMeantime"));
  }
}

/** PUT met de 409-body erbij (de gewone client geeft enkel de foutmelding door). */
async function fetchPut(path: string, body: unknown): Promise<EncryptedConfig> {
  const res = await fetch(path, {
    method: "PUT",
    headers: { Accept: "application/json", "Content-Type": "application/json", ...mutationHeaders() },
    credentials: "same-origin",
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (res.status === 409 && data.current) throw new ConflictError(data.current as EncryptedConfig);
  if (!res.ok) throw new ApiError(res.status, data.error ?? "error", typeof data.detail === "string" ? data.detail : res.statusText);
  return data as EncryptedConfig;
}

/** Pakjes voor /import: hoogstens 200 bestanden en ~900 kB per aanvraag (nginx: 1 MiB). */
export function batches<T extends { content: string }>(items: T[], maxBytes = 900_000, maxCount = 200): T[][] {
  const out: T[][] = [];
  let cur: T[] = [];
  let size = 0;
  for (const item of items) {
    const n = item.content.length + 64;
    if (cur.length && (size + n > maxBytes || cur.length >= maxCount)) {
      out.push(cur);
      cur = [];
      size = 0;
    }
    cur.push(item);
    size += n;
  }
  if (cur.length) out.push(cur);
  return out;
}

/** Wat de browser na een export of import meldt voor de auditlog: enkel aantallen (backlog 130). */
export type TransferReport =
  | { event: "export"; files: number; whole: boolean }
  | { event: "import"; files: number; updated: number; unchanged: number; skipped: number };

/**
 * Melden voor de auditlog. Een fout hier houdt de export of import nooit tegen (zoals bij
 * Bitwarden, dat een export ook achteraf meldt).
 */
export async function reportTransfer(report: TransferReport): Promise<void> {
  try {
    await api.post(`${BASE}/report`, report);
  } catch {
    /* de auditregel ontbreekt dan; de export of import zelf is al gebeurd */
  }
}

export function useConfigsStore(key: UserKey) {
  const [files, setFiles] = useState<Map<string, ConfigFile> | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [unreadable, setUnreadable] = useState(0);
  const ref = useRef(new Map<string, ConfigFile>());
  const queues = useRef(new Map<string, Promise<unknown>>());

  const put = useCallback((list: ConfigFile[]) => {
    const next = new Map(ref.current);
    for (const f of list) next.set(f.id, f);
    ref.current = next;
    setFiles(next);
  }, []);

  const drop = useCallback((id: string) => {
    const next = new Map(ref.current);
    next.delete(id);
    ref.current = next;
    setFiles(next);
  }, []);

  const reload = useCallback(async () => {
    try {
      const enc = await api.get<EncryptedConfig[]>(BASE);
      const results = await Promise.allSettled(enc.map((e) => open(e, key)));
      const ok = results.flatMap((r) => (r.status === "fulfilled" ? [r.value] : []));
      setUnreadable(results.length - ok.length);
      ref.current = new Map(ok.map((f) => [f.id, f]));
      setFiles(ref.current);
      setLoadError(null);
    } catch (e) {
      setLoadError(e);
    }
  }, [key]);

  useEffect(() => {
    void reload();
  }, [reload]);

  /** Acties op hetzelfde bestand na elkaar, zodat revisies niet door elkaar lopen. */
  const serial = useCallback(<T,>(id: string, fn: () => Promise<T>): Promise<T> => {
    const prev = queues.current.get(id) ?? Promise.resolve();
    const run = prev.then(fn, fn);
    queues.current.set(
      id,
      run.catch(() => undefined),
    );
    return run;
  }, []);

  const create = useCallback(
    async (doc: ConfigDoc): Promise<ConfigFile> => {
      const f = await open(await api.post<EncryptedConfig>(BASE, { id: doc.id, content: await seal(doc, key) }), key);
      put([f]);
      return f;
    },
    [key, put],
  );

  /**
   * Veel bestanden tegelijk (een map of zip importeren); `progress` krijgt het aantal bewaarde.
   * Geeft de paden terug die versleuteld te groot werden (veel escapes) en dus niet meekwamen.
   */
  const importMany = useCallback(
    async (docs: ConfigDoc[], progress?: (done: number) => void): Promise<{ done: number; tooLarge: string[] }> => {
      const sealed = [];
      const tooLarge: string[] = [];
      for (const d of docs) {
        try {
          sealed.push({ id: d.id, content: await seal(d, key) });
        } catch (e) {
          if (!(e instanceof TooLargeError)) throw e;
          tooLarge.push(d.path);
        }
      }
      let done = 0;
      for (const batch of batches(sealed)) {
        const created = await api.post<EncryptedConfig[]>(`${BASE}/import`, { files: batch });
        put(await Promise.all(created.map((e) => open(e, key))));
        done += created.length;
        progress?.(done);
      }
      return { done, tooLarge };
    },
    [key, put],
  );

  /** Bewaren op basis van `baseRevision` (de versie die de gebruiker bewerkte). */
  const save = useCallback(
    (doc: ConfigDoc, baseRevision: number): Promise<SaveResult> =>
      serial(doc.id, async () => {
        try {
          const f = await open(await fetchPut(`${BASE}/${doc.id}`, { content: await seal(doc, key), base_revision: baseRevision }), key);
          put([f]);
          return { ok: true as const, file: f };
        } catch (e) {
          if (e instanceof ConflictError) {
            const f = await open(e.current, key);
            put([f]);
            return { ok: false as const, current: f };
          }
          throw e;
        }
      }),
    [key, put, serial],
  );

  /** Een wijziging op de laatst bewaarde versie (hernoemen, verplaatsen); bij een conflict opnieuw. */
  const update = useCallback(
    (id: string, change: (doc: ConfigDoc) => ConfigDoc): Promise<ConfigFile> =>
      serial(id, async () => {
        for (let attempt = 0; attempt < 3; attempt++) {
          const current = ref.current.get(id);
          if (!current) throw new Error(t("configsUi.store.fileNotFound"));
          try {
            const next = change(current);
            const f = await open(await fetchPut(`${BASE}/${id}`, { content: await seal(next, key), base_revision: current.revision }), key);
            put([f]);
            return f;
          } catch (e) {
            if (!(e instanceof ConflictError)) throw e;
            put([await open(e.current, key)]);
          }
        }
        throw new Error(t("configsUi.store.thisFileWasChangedElsewhere"));
      }),
    [key, put, serial],
  );

  const trash = useCallback(
    (id: string) => serial(id, async () => put([await open(await api.post<EncryptedConfig>(`${BASE}/${id}/trash`), key)])),
    [key, put, serial],
  );
  const restore = useCallback(
    (id: string) => serial(id, async () => put([await open(await api.post<EncryptedConfig>(`${BASE}/${id}/restore`), key)])),
    [key, put, serial],
  );
  const remove = useCallback(
    (id: string) =>
      serial(id, async () => {
        await api.delete(`${BASE}/${id}`);
        drop(id);
      }),
    [drop, serial],
  );

  const versions = useCallback(
    async (id: string): Promise<ConfigVersion[]> => {
      const list = await api.get<{ revision: number; content: string; saved_at: string }[]>(`${BASE}/${id}/versions`);
      const out: ConfigVersion[] = [];
      for (const v of list) {
        try {
          out.push({ revision: v.revision, saved_at: v.saved_at, doc: await openDoc(v.content, id, key) });
        } catch {
          // Een versie die niet opent (andere sleutel): overslaan.
        }
      }
      return out;
    },
    [key],
  );

  return { files, loadError, unreadable, reload, create, importMany, save, update, trash, restore, remove, versions };
}
