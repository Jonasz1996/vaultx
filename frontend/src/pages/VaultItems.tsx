// Webkluis: je items bekijken en bewerken in de browser, zoals de webkluis van Vaultwarden.
// Alles wordt in de browser ont- en versleuteld; VaultX ziet enkel versleutelde items.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Suspense, lazy, useEffect, useLayoutEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import type { VaultStatus } from "../api/types";
import { Badge, Card, Empty, ErrorBox, Loading, Modal } from "../components/ui";
import { formatDate } from "../format";
import { decryptText, encryptText, openOrgKey, openPrivateKey, type UserKey } from "../vault/crypto";
import { lockDurationNl, useLockMinutes } from "../vault/lockTimeout";
import {
  GENERATOR_DEFAULTS,
  currentTotp,
  generatePassword,
  generateSecret,
  loadChoice,
  parseTotp,
  passphraseBits,
  saveChoice,
  totpCode,
  type GeneratorChoice,
  type GeneratorOptions,
  type PassphraseOptions,
} from "../vault/generate";
import {
  CIPHER_TYPES,
  FIELD_TYPES,
  IDENTITY_FIELDS,
  attachmentsForOrg,
  cloneItem,
  decryptCipher,
  decryptFolder,
  emptyItem,
  encryptCipher,
  iconDomain,
  launchUrl,
  passkeyLabel,
  setOrgKeys,
  subtitle,
  withPasswordHistory,
  type AttachmentView,
  type CipherType,
  type FolderView,
  type ItemView,
  type OrgView,
  type RawCipher,
  type SyncResponse,
} from "../vault/items";
import { download, type KitNote, kitSheet, makeKit } from "../vault/exportKit";
import { fetchAttachment, uploadAttachment } from "../vault/attachmentFiles";
import {
  LEAKS_KEY,
  analyze,
  checkPwned,
  knownLeaks,
  leakLabel,
  leakcheckDown,
  leakReport,
  unsecuredSites,
  type FreshLeaks,
  type LeakState,
  type Unsecured,
} from "../vault/health";
import { itemForApp } from "../vault/appCoverage";
import { LeakcheckNotice, useSavedLeaks } from "../vault/healthBadges";
import { ROTATE_KINDS, guessKind, rotateBody, withNewPassword, type RotateKind, type RotateOut } from "../vault/rotate";
import { api } from "../api/client";
import { TWOFA_KEY, type TwofaDirectory, type TwofaMatch, twofaCandidates } from "../vault/twofa";
import { useExpiryMarksSync } from "../vault/expiry";
import { TwoFactorRequired, useWebVault, type TwoFactorAnswer } from "../vault/webSession";
import { getAssertion, webAuthnSupported } from "../webauthn";
import { EmergencyBanner, EmergencyDialog } from "../vault/emergency";
import { LoginRequestsBanner } from "../vault/loginRequests";
import { SshKeyEditor, SshLinks, isSshLinkField } from "../vault/sshItem";
import { SHORTCUT_HELP, isTyping, shortcutFor, step } from "../vault/shortcuts";
import { ItemSwitcher } from "../vault/itemSwitcher";
import { RECENT_AFTER_MS, recentItems } from "../vault/quickOpen";
import { PendingMembersBanner, SharedVaultsDialog } from "../vault/sharedVaults";
import { useMe, usePluginOn } from "../api/hooks";
import { useCopy } from "../vault/clipboard";
import { addToHistory } from "../vault/generatorHistory";
import { UsernameInput } from "../vault/usernameInput";
import { prettyCode, useLiveCodes, type LiveCode } from "../vault/liveCodes";
import { VirtualList, type VirtualListHandle } from "../vault/virtualList";

// Exporteren met bijlagen en importeren (backlog 207): apart geladen, enkel als je het opent.
const TransferDialog = lazy(() => import("../vault/transferDialog"));
// Vensters die je zelden opent, laden pas dan (backlog 267): Mijn kluis blijft klein.
const SendsDialog = lazy(() => import("../vault/sendsDialog").then((m) => ({ default: m.SendsDialog })));
const ShareItemDialog = lazy(() => import("../vault/shareItemDialog").then((m) => ({ default: m.ShareItemDialog })));
const AppsDialog = lazy(() => import("../vault/appsDialog").then((m) => ({ default: m.AppsDialog })));
const GeneratorHistoryDialog = lazy(() =>
  import("../vault/generatorHistoryDialog").then((m) => ({ default: m.GeneratorHistoryDialog })),
);

export function WebVault({ status }: { status: VaultStatus }) {
  const { key } = useWebVault();
  if (!key) return <WebUnlock status={status} />;
  return <VaultBrowser userKey={key} />;
}

// --------------------------------------------------------------------------- ontgrendelen

function WebUnlock({ status }: { status: VaultStatus }) {
  const { unlock, unlockWithPasskey, lockReason } = useWebVault();
  // Backlog 264 (plugin kluis-passkey): de lijst is leeg als de plugin uit staat.
  const passkeys = webAuthnSupported() ? (status.unlock_passkeys ?? []) : [];
  const lockAfter = useLockMinutes();
  const [password, setPassword] = useState("");
  const [challenge, setChallenge] = useState<TwoFactorRequired | null>(null);
  const [useCode, setUseCode] = useState(false);
  const [code, setCode] = useState("");
  const [remember, setRemember] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const keyPossible = !!challenge?.securityKey && webAuthnSupported();
  const askCode = !!challenge && (useCode || !keyPossible);

  const attempt = async (answer?: TwoFactorAnswer) => {
    setBusy(true);
    setError(null);
    try {
      await unlock(status, password, answer);
      setPassword("");
      setCode("");
      setChallenge(null);
    } catch (err) {
      if (err instanceof TwoFactorRequired) {
        // Eerste keer: vraag de tweede stap. Daarna: nieuwe challenge, en de fout tonen.
        if (challenge) setError(new Error("Dat werd niet aanvaard. Probeer opnieuw."));
        setChallenge(err);
      } else setError(err);
    } finally {
      setBusy(false);
    }
  };

  const withKey = async () => {
    if (!challenge?.securityKey) return;
    setError(null);
    let answer: Record<string, unknown>;
    try {
      answer = await getAssertion(challenge.securityKey);
    } catch (err) {
      setError(err);
      return;
    }
    await attempt({ securityKey: answer, remember });
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!challenge) await attempt();
    else if (askCode) await attempt({ code, remember });
    else await withKey();
  };

  const withPasskey = async () => {
    setBusy(true);
    setError(null);
    try {
      await unlockWithPasskey(status);
      setPassword("");
      setChallenge(null);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card title="Kluis ontgrendelen">
      <form className="form" style={{ maxWidth: 460 }} onSubmit={submit}>
        {lockReason && <div className="info-box small">{lockReason}</div>}
        <p className="muted small" style={{ margin: 0 }}>
          Je browser leidt je sleutel af uit je master password en ontsleutelt de items zelf; VaultX ziet het
          wachtwoord en de inhoud van je items nooit. Na {lockDurationNl(lockAfter)} zonder activiteit vergrendelt de
          kluis vanzelf (in te stellen onder <em>Apps, apparaten en beveiliging</em>).
        </p>
        <label className="field">
          <span>Master password voor {status.email}</span>
          <input
            type="password"
            autoComplete="current-password"
            autoFocus
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        {challenge && !askCode && (
          <div className="info-box small">
            Bevestig met je beveiligingssleutel of passkey: klik op de knop en raak je YubiKey aan als hij knippert.
          </div>
        )}
        {challenge && !challenge.securityKey && status.security_keys.length > 0 && (
          <div className="info-box small">
            Je beveiligingssleutel werkt enkel op {status.security_keys_rp_id ?? "de domeinnaam van VaultX"}. Hier
            kan je de code uit je authenticator-app of je herstelcode gebruiken.
          </div>
        )}
        {askCode && (
          <label className="field">
            <span>{challenge.authenticator ? "Code uit je authenticator-app of herstelcode" : "Herstelcode"}</span>
            <input
              autoComplete="one-time-code"
              autoFocus
              required
              value={code}
              onChange={(e) => setCode(e.target.value)}
            />
          </label>
        )}
        {challenge && (
          <label className="check">
            <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
            Deze browser 30 dagen onthouden
          </label>
        )}
        <ErrorBox error={error} />
        <div className="form-actions">
          <button className="btn btn-primary" disabled={busy || !password || (askCode && !code)}>
            {busy
              ? challenge
                ? "Controleren…"
                : "Sleutel afleiden…"
              : challenge && !askCode
                ? "Beveiligingssleutel gebruiken"
                : "Ontgrendelen"}
          </button>
          {keyPossible && (
            <button type="button" className="btn btn-ghost" onClick={() => setUseCode(!useCode)}>
              {useCode ? "Toch met mijn sleutel" : "Code of herstelcode gebruiken"}
            </button>
          )}
          {passkeys.length > 0 && !challenge && (
            <button
              type="button"
              className="btn"
              disabled={busy}
              onClick={() => void withPasskey()}
              title={`Gekoppeld: ${passkeys.map((k) => k.name).join(", ")}`}
            >
              Ontgrendelen met een passkey
            </button>
          )}
        </div>
      </form>
    </Card>
  );
}

// --------------------------------------------------------------------------- overzicht

type Filter =
  | { kind: "all" }
  | { kind: "favorites" }
  | { kind: "trash" }
  | { kind: "archive" }
  | { kind: "totp" }
  | { kind: "type"; type: CipherType }
  | { kind: "folder"; id: string | null }
  | { kind: "health"; which: "weak" | "reused" | "pwned" | "twofa" | "unsecured" }
  | { kind: "org"; id: string; collection: string | null };

/** Collecties waar je in mag schrijven (beheerders: alle). */
function writableCollections(org: OrgView) {
  return org.collections.filter((c) => org.manager || !c.readOnly);
}

export interface Decrypted {
  items: ItemView[];
  folders: FolderView[];
  /** Gedeelde kluizen waarvan je de sleutel hebt, met hun collecties. */
  orgs: OrgView[];
  /** Je eigen private key (versleuteld met de user key), om gedeelde kluizen te beheren. */
  privateKey: string | null;
}

/** De organisatiesleutels openen (met je private key) en de collectienamen ontsleutelen. */
async function openOrgs(data: SyncResponse, userKey: UserKey): Promise<OrgView[]> {
  const raw = data.profile?.organizations ?? [];
  const keys = new Map<string, UserKey>();
  if (raw.length && data.profile?.privateKey) {
    const priv = await openPrivateKey(data.profile.privateKey, userKey);
    for (const o of raw) {
      try {
        keys.set(o.id, await openOrgKey(o.key, priv));
      } catch {
        // Een sleutel die niet opent: die organisatie overslaan, de rest van de kluis werkt.
      }
    }
  }
  setOrgKeys(keys);
  const orgs: OrgView[] = [];
  for (const o of raw) {
    const key = keys.get(o.id);
    if (!key) continue;
    const collections = await Promise.all(
      (data.collections ?? [])
        .filter((c) => c.organizationId === o.id)
        .map(async (c) => ({
          id: c.id,
          name: await decryptText(c.name, key).catch(() => "(niet te ontsleutelen)"),
          readOnly: c.readOnly,
        })),
    );
    collections.sort((a, b) => a.name.localeCompare(b.name, "nl"));
    orgs.push({ id: o.id, name: o.name, manager: o.type === 0 || o.type === 1, collections });
  }
  orgs.sort((a, b) => a.name.localeCompare(b.name, "nl"));
  return orgs;
}

export const SYNC_KEY = ["webvault", "sync"];

/** De kluis ophalen en ontsleutelen in deze browser (webkluis, ook voor het inzicht op Mijn kluis). */
export async function loadWebVault(
  request: <T>(method: string, path: string) => Promise<T>,
  userKey: UserKey,
): Promise<Decrypted> {
  const data = await request<SyncResponse>("GET", "/api/sync?excludeDomains=true");
  const orgs = await openOrgs(data, userKey);
  const [folders, items] = await Promise.all([
    Promise.all(data.folders.map((f) => decryptFolder(f, userKey))),
    Promise.all(data.ciphers.map((c) => decryptCipher(c, userKey))),
  ]);
  folders.sort((a, b) => a.name.localeCompare(b.name, "nl"));
  // Eén collator voor alle vergelijkingen: localeCompare met een taal maakt er per vergelijking een,
  // en dat telt bij 5000 items (backlog 190).
  const byName = new Intl.Collator("nl", { sensitivity: "base" });
  items.sort((a, b) => byName.compare(a.name, b.name));
  return { folders, items, orgs, privateKey: data.profile?.privateKey ?? null };
}

function sameFilter(a: Filter, b: Filter): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

function VaultBrowser({ userKey }: { userKey: UserKey }) {
  const healthOn = usePluginOn("wachtwoordgezondheid");
  const twofaOn = usePluginOn("tweestap-mogelijk");
  const inventoryOn = usePluginOn("app-inventaris");
  const sendsOn = usePluginOn("sends");
  const emergencyOn = usePluginOn("noodtoegang");
  const loginRequestsOn = usePluginOn("inloggen-met-apparaat");
  const sharedOn = usePluginOn("gedeelde-kluizen");
  const expiryOn = usePluginOn("verloopoverzicht");
  const codesOn = usePluginOn("verificatiecodes");
  const transferOn = usePluginOn("kluis-export");
  const { request, lock } = useWebVault();
  const qc = useQueryClient();
  const sync = useQuery({
    queryKey: SYNC_KEY,
    queryFn: () => loadWebVault(request, userKey),
    staleTime: 30_000,
    refetchOnWindowFocus: true,
  });
  // Verloopoverzicht: enkel id en vervaldatum van items met vx:verloopt of een kaart doorgeven.
  useExpiryMarksSync(expiryOn ? sync.data?.items : undefined);
  // Ook de gedeelde kluizen (wie wacht op bevestiging) opnieuw ophalen.
  const refresh = () => qc.invalidateQueries({ queryKey: ["webvault"] });

  const [filter, setFilter] = useState<Filter>({ kind: "all" });
  const [search, setSearch] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [editing, setEditing] = useState<ItemView | null>(null);
  // Klonen (backlog 181): de uitleg hoort bij precies dat nieuwe item; elke kloon een eigen editor.
  const [clone, setClone] = useState<{ view: ItemView; notice: string | null; seq: number } | null>(null);
  const [folderDialog, setFolderDialog] = useState<FolderView | "new" | null>(null);
  const [manageOrgs, setManageOrgs] = useState(false);
  const me = useMe();
  const hasOrgs = sharedOn && (me.data?.memberships.length ?? 0) > 0;
  const [kitOpen, setKitOpen] = useState(false);
  const [transfer, setTransfer] = useState<"export" | "import" | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [emergencyOpen, setEmergencyOpen] = useState(false);
  const [sendsOpen, setSendsOpen] = useState(false);
  const [appsOpen, setAppsOpen] = useState(false);
  // Bulkacties (backlog 45): meerdere items tegelijk verplaatsen, weggooien of delen.
  const [picking, setPicking] = useState(false);
  const [picked, setPicked] = useState<Set<string>>(() => new Set());
  // Snelkiezer (Ctrl+O, backlog 163) en de recent geopende items op dit toestel (enkel id's).
  const [switcherOpen, setSwitcherOpen] = useState(false);
  const [recent, setRecent] = useState<string[]>(() => recentItems.load());
  // Recent telt pas als het item even open blijft: j/k door de lijst bewaart niet elk item.
  useEffect(() => {
    if (!selectedId) return;
    const t = setTimeout(() => setRecent(recentItems.push(selectedId)), RECENT_AFTER_MS);
    return () => clearTimeout(t);
  }, [selectedId]);

  const items = useMemo(() => sync.data?.items ?? [], [sync.data]);
  const folders = useMemo(() => sync.data?.folders ?? [], [sync.data]);
  const orgs = useMemo(() => sync.data?.orgs ?? [], [sync.data]);
  const health = useMemo(() => analyze(items), [items]);
  // Backlog 238: logins met een adres op http://, zoals "Unsecured websites" van Bitwarden.
  const unsecured = useMemo(() => unsecuredSites(items), [items]);
  const [fresh, setFresh] = useState<FreshLeaks | null>(null);
  const [pwnedBusy, setPwnedBusy] = useState<string | null>(null);
  const [pwnedError, setPwnedError] = useState<unknown>(null);
  // Backlog 117: de server onthoudt welke items bij de laatste controle gelekt waren (enkel ids).
  const leaks = useSavedLeaks(healthOn);
  const pwned = useMemo(() => knownLeaks(fresh, leaks.data, items), [fresh, leaks.data, items]);
  // Backlog 225: de lijst van 2FA Directory komt van VaultX; deze browser vergelijkt ze met de kluis.
  const directory = useQuery({
    queryKey: TWOFA_KEY,
    enabled: twofaOn,
    queryFn: () => api.get<TwofaDirectory>("/api/v1/tweestap/sites"),
    staleTime: 3_600_000,
  });
  const twofa = useMemo(
    () => (directory.data?.fetched_at ? twofaCandidates(items, directory.data.sites) : null),
    [items, directory.data],
  );
  const refreshDirectory = useMutation({
    mutationFn: () => api.post<TwofaDirectory>("/api/v1/tweestap/vernieuwen"),
    onSuccess: (data) => qc.setQueryData(TWOFA_KEY, data),
  });
  const runPwned = () => {
    setPwnedError(null);
    setPwnedBusy("0");
    const at = new Date().toISOString();
    checkPwned(items, undefined, (d, t) => setPwnedBusy(`${d}/${t}`))
      .then(async (found) => {
        setFresh({ at, found });
        // Enkel welke items gelekt zijn; de server meldt een nieuw lek via ntfy.
        const state = await api.put<LeakState>("/api/v1/password-health/leaks", leakReport(found, health.checked));
        qc.setQueryData(LEAKS_KEY, state);
      })
      .catch((err: unknown) => {
        setPwnedError(err);
        // Webcheck 13/12: niet bereikbaar? Dan weet de server waarom (en controleert ze niet vanzelf).
        if (leakcheckDown(err)) void qc.invalidateQueries({ queryKey: LEAKS_KEY });
      })
      .finally(() => setPwnedBusy(null));
  };
  // Vanzelf hoogstens eens per dag (de server zegt wanneer), op de achtergrond na het ontgrendelen.
  const autoChecked = useRef(false);
  useEffect(() => {
    if (!healthOn || autoChecked.current || !sync.data || !leaks.data?.due || pwnedBusy !== null) return;
    autoChecked.current = true;
    runPwned();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- runPwned is een gewone functie van deze render; autoChecked laat dit maar eens lopen
  }, [healthOn, sync.data, leaks.data, pwnedBusy]);
  // Items met een leesbare TOTP-sleutel: ⏱ in de lijst en `t` (backlog 169).
  const totpIds = useMemo(
    () => new Set(items.filter((i) => i.type === 1 && i.login.totp && parseTotp(i.login.totp)).map((i) => i.id)),
    [items],
  );
  const visible = useMemo(() => {
    const q = search.trim().toLowerCase();
    return items.filter((i) => {
      if (filter.kind === "trash") {
        if (!i.deletedDate) return false;
      } else if (i.deletedDate) return false;
      // Backlog 165: gearchiveerd staat enkel in het archief (en bij gezondheid: het wachtwoord bestaat nog).
      if (filter.kind === "archive") {
        if (!i.archivedDate) return false;
      } else if (i.archivedDate && filter.kind !== "trash" && filter.kind !== "health") return false;
      if (filter.kind === "favorites" && !i.favorite) return false;
      if (filter.kind === "totp" && !totpIds.has(i.id)) return false;
      if (filter.kind === "type" && i.type !== filter.type) return false;
      if (filter.kind === "folder" && (i.folderId !== filter.id || i.organizationId)) return false;
      if (
        filter.kind === "org" &&
        (i.organizationId !== filter.id || (filter.collection && !i.collectionIds.includes(filter.collection)))
      )
        return false;
      if (filter.kind === "health") {
        if (filter.which === "weak" && !health.weak.has(i.id)) return false;
        if (filter.which === "reused" && !health.reused.has(i.id)) return false;
        if (filter.which === "pwned" && !pwned?.has(i.id)) return false;
        if (filter.which === "twofa" && !twofa?.has(i.id)) return false;
        if (filter.which === "unsecured" && !unsecured.has(i.id)) return false;
      }
      if (!q) return true;
      return [i.name, i.login.username, subtitle(i), ...i.login.uris.map((u) => u.uri)].some((s) =>
        s.toLowerCase().includes(q),
      );
    });
  }, [items, filter, search, health, pwned, twofa, unsecured, totpIds]);
  const selected = items.find((i) => i.id === selectedId) ?? null;
  const counts = useMemo(() => {
    const live = items.filter((i) => !i.deletedDate && !i.archivedDate);
    return {
      all: live.length,
      favorites: live.filter((i) => i.favorite).length,
      totp: live.filter((i) => totpIds.has(i.id)).length,
      trash: items.filter((i) => i.deletedDate).length,
      archive: items.filter((i) => !i.deletedDate && i.archivedDate).length,
      type: (t: CipherType) => live.filter((i) => i.type === t).length,
      folder: (id: string | null) => live.filter((i) => i.folderId === id && !i.organizationId).length,
      org: (id: string, col: string | null) =>
        live.filter((i) => i.organizationId === id && (!col || i.collectionIds.includes(col))).length,
    };
  }, [items, totpIds]);

  const searchRef = useRef<HTMLInputElement>(null);
  const { copied: listCopied, copy: listCopy } = useCopy();
  // Backlog 190: de lijst rendert bij veel items enkel wat in beeld is (vault/virtualList.tsx).
  const listHandle = useRef<VirtualListHandle>(null);
  const revealAfter = useRef<string | null>(null);
  // Backlog 209: het item dat Ctrl+O koos; de focus gaat ernaartoe zodra de snelkiezer dicht is.
  const focusAfterClose = useRef<string | null>(null);
  const filterKey = JSON.stringify(filter);
  // Een ander filter of een nieuwe zoekterm begint bovenaan (vóór een item tonen, hieronder).
  useLayoutEffect(() => {
    listHandle.current?.toTop();
  }, [filterKey, search]);
  useLayoutEffect(() => {
    const id = revealAfter.current;
    if (!id) return;
    revealAfter.current = null;
    const index = visible.findIndex((i) => i.id === id);
    if (index >= 0) listHandle.current?.reveal(index);
  });
  const copyTotp = async (secret: string) => {
    const code = await currentTotp(secret);
    if (code) await listCopy("Verificatiecode", code);
  };
  // Backlog 188: in *Verificatiecodes* staat de lopende code in elke rij (niet bij master password opnieuw).
  const codeSources = useMemo(
    () =>
      filter.kind === "totp"
        ? visible.filter((i) => totpIds.has(i.id) && !i.reprompt).map((i) => ({ id: i.id, secret: i.login.totp }))
        : [],
    [filter.kind, visible, totpIds],
  );
  const liveCodes = useLiveCodes(codeSources, filter.kind === "totp");
  const dialogOpen =
    kitOpen ||
    transfer !== null ||
    historyOpen ||
    sendsOpen ||
    emergencyOpen ||
    manageOrgs ||
    appsOpen ||
    switcherOpen ||
    folderDialog !== null;
  const onKey = useRef<(e: KeyboardEvent) => void>(() => {});
  onKey.current = (e: KeyboardEvent) => {
    if (e.defaultPrevented) return;
    const typing = isTyping(e.target);
    const action = shortcutFor(e, typing);
    if (!action) return;
    if (dialogOpen) {
      // Ctrl+O in de snelkiezer zelf: niet het bestandsvenster van de browser.
      if (action === "open" && switcherOpen) e.preventDefault();
      return;
    }
    // In de editor enkel Esc als je niet aan het typen bent, en dan niets: je wijzigingen blijven staan.
    if (editing && action !== "escape") return;
    const sel = selected && !selected.deletedDate ? selected : null;
    // De focus volgt de selectie; in een lange lijst scrolt de lijst er eerst naartoe (backlog 190).
    const go = (id: string | null) => {
      if (!id) return;
      setSelectedId(id);
      listHandle.current?.reveal(
        visible.findIndex((i) => i.id === id),
        ".wv-main",
      );
    };
    switch (action) {
      case "search":
        searchRef.current?.focus();
        searchRef.current?.select();
        break;
      case "open":
        setSwitcherOpen(true);
        break;
      case "new":
        newItem(1);
        break;
      case "next":
      case "prev":
        go(step(visible.map((i) => i.id), selectedId, action === "next" ? 1 : -1));
        break;
      case "edit":
        if (sel?.edit) setEditing(sel);
        else return;
        break;
      case "copy-user":
        if (sel?.type === 1 && sel.login.username) void listCopy("Gebruikersnaam", sel.login.username);
        else return;
        break;
      case "copy-password":
        // Met "master password opnieuw vragen" kopieer je enkel vanuit het item zelf.
        if (sel?.type === 1 && sel.login.password && !sel.reprompt) void listCopy("Wachtwoord", sel.login.password);
        else return;
        break;
      case "copy-totp":
        // Zoals p: met "master password opnieuw vragen" enkel vanuit het item zelf.
        if (sel && totpIds.has(sel.id) && !sel.reprompt) void copyTotp(sel.login.totp);
        else return;
        break;
      case "escape":
        if (editing) return;
        if (typing) (e.target as HTMLElement).blur();
        else if (selectedId) setSelectedId(null);
        else return;
        break;
    }
    e.preventDefault();
  };
  useEffect(() => {
    const handler = (e: KeyboardEvent) => onKey.current(e);
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, []);

  // Uit de snelkiezer: staat het item niet in de huidige lijst (andere map, zoekterm, archief), dan
  // toont de lijst Alle items of het archief, zonder zoekterm. De focus gaat naar het item, zodat
  // u en p meteen kopiëren.
  const openItem = (id: string) => {
    const item = items.find((i) => i.id === id);
    if (!item) return;
    if (!visible.some((i) => i.id === id)) {
      setFilter(item.archivedDate ? { kind: "archive" } : { kind: "all" });
      setSearch("");
      setPicked(new Set());
    }
    setEditing(null);
    setSelectedId(id);
    setRecent(recentItems.push(id));
    // Na de render in beeld scrollen: de lijst kan intussen een ander filter tonen. De focus pas als de
    // snelkiezer dicht is (focusOpened): bij het sluiten geeft de browser de focus terug aan waar ze
    // vandaan kwam, vaak het zoekveld. Niet met een setTimeout: een toets vlak na Enter kwam soms vóór
    // die timer en belandde dan in het zoekveld (backlog 209).
    revealAfter.current = id;
    focusAfterClose.current = id;
  };
  const focusOpened = () => {
    const id = focusAfterClose.current;
    focusAfterClose.current = null;
    const index = id ? visible.findIndex((i) => i.id === id) : -1;
    if (index >= 0) listHandle.current?.reveal(index, ".wv-main");
  };

  const newItem = (type: CipherType) => {
    const item = emptyItem(type, filter.kind === "folder" ? filter.id : null);
    const org = filter.kind === "org" ? orgs.find((o) => o.id === filter.id) : undefined;
    const writable = org ? writableCollections(org) : [];
    if (org && filter.kind === "org" && (writable.length || org.manager)) {
      item.organizationId = org.id;
      const col = filter.collection && writable.some((c) => c.id === filter.collection) ? filter.collection : writable[0]?.id;
      item.collectionIds = col ? [col] : [];
    }
    setEditing(item);
  };

  const cloneOf = (item: ItemView) => {
    const org = item.organizationId ? orgs.find((o) => o.id === item.organizationId) : undefined;
    const c = cloneItem(item, org);
    if (!c) return;
    const parts: string[] = [];
    if (c.left.length) {
      const list = c.left.length > 1 ? `${c.left.slice(0, -1).join(", ")} en ${c.left[c.left.length - 1]}` : c.left[0];
      parts.push(`Niet mee gekopieerd: ${list} (die horen bij het origineel).`);
    }
    if (c.personal) parts.push("Je mag niet bewerken in die gedeelde kluis: de kopie komt in je eigen kluis.");
    setClone((cur) => ({ view: c.view, notice: parts.join(" ") || null, seq: (cur?.seq ?? 0) + 1 }));
    setEditing(c.view);
  };

  if (sync.isLoading) return <Loading />;
  if (!sync.data) return <ErrorBox error={sync.error} />;

  const nav = (f: Filter, label: ReactNode, count?: number) => (
    <button
      key={JSON.stringify(f)}
      className={sameFilter(filter, f) ? "active" : undefined}
      onClick={() => {
        setFilter(f);
        setSelectedId(null);
        setPicked(new Set());
      }}
    >
      <span>{label}</span>
      {count !== undefined && <span className="muted">{count}</span>}
    </button>
  );

  return (
    <>
    {loginRequestsOn && <LoginRequestsBanner />}
    {emergencyOn && <EmergencyBanner onOpen={() => setEmergencyOpen(true)} />}
    {hasOrgs && (
      <PendingMembersBanner
        userKey={userKey}
        privateKey={sync.data.privateKey}
        onChanged={() => void qc.invalidateQueries({ queryKey: SYNC_KEY })}
      />
    )}
    <div className="wv">
      <aside className="wv-side">
        <div className="wv-nav">
          {nav({ kind: "all" }, "Alle items", counts.all)}
          {nav({ kind: "favorites" }, "Favorieten", counts.favorites)}
          {((codesOn && counts.totp > 0) || filter.kind === "totp") && nav({ kind: "totp" }, "Verificatiecodes", counts.totp)}
        </div>
        <div className="wv-nav">
          <div className="wv-nav-head">Soort</div>
          {(Object.keys(CIPHER_TYPES).map(Number) as CipherType[]).map((t) =>
            nav({ kind: "type", type: t }, CIPHER_TYPES[t], counts.type(t)),
          )}
        </div>
        <div className="wv-nav">
          <div className="wv-nav-head">
            Mappen
            <button className="btn-link" onClick={() => setFolderDialog("new")} title="Nieuwe map">
              + map
            </button>
          </div>
          {folders.map((f) => (
            <div key={f.id} className="wv-folder">
              {nav({ kind: "folder", id: f.id }, f.name, counts.folder(f.id))}
              <button className="btn-link" onClick={() => setFolderDialog(f)} aria-label={`Map ${f.name} bewerken`}>
                ✎
              </button>
            </div>
          ))}
          {nav({ kind: "folder", id: null }, "Geen map", counts.folder(null))}
        </div>
        {(orgs.length > 0 || hasOrgs) && (
          <div className="wv-nav">
            <div className="wv-nav-head">
              Gedeelde kluizen
              <button className="btn-link" onClick={() => setManageOrgs(true)} title="Gedeelde kluizen beheren">
                beheren
              </button>
            </div>
            {orgs.map((o) => (
              <div key={o.id}>
                <div className="wv-org">
                  {nav({ kind: "org", id: o.id, collection: null }, o.name, counts.org(o.id, null))}
                </div>
                {o.collections.map((c) => (
                  <div key={c.id} className="wv-subnav">
                    {nav(
                      { kind: "org", id: o.id, collection: c.id },
                      <>
                        {c.name}
                        {c.readOnly && !o.manager && <span className="muted small"> (lezen)</span>}
                      </>,
                      counts.org(o.id, c.id),
                    )}
                  </div>
                ))}
              </div>
            ))}
          </div>
        )}
        {(healthOn || twofaOn) && (
        <div className="wv-nav">
          <div className="wv-nav-head">Gezondheid</div>
          {healthOn && (
            <>
              {nav({ kind: "health", which: "weak" }, "Zwakke wachtwoorden", health.weak.size)}
              {nav({ kind: "health", which: "reused" }, "Dubbele wachtwoorden", health.reused.size)}
              {nav({ kind: "health", which: "pwned" }, "Gelekte wachtwoorden", pwned?.size)}
              {nav({ kind: "health", which: "unsecured" }, "Onveilige websites", unsecured.size)}
            </>
          )}
          {twofaOn && nav({ kind: "health", which: "twofa" }, "Tweestap mogelijk", twofa?.size)}
        </div>
        )}
        <div className="wv-nav">
          {(counts.archive > 0 || filter.kind === "archive") && nav({ kind: "archive" }, "Archief", counts.archive)}
          {nav({ kind: "trash" }, "Prullenbak", counts.trash)}
        </div>
        <div className="wv-side-foot">
          <button className="btn btn-ghost" onClick={() => void refresh()} disabled={sync.isFetching}>
            {sync.isFetching ? "Synchroniseren…" : "Synchroniseren"}
          </button>
          {inventoryOn && (
            <button className="btn btn-ghost" onClick={() => setAppsOpen(true)}>
              Apps controleren…
            </button>
          )}
          <button className="btn btn-ghost" onClick={() => setKitOpen(true)}>
            Noodkit…
          </button>
          {transferOn && (
            <>
              <button className="btn btn-ghost" onClick={() => setTransfer("export")}>
                Exporteren…
              </button>
              <button className="btn btn-ghost" onClick={() => setTransfer("import")}>
                Importeren…
              </button>
            </>
          )}
          <button className="btn btn-ghost" onClick={() => setHistoryOpen(true)}>
            Generatorgeschiedenis…
          </button>
          {sendsOn && (
            <button className="btn btn-ghost" onClick={() => setSendsOpen(true)}>
              Sends…
            </button>
          )}
          {emergencyOn && (
            <button className="btn btn-ghost" onClick={() => setEmergencyOpen(true)}>
              Noodtoegang…
            </button>
          )}
          <button className="btn btn-ghost" onClick={() => lock()}>
            Vergrendelen
          </button>
        </div>
      </aside>

      <section className="wv-list">
        <div className="wv-list-head">
          <input
            ref={searchRef}
            type="search"
            placeholder="Zoeken in de kluis  /"
            aria-label="Zoeken in de kluis"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <button
            className={picking ? "btn btn-primary" : "btn"}
            aria-pressed={picking}
            onClick={() => {
              setPicking(!picking);
              setPicked(new Set());
            }}
          >
            Selecteren
          </button>
          <NewItemMenu onPick={newItem} />
        </div>
        {picking && (
          <BulkBar
            items={visible.filter((i) => picked.has(i.id))}
            allVisible={visible}
            trash={filter.kind === "trash"}
            folders={folders}
            orgs={orgs}
            userKey={userKey}
            onPickAll={(all) => setPicked(new Set(all ? visible.map((i) => i.id) : []))}
            onDone={() => setPicked(new Set())}
          />
        )}
        <ErrorBox error={sync.error} />
        {filter.kind === "health" && (
          <div className="wv-health small">
            {filter.which === "weak" && (
              <p className="muted">
                Kort, voorspelbaar of een bekend woord. Dit is enkel een overzicht: VaultX weigert nooit een
                wachtwoord.
              </p>
            )}
            {filter.which === "reused" && (
              <p className="muted">Hetzelfde wachtwoord bij meer dan één item: lekt er één, dan zijn ze allemaal open.</p>
            )}
            {filter.which === "pwned" && (
              <>
                <p className="muted">
                  Opzoeken bij Have I Been Pwned. Enkel de eerste 5 tekens van de SHA-1-hash gaan naar VaultX en
                  HIBP; je wachtwoord en de volledige hash verlaten deze browser niet. Dat gebeurt vanzelf eens per dag
                  als je kluis open is; VaultX onthoudt enkel welke items gelekt zijn en meldt een nieuw lek via ntfy.
                  {leaks.data?.checked_at && <> Laatst gecontroleerd: {formatDate(leaks.data.checked_at)}.</>}
                </p>
                <button className="btn" disabled={pwnedBusy !== null} onClick={runPwned}>
                  {pwnedBusy !== null
                    ? `Bezig… ${pwnedBusy}`
                    : pwned
                      ? `Opnieuw controleren (${health.checked} wachtwoorden)`
                      : `Nu controleren (${health.checked} wachtwoorden)`}
                </button>
                <LeakcheckNotice error={pwnedError} reason={leaks.data?.unreachable} />
              </>
            )}
            {filter.which === "unsecured" && (
              <p className="muted">
                Deze logins hebben een adres op <code>http://</code>: wie daar aanmeldt, stuurt het wachtwoord
                leesbaar over het netwerk. Kies een item en probeer het adres met <code>https://</code>; werkt dat,
                pas dan het adres aan (Bewerken &gt; Website).
                {[...unsecured.values()].some((u) => u.local) &&
                  " Adressen op je eigen netwerk (LAN) krijgen https via NPM met een eigen certificaat; vertrouw je dat netwerk, dan mag het ook zo blijven."}{" "}
                Alles gebeurt in je browser.
              </p>
            )}
            {filter.which === "twofa" && (
              <>
                <p className="muted">
                  Deze sites bieden tweestapsverificatie met een authenticator-app aan, en het item heeft nog geen
                  TOTP-sleutel. Zet het aan op de site en bewaar de sleutel in het item (Bewerken &gt; TOTP-sleutel):
                  dan vult VaultX ook de code in. Je browser vergelijkt de lijst met je kluis; VaultX ziet niet welke
                  sites erin staan.
                  {directory.data?.fetched_at && (
                    <>
                      {" "}
                      Lijst van {formatDate(directory.data.fetched_at)} ({directory.data.count.toLocaleString("nl")}{" "}
                      sites).
                    </>
                  )}
                </p>
                {directory.data?.error && (
                  <p className="muted">
                    De laatste poging om de lijst op te halen mislukte: {directory.data.error}.
                    {directory.data.fetched_at ? " De vorige lijst blijft gebruikt." : ""}
                  </p>
                )}
                {me.data?.is_admin && (
                  <button
                    className="btn"
                    disabled={refreshDirectory.isPending}
                    onClick={() => refreshDirectory.mutate()}
                  >
                    {refreshDirectory.isPending ? "Bezig…" : "Lijst nu ophalen"}
                  </button>
                )}
                <ErrorBox error={directory.error ?? refreshDirectory.error} />
                <p className="muted small">
                  Gegevens: <a href="https://2fa.directory" target="_blank" rel="noopener noreferrer">2FA Directory</a>{" "}
                  door 2factorauth.
                </p>
              </>
            )}
          </div>
        )}
        {!visible.length ? (
          <Empty>
            {filter.kind === "trash"
              ? "De prullenbak is leeg."
              : filter.kind === "archive"
                ? "Het archief is leeg."
                : filter.kind === "totp" && !search
                ? "Geen items met een verificatiecode."
                : filter.kind === "health"
                ? filter.which === "pwned" && !pwned
                  ? "Nog niet gecontroleerd."
                  : filter.which === "twofa" && !twofa
                    ? directory.isLoading
                      ? "De lijst van 2FA Directory laden…"
                      : "VaultX heeft de lijst van 2FA Directory nog niet."
                    : "Niets gevonden: goed zo."
                : search
                  ? "Niets gevonden."
                  : "Nog geen items."}
          </Empty>
        ) : (
          <VirtualList
            ref={listHandle}
            className="wv-items"
            rowClassName="wv-row"
            measure=".wv-main"
            items={visible}
            rowKey={(i) => i.id}
            renderRow={(i) => (
              <>
                {picking && (
                  <input
                    type="checkbox"
                    className="wv-pick"
                    aria-label={`${i.name} selecteren`}
                    checked={picked.has(i.id)}
                    onChange={(e) => {
                      const next = new Set(picked);
                      if (e.target.checked) next.add(i.id);
                      else next.delete(i.id);
                      setPicked(next);
                    }}
                  />
                )}
                <button
                  className={i.id === selectedId ? "wv-main active" : "wv-main"}
                  onClick={() => {
                    setSelectedId(i.id);
                    setEditing(null);
                  }}
                >
                  <ItemIcon item={i} />
                  <span className="wv-item-text">
                    <span className="wv-item-name">
                      {i.name}
                      {i.favorite && <span className="wv-star" aria-label="favoriet">★</span>}
                      {i.organizationId && (
                        <span className="wv-shared muted small" title={orgs.find((o) => o.id === i.organizationId)?.name}>
                          gedeeld
                        </span>
                      )}
                    </span>
                    <span className="muted small">
                      {subtitle(i)}
                      {filter.kind === "health" && health.reused.has(i.id) && ` · ${health.reused.get(i.id)}× gebruikt`}
                      {filter.kind === "health" && pwned?.has(i.id) && ` · ${leakLabel(pwned.get(i.id))}`}
                      {filter.kind === "health" && filter.which === "twofa" && twofa?.has(i.id) && ` · ${twofa.get(i.id)!.domain}`}
                      {filter.kind === "health" &&
                        filter.which === "unsecured" &&
                        unsecured.has(i.id) &&
                        ` · http://${unsecured.get(i.id)!.host}${unsecured.get(i.id)!.local ? " (LAN)" : ""}`}
                    </span>
                  </span>
                </button>
                {i.type === 1 &&
                  !i.deletedDate &&
                  (i.login.username ||
                    ((i.login.password || totpIds.has(i.id)) && !i.reprompt) ||
                    (filter.kind === "totp" && totpIds.has(i.id))) && (
                  <span className={filter.kind === "totp" ? "wv-quick wv-quick-codes" : "wv-quick"}>
                    {i.login.username && (
                      <button
                        className="btn btn-ghost"
                        title="Gebruikersnaam kopiëren (u)"
                        aria-label={`Gebruikersnaam van ${i.name} kopiëren`}
                        onClick={() => void listCopy("Gebruikersnaam", i.login.username!)}
                      >
                        👤
                      </button>
                    )}
                    {i.login.password && !i.reprompt && (
                      <button
                        className="btn btn-ghost"
                        title="Wachtwoord kopiëren (p)"
                        aria-label={`Wachtwoord van ${i.name} kopiëren`}
                        onClick={() => void listCopy("Wachtwoord", i.login.password!)}
                      >
                        🔑
                      </button>
                    )}
                    {totpIds.has(i.id) && !i.reprompt && filter.kind !== "totp" && (
                      <button
                        className="btn btn-ghost"
                        title="Verificatiecode kopiëren (t)"
                        aria-label={`Verificatiecode van ${i.name} kopiëren`}
                        onClick={() => void copyTotp(i.login.totp)}
                      >
                        ⏱️
                      </button>
                    )}
                    {filter.kind === "totp" && totpIds.has(i.id) && (
                      <LiveCodeButton
                        name={i.name}
                        live={i.reprompt ? null : (liveCodes.get(i.id) ?? null)}
                        onCopy={(code) => void listCopy("Verificatiecode", code)}
                      />
                    )}
                  </span>
                )}
              </>
            )}
          />
        )}
        <div className="wv-keys muted small" role="status">
          {listCopied ? (
            `${listCopied} gekopieerd (klembord wordt na 30 seconden leeggemaakt)`
          ) : (
            <span title={SHORTCUT_HELP.map(([k, v]) => `${k}: ${v}`).join("\n")}>
              Sneltoetsen: / zoeken · Ctrl+O openen · n nieuw · j/k volgende/vorige · u/p/t kopiëren · Esc
            </span>
          )}
        </div>
      </section>

      <section className="wv-detail">
        {editing ? (
          <ItemEditor
            key={editing.id || (clone?.view === editing ? `clone-${clone.seq}` : `new-${editing.type}`)}
            initial={editing}
            notice={clone?.view === editing ? clone.notice : null}
            folders={folders}
            orgs={orgs}
            items={items}
            userKey={userKey}
            onCancel={() => setEditing(null)}
            onSaved={(id) => {
              setEditing(null);
              setSelectedId(id);
            }}
          />
        ) : selected ? (
          <ItemDetail
            key={selected.id}
            item={selected}
            twofa={twofa?.get(selected.id) ?? null}
            unsecured={healthOn ? (unsecured.get(selected.id) ?? null) : null}
            folders={folders}
            orgs={orgs}
            items={items}
            userKey={userKey}
            onEdit={() => setEditing(selected)}
            onClone={() => cloneOf(selected)}
            onGone={() => setSelectedId(null)}
            onOpen={(id) => setSelectedId(id)}
          />
        ) : (
          <div className="wv-placeholder muted">Kies een item, of maak een nieuw item aan.</div>
        )}
      </section>

      {historyOpen && (
        <Suspense fallback={null}>
          <GeneratorHistoryDialog onClose={() => setHistoryOpen(false)} />
        </Suspense>
      )}
      {transfer && (
        <Suspense fallback={null}>
          <TransferDialog
            mode={transfer}
            items={items}
            folders={folders}
            userKey={userKey}
            onClose={() => setTransfer(null)}
            onImported={() => void qc.invalidateQueries({ queryKey: SYNC_KEY })}
          />
        </Suspense>
      )}
      {kitOpen && (
        <KitDialog
          items={items.filter((i) => !i.organizationId)}
          folders={folders}
          userKey={userKey}
          onClose={() => setKitOpen(false)}
        />
      )}
      <ItemSwitcher
        open={switcherOpen}
        items={items}
        orgs={orgs}
        recent={recent}
        currentId={selectedId}
        onOpen={openItem}
        onClose={() => setSwitcherOpen(false)}
        onClosed={focusOpened}
      />
      {sendsOpen && (
        <Suspense fallback={null}>
          <SendsDialog userKey={userKey} onClose={() => setSendsOpen(false)} />
        </Suspense>
      )}
      {appsOpen && (
        <Suspense fallback={null}>
          <AppsDialog
            items={items}
            health={healthOn ? health : undefined}
            leaks={healthOn ? pwned : null}
            onClose={() => setAppsOpen(false)}
            onCreate={(app) => {
              setAppsOpen(false);
              setEditing(itemForApp(app));
            }}
            onOpen={(item) => {
              setAppsOpen(false);
              setFilter({ kind: "all" });
              setSearch("");
              setSelectedId(item.id);
            }}
          />
        </Suspense>
      )}
      {emergencyOpen && (
        <EmergencyDialog userKey={userKey} privateKey={sync.data.privateKey} onClose={() => setEmergencyOpen(false)} />
      )}
      {manageOrgs && (
        <SharedVaultsDialog
          userKey={userKey}
          privateKey={sync.data.privateKey}
          itemNames={new Map(items.map((i) => [i.id, i.name]))}
          onClose={() => setManageOrgs(false)}
          onChanged={() => void qc.invalidateQueries({ queryKey: SYNC_KEY })}
        />
      )}
      <FolderDialog folder={folderDialog} userKey={userKey} onClose={() => setFolderDialog(null)} onDeleted={(id) => {
        if (filter.kind === "folder" && filter.id === id) setFilter({ kind: "all" });
      }} />
    </div>
    </>
  );
}

// Noodkit: versleutelde export (Bitwarden-formaat) voor een USB-stick plus een blad om af te drukken.
function KitDialog({
  items,
  folders,
  userKey,
  onClose,
}: {
  items: ItemView[];
  folders: FolderView[];
  userKey: UserKey;
  onClose: () => void;
}) {
  const { email, verifyMasterPassword } = useWebVault();
  const notesOn = usePluginOn("notities");
  const [withNotes, setWithNotes] = useState(true);
  const [master, setMaster] = useState("");
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState<string | null>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (pw !== pw2) return setError(new Error("De twee exportwachtwoorden verschillen."));
    if (pw === master) return setError(new Error("Kies voor de export een ander wachtwoord dan je master password."));
    setBusy(true);
    try {
      if (!(await verifyMasterPassword(master))) throw new Error("Verkeerd master password.");
      const today = new Date().toISOString().slice(0, 10);
      let notes: KitNote[] = [];
      let unreadable = 0;
      if (notesOn && withNotes) {
        const { loadAllNotes } = await import("../notes/store");
        ({ notes, unreadable } = await loadAllNotes(userKey));
      }
      const kit = await makeKit(items, folders, pw, today, notes);
      download(kit.fileName, kit.file);
      const sheet = await kitSheet(kit, { email: email ?? "", url: window.location.origin, today });
      download(`vaultx-noodkit-blad-${today}.html`, sheet, "text/html");
      // Auditlog (backlog 136): enkel de aantallen. Een fout hier houdt de noodkit niet tegen.
      api.post("/api/v1/me/vault/report", { format: "noodkit", items: kit.items, notes: kit.notes }).catch(() => undefined);
      setDone(
        `${kit.items} items${kit.notes ? ` en ${kit.notes} notities` : ""} in ${kit.fileName}.` +
          (kit.attachments ? ` Bijlagen (${kit.attachments}) zitten er niet in.` : "") +
          (unreadable ? ` ${unreadable} notitie(s) kon deze browser niet openen; die zitten er niet in.` : ""),
      );
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
      setMaster("");
    }
  };
  return (
    <Modal title="Noodkit maken" open onClose={onClose}>
      {done ? (
        <div className="form">
          <p>
            Klaar: {done} Zet het bestand op een USB-stick, open het blad <code>vaultx-noodkit-blad-….html</code> en druk
            het af. Schrijf het exportwachtwoord met de hand op het blad. Verwijder daarna beide bestanden uit je
            map Downloads.
          </p>
          <div className="form-actions row">
            <button className="btn btn-primary" onClick={onClose}>
              Sluiten
            </button>
          </div>
        </div>
      ) : (
        <form className="form" onSubmit={(e) => void submit(e)}>
          <p className="small muted">
            Een versleutelde export van je kluis in het formaat van Bitwarden ("JSON, met wachtwoord beveiligd"), plus een
            blad om af te drukken met de stappen om terug te zetten, ook zonder VaultX. Alles gebeurt in deze browser.
          </p>
          <label>
            Master password (ter bevestiging)
            <input type="password" autoComplete="current-password" value={master} onChange={(e) => setMaster(e.target.value)} required />
          </label>
          <label>
            Wachtwoord voor de export
            <input type="password" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} required />
          </label>
          <label>
            Nog eens
            <input type="password" autoComplete="new-password" value={pw2} onChange={(e) => setPw2(e.target.value)} required />
          </label>
          {notesOn && (
            <label className="check">
              <input type="checkbox" checked={withNotes} onChange={(e) => setWithNotes(e.target.checked)} /> Ook mijn
              notities (als beveiligde notities in de map "Notities (VaultX)", met hetzelfde wachtwoord)
            </label>
          )}
          <ErrorBox error={error} />
          <div className="form-actions row">
            <button type="button" className="btn" onClick={onClose}>
              Annuleren
            </button>
            <button className="btn btn-primary" disabled={busy || !master || !pw}>
              {busy ? "Bezig…" : "Noodkit maken"}
            </button>
          </div>
        </form>
      )}
    </Modal>
  );
}

// Een persoonlijk item naar een gedeelde kluis: opnieuw versleutelen met de organisatiesleutel.
function ShareDialog({
  items,
  orgs,
  userKey,
  onClose,
}: {
  items: ItemView[];
  orgs: OrgView[];
  userKey: UserKey;
  onClose: () => void;
}) {
  const { request } = useWebVault();
  const qc = useQueryClient();
  const [orgId, setOrgId] = useState(orgs[0]?.id ?? "");
  const org = orgs.find((o) => o.id === orgId);
  const [cols, setCols] = useState<string[]>(() => {
    const first = org ? writableCollections(org)[0]?.id : undefined;
    return first ? [first] : [];
  });
  const [done, setDone] = useState(0);
  const share = useMutation({
    mutationFn: async () => {
      setDone(0);
      try {
        for (const item of items) {
          // Velden opnieuw versleutelen met de organisatiesleutel; een eigen itemsleutel (met je user
          // key versleuteld) valt weg.
          const raw = item.raw ? { ...item.raw, key: null } : null;
          const body = await encryptCipher({ ...item, raw, organizationId: orgId, folderId: null, favorite: false }, userKey);
          // Bijlagen gaan mee: hun naam en sleutel opnieuw versleuteld met de organisatiesleutel.
          const attachments2 = await attachmentsForOrg(item, userKey, orgId);
          await request("PUT", `/api/ciphers/${item.id}/share`, { cipher: { ...body, attachments2 }, collectionIds: cols });
          setDone((n) => n + 1);
        }
      } finally {
        await qc.invalidateQueries({ queryKey: SYNC_KEY });
      }
    },
    onSuccess: onClose,
  });
  const title = items.length === 1 ? `"${items[0].name}" delen` : `${items.length} items delen`;
  return (
    <Modal title={title} open onClose={onClose}>
      <div className="form">
        <p className="small muted">
          {items.length === 1 ? "Het item verhuist" : `De ${items.length} items verhuizen`} naar de gedeelde kluis:
          iedereen met toegang tot de gekozen collecties ziet {items.length === 1 ? "het" : "ze"}, ook in de
          Bitwarden-apps. Daarna {items.length === 1 ? "staat het" : "staan ze"} niet meer in je persoonlijke kluis (de
          vorige versie blijft bewaard).
        </p>
        <label className="field">
          <span>Gedeelde kluis</span>
          <select
            aria-label="Gedeelde kluis"
            value={orgId}
            onChange={(e) => {
              setOrgId(e.target.value);
              const o = orgs.find((x) => x.id === e.target.value);
              const first = o ? writableCollections(o)[0]?.id : undefined;
              setCols(first ? [first] : []);
            }}
          >
            {orgs.map((o) => (
              <option key={o.id} value={o.id}>
                {o.name}
              </option>
            ))}
          </select>
        </label>
        {org && (
          <fieldset className="field">
            <span>Collecties</span>
            {writableCollections(org).map((c) => (
              <label key={c.id} className="check">
                <input
                  type="checkbox"
                  checked={cols.includes(c.id)}
                  onChange={(e) => setCols(e.target.checked ? [...cols, c.id] : cols.filter((x) => x !== c.id))}
                />
                {c.name}
              </label>
            ))}
          </fieldset>
        )}
        <ErrorBox error={share.error} />
        <div className="row wrap">
          <button className="btn" onClick={onClose}>
            Annuleren
          </button>
          <button className="btn btn-primary" disabled={!cols.length || share.isPending} onClick={() => share.mutate()}>
            {share.isPending ? (items.length > 1 ? `Bezig… ${done}/${items.length}` : "Bezig…") : "Delen"}
          </button>
        </div>
      </div>
    </Modal>
  );
}

// Bulkacties (backlog 45): wat je in de lijst aanvinkte in één keer verplaatsen, weggooien of delen.
function BulkBar({
  items,
  allVisible,
  trash,
  folders,
  orgs,
  userKey,
  onPickAll,
  onDone,
}: {
  items: ItemView[];
  allVisible: ItemView[];
  trash: boolean;
  folders: FolderView[];
  orgs: OrgView[];
  userKey: UserKey;
  onPickAll: (all: boolean) => void;
  onDone: () => void;
}) {
  const { request } = useWebVault();
  const qc = useQueryClient();
  const [folder, setFolder] = useState("");
  const [sharing, setSharing] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const ids = items.map((i) => i.id);
  const editable = items.filter((i) => i.edit);
  // Verplaatsen naar een map en delen kan enkel met persoonlijke items.
  const personal = items.filter((i) => !i.organizationId);
  const shareTargets = orgs.filter((o) => writableCollections(o).length > 0);
  const act = useMutation({
    mutationFn: async (action: "move" | "trash" | "restore" | "delete") => {
      try {
        if (action === "move")
          await request("PUT", "/api/ciphers/move", { ids: personal.map((i) => i.id), folderId: folder || null });
        if (action === "trash") await request("PUT", "/api/ciphers/delete", { ids: editable.map((i) => i.id) });
        if (action === "restore") await request("PUT", "/api/ciphers/restore", { ids: editable.map((i) => i.id) });
        if (action === "delete") await request("DELETE", "/api/ciphers", { ids: editable.map((i) => i.id) });
      } finally {
        await qc.invalidateQueries({ queryKey: SYNC_KEY });
      }
    },
    onSuccess: () => {
      setConfirmDelete(false);
      onDone();
    },
  });
  const all = allVisible.length > 0 && items.length === allVisible.length;
  const none = !ids.length || act.isPending;
  return (
    <div className="wv-bulk" role="region" aria-label="Bulkacties">
      <label className="check">
        <input type="checkbox" checked={all} onChange={(e) => onPickAll(e.target.checked)} aria-label="Alles selecteren" />
        <span role="status">{items.length ? `${items.length} geselecteerd` : "Niets geselecteerd"}</span>
      </label>
      {trash ? (
        <>
          <button className="btn" disabled={none || !editable.length} onClick={() => act.mutate("restore")}>
            Terugzetten
          </button>
          <button
            className={confirmDelete ? "btn btn-danger" : "btn"}
            disabled={none || !editable.length}
            onClick={() => (confirmDelete ? act.mutate("delete") : setConfirmDelete(true))}
          >
            {confirmDelete ? `Zeker? ${editable.length} definitief verwijderen` : "Definitief verwijderen"}
          </button>
        </>
      ) : (
        <>
          <span className="row">
            <select aria-label="Naar map" value={folder} onChange={(e) => setFolder(e.target.value)}>
              <option value="">Geen map</option>
              {folders.map((f) => (
                <option key={f.id} value={f.id}>
                  {f.name}
                </option>
              ))}
            </select>
            <button className="btn" disabled={none || !personal.length} onClick={() => act.mutate("move")}>
              Naar map
            </button>
          </span>
          <button className="btn" disabled={none || !editable.length} onClick={() => act.mutate("trash")}>
            Naar prullenbak
          </button>
          {shareTargets.length > 0 && (
            <button className="btn" disabled={none || !personal.length} onClick={() => setSharing(true)}>
              Naar gedeelde kluis…
            </button>
          )}
        </>
      )}
      {items.length > 0 && personal.length < items.length && !trash && (
        <span className="muted small">Items in een gedeelde kluis verplaats je niet naar een map of andere kluis.</span>
      )}
      <ErrorBox error={act.error} />
      {sharing && (
        <ShareDialog
          items={personal}
          orgs={shareTargets}
          userKey={userKey}
          onClose={() => {
            setSharing(false);
            onDone();
          }}
        />
      )}
    </div>
  );
}

// Wachtwoord roteren in de app zelf (NPM, Proxmox, OPNsense) via VaultX.
function RotateDialog({ item, userKey, onClose }: { item: ItemView; userKey: UserKey; onClose: () => void }) {
  const { request, email } = useWebVault();
  const qc = useQueryClient();
  const urls = item.login.uris.map((u) => u.uri.trim()).filter(Boolean);
  const [kind, setKind] = useState<RotateKind>(guessKind(item) ?? "npm");
  const [url, setUrl] = useState(urls[0] ?? "");
  const [log, setLog] = useState<string[]>([]);
  const [result, setResult] = useState<RotateOut | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const save = async (view: ItemView) => {
    const body = await encryptCipher(view, userKey);
    const res = await request<RawCipher>("PUT", `/api/ciphers/${item.id}`, body);
    await qc.invalidateQueries({ queryKey: SYNC_KEY });
    return res;
  };
  const run = async () => {
    setBusy(true);
    setError(null);
    setResult(null);
    const lines: string[] = [];
    const say = (l: string) => {
      lines.push(l);
      setLog([...lines]);
    };
    try {
      const check = await api.post<RotateOut>("/api/v1/rotation/check", rotateBody(item, kind, url));
      if (!check.ok) throw new Error(check.message);
      check.steps.forEach(say);
      const next = generatePassword({ ...GENERATOR_DEFAULTS, length: 24 });
      if (email) addToHistory(email, userKey, next).catch(() => undefined);
      const updated = withPasswordHistory(withNewPassword(item, next, kind), item);
      const saved = await save(updated);
      say("Nieuw wachtwoord bewaard in de kluis (het oude staat in de geschiedenis).");
      const out = await api.post<RotateOut>("/api/v1/rotation/apply", rotateBody(item, kind, url, next));
      out.steps.forEach(say);
      if (!out.ok && !out.changed) {
        // De app heeft nog het oude wachtwoord: het kluisitem terugzetten.
        await save({ ...item, raw: saved });
        say("Kluisitem teruggezet naar het oude wachtwoord.");
      }
      setResult(out);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title={`Wachtwoord roteren: ${item.name}`} open onClose={onClose}>
      <div className="form">
        <p className="small muted">
          VaultX maakt een nieuw wachtwoord van 24 tekens, bewaart het eerst in dit item en zet het dan via de API in de
          app. Het oude en het nieuwe wachtwoord gaan daarvoor één keer langs de VaultX-server (niet bewaard, niet
          gelogd). Enkel voor beheerders.
        </p>
        <label>
          App
          <select value={kind} onChange={(e) => setKind(e.target.value as RotateKind)} disabled={busy || !!result}>
            {(Object.keys(ROTATE_KINDS) as RotateKind[]).map((k) => (
              <option key={k} value={k}>
                {ROTATE_KINDS[k]}
              </option>
            ))}
          </select>
        </label>
        <label>
          Adres van de app
          <input list="rotate-urls" value={url} onChange={(e) => setUrl(e.target.value)} disabled={busy || !!result} placeholder="https://pve.thuis:8006" />
          <datalist id="rotate-urls">
            {urls.map((u) => (
              <option key={u} value={u} />
            ))}
          </datalist>
        </label>
        <p className="small muted">
          Gebruiker: <code>{item.login.username || "(leeg)"}</code>.
          {kind === "proxmox" && " Enkel realm pve of pbs; root@pam blijft het break-glass account."}
          {kind === "opnsense" &&
            " Nodig: velden vx:opnsense-key en vx:opnsense-secret in dit item. root wordt niet geroteerd."}
          {" "}Zelfondertekend certificaat? Zet veld <code>vx:tls</code> op <code>skip</code>.
        </p>
        {log.length > 0 && (
          <ol className="steps">
            {log.map((l, i) => (
              <li key={i}>{l}</li>
            ))}
          </ol>
        )}
        {result && (
          <div className={result.ok ? "good-box" : "error-box"}>
            {result.ok
              ? result.verified
                ? "Klaar: het nieuwe wachtwoord werkt."
                : "Klaar. Meld je één keer aan in de app ter controle."
              : result.message}
          </div>
        )}
        <ErrorBox error={error} />
        <div className="form-actions row">
          <button className="btn" onClick={onClose}>
            {result ? "Sluiten" : "Annuleren"}
          </button>
          {!result && (
            <button className="btn btn-primary" disabled={busy || !url} onClick={() => void run()}>
              {busy ? "Bezig…" : "Nu roteren"}
            </button>
          )}
        </div>
      </div>
    </Modal>
  );
}

function NewItemMenu({ onPick }: { onPick: (t: CipherType) => void }) {
  const [open, setOpen] = useState(false);
  // Een SSH-sleutel maken kan met de plugin SSH-kluis (de webkluis maakt of leest de sleutel).
  const sshOn = usePluginOn("ssh-kluis");
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: PointerEvent) => !ref.current?.contains(e.target as Node) && setOpen(false);
    window.addEventListener("pointerdown", close);
    return () => window.removeEventListener("pointerdown", close);
  }, [open]);
  return (
    <div className="wv-menu" ref={ref}>
      <button className="btn btn-primary" onClick={() => setOpen(!open)} aria-expanded={open}>
        + Nieuw
      </button>
      {open && (
        <div className="wv-menu-list" role="menu">
          {(Object.keys(CIPHER_TYPES).map(Number) as CipherType[])
            .filter((t) => t !== 5 || sshOn)
            .map((t) => (
              <button
                key={t}
                role="menuitem"
                onClick={() => {
                  setOpen(false);
                  onPick(t);
                }}
              >
                {CIPHER_TYPES[t]}
              </button>
            ))}
        </div>
      )}
    </div>
  );
}

const TYPE_GLYPH: Record<CipherType, string> = { 1: "🔑", 2: "📝", 3: "💳", 4: "🪪", 5: "⌘" };

function ItemIcon({ item }: { item: ItemView }) {
  const domain = item.type === 1 ? iconDomain(item) : null;
  const [failed, setFailed] = useState(false);
  if (domain && !failed)
    return (
      <img
        className="wv-icon"
        src={`/icons/${encodeURIComponent(domain)}/icon.png`}
        alt=""
        loading="lazy"
        onError={() => setFailed(true)}
      />
    );
  return (
    <span className="wv-icon wv-icon-glyph" aria-hidden>
      {TYPE_GLYPH[item.type]}
    </span>
  );
}

// --------------------------------------------------------------------------- bekijken

function FieldRow({
  label,
  value,
  secret = false,
  mono = false,
  multiline = false,
  link = null,
  copy,
  copied,
}: {
  label: string;
  value: string;
  secret?: boolean;
  mono?: boolean;
  multiline?: boolean;
  link?: string | null;
  copy: (label: string, value: string) => Promise<void>;
  copied: string | null;
}) {
  const [shown, setShown] = useState(false);
  if (!value) return null;
  const display = secret && !shown ? "••••••••••••" : value;
  return (
    <div className="wv-field">
      <div className="wv-field-label muted small">{label}</div>
      <div className="wv-field-row">
        {link ? (
          <a className={`wv-field-value${mono ? " mono" : ""}`} href={link} target="_blank" rel="noopener noreferrer">
            {display}
          </a>
        ) : multiline ? (
          <pre className={`wv-field-value wv-pre${mono ? " mono" : ""}`}>{display}</pre>
        ) : (
          <span className={`wv-field-value${mono || secret ? " mono" : ""}`}>{display}</span>
        )}
        <span className="wv-field-actions">
          {secret && (
            <button className="btn btn-ghost" onClick={() => setShown(!shown)}>
              {shown ? "Verbergen" : "Tonen"}
            </button>
          )}
          <button
            className="btn btn-ghost"
            onClick={() => void copy(label, value)}
            aria-label={`${copied === label ? "Gekopieerd" : "Kopiëren"}: ${label}`}
          >
            {copied === label ? "Gekopieerd" : "Kopiëren"}
          </button>
        </span>
      </div>
    </div>
  );
}

/** Lopende code in een rij van *Verificatiecodes*: klikken kopieert. `live` null = master password eerst. */
function LiveCodeButton({ name, live, onCopy }: { name: string; live: LiveCode | null; onCopy: (code: string) => void }) {
  if (!live) return <span className="muted small wv-code-hidden">code na master password</span>;
  const pretty = live.code ? prettyCode(live.code) : "…";
  return (
    // Geen aria-label: de zichtbare code hoort in de toegankelijke naam (axe label-content-name-mismatch).
    // De seconden zijn verborgen voor schermlezers, anders verandert de naam van de knop elke seconde.
    <button
      className="btn btn-ghost wv-code"
      title="Verificatiecode kopiëren (t)"
      disabled={!live.code}
      onClick={() => live.code && onCopy(live.code)}
    >
      <span className="sr-only">Verificatiecode van {name} kopiëren: </span>
      <span className="mono">{pretty}</span>
      <span className={live.left <= 5 ? "wv-code-left soon" : "wv-code-left"} aria-hidden="true">
        {live.left}s
      </span>
    </button>
  );
}

function Totp({ secret, copy, copied }: { secret: string; copy: (l: string, v: string) => Promise<void>; copied: string | null }) {
  const params = useMemo(() => parseTotp(secret), [secret]);
  const [code, setCode] = useState("");
  const [left, setLeft] = useState(0);
  useEffect(() => {
    if (!params) return;
    let alive = true;
    const tick = async () => {
      const now = Date.now();
      const c = await totpCode(params, now);
      if (!alive) return;
      setCode(c);
      setLeft(params.period - (Math.floor(now / 1000) % params.period));
    };
    void tick();
    const t = window.setInterval(() => void tick(), 1000);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, [params]);
  if (!params) return <FieldRow label="TOTP-sleutel" value={secret} secret mono copy={copy} copied={copied} />;
  const pretty = prettyCode(code);
  return (
    <div className="wv-field">
      <div className="wv-field-label muted small">Verificatiecode (TOTP)</div>
      <div className="wv-field-row">
        <span className="wv-field-value mono wv-totp">{pretty}</span>
        <span className="muted small">{left}s</span>
        <span className="wv-field-actions">
          <button className="btn btn-ghost" onClick={() => void copy("Verificatiecode", code)} aria-label="Verificatiecode kopiëren">
            {copied === "Verificatiecode" ? "Gekopieerd" : "Kopiëren"}
          </button>
        </span>
      </div>
    </div>
  );
}

function ItemDetail({
  item,
  folders,
  orgs,
  items,
  userKey,
  onEdit,
  onClone,
  onGone,
  onOpen,
  twofa = null,
  unsecured = null,
}: {
  item: ItemView;
  folders: FolderView[];
  orgs: OrgView[];
  /** Alle items (voor de koppeling tussen SSH-sleutels en logins). */
  items: ItemView[];
  userKey: UserKey;
  onEdit: () => void;
  /** Een nieuw item met dezelfde inhoud (backlog 181). */
  onClone?: () => void;
  onGone: () => void;
  onOpen: (id: string) => void;
  /** Backlog 225: de site biedt tweestapsverificatie aan en het item heeft nog geen TOTP-sleutel. */
  twofa?: TwofaMatch | null;
  /** Backlog 238: het item heeft een adres op http:// (plugin wachtwoordgezondheid). */
  unsecured?: Unsecured | null;
}) {
  const rotateOn = usePluginOn("rotatie");
  const sshOn = usePluginOn("ssh-kluis");
  const sendsOn = usePluginOn("sends");
  const passkeysOn = usePluginOn("passkeys");
  const { request, verifyMasterPassword } = useWebVault();
  const qc = useQueryClient();
  const { copied, copy } = useCopy();
  const [unlocked, setUnlocked] = useState(!item.reprompt);
  const [rotating, setRotating] = useState(false);
  const [sharing, setSharing] = useState(false);
  const [linking, setLinking] = useState(false);
  const org = item.organizationId ? orgs.find((o) => o.id === item.organizationId) : undefined;
  const shareTargets = orgs.filter((o) => writableCollections(o).length > 0);
  const refresh = () => qc.invalidateQueries({ queryKey: SYNC_KEY });
  const act = useMutation({
    mutationFn: async (action: "trash" | "restore" | "delete" | "favorite" | "archive" | "unarchive") => {
      if (action === "trash") await request("PUT", `/api/ciphers/${item.id}/delete`);
      if (action === "archive") await request("PUT", `/api/ciphers/${item.id}/archive`);
      if (action === "unarchive") await request("PUT", `/api/ciphers/${item.id}/unarchive`);
      if (action === "restore") await request("PUT", `/api/ciphers/${item.id}/restore`);
      if (action === "delete") await request("DELETE", `/api/ciphers/${item.id}`);
      if (action === "favorite")
        await request("PUT", `/api/ciphers/${item.id}/partial`, { folderId: item.folderId, favorite: !item.favorite });
      return action;
    },
    onSuccess: async (action) => {
      await refresh();
      if (action !== "favorite") onGone();
    },
  });
  const folder = folders.find((f) => f.id === item.folderId);
  // Archiveren kan ook bij een item van een gedeelde kluis, ook met enkel leesrecht: dat archief is
  // van jou alleen, zoals in Bitwarden (backlog 168).
  const archiveButton = !item.deletedDate && (
    <button
      className="btn btn-ghost"
      disabled={act.isPending}
      onClick={() => act.mutate(item.archivedDate ? "unarchive" : "archive")}
      title={
        org
          ? "Enkel voor jou: de anderen van de gedeelde kluis zien het gewoon"
          : item.archivedDate
            ? undefined
            : "Uit de lijst en uit het invullen, maar niet weg"
      }
    >
      {item.archivedDate ? "Uit het archief halen" : "Archiveren"}
    </button>
  );
  // Klonen mag ook met enkel leesrecht (je kan alles al zien), niet als de beheerder het wachtwoord
  // verbergt: dan zou de kopie het tonen.
  const cloneButton = onClone && !item.deletedDate && item.viewPassword && !item.broken && (
    <button
      className="btn btn-ghost"
      onClick={onClone}
      disabled={!unlocked}
      title="Een nieuw item met dezelfde inhoud, zonder passkeys, bijlagen en wachtwoordgeschiedenis"
    >
      Klonen
    </button>
  );
  // De koppelingen van een SSH-sleutel (vx:login) staan onder "Hoort bij", niet bij Eigen velden.
  const shownFields = sshOn ? item.fields.filter((f) => !isSshLinkField(item, f.name)) : item.fields;
  const row = (label: string, value: string, opts: Partial<Parameters<typeof FieldRow>[0]> = {}) => (
    <FieldRow key={label} label={label} value={value} copy={copy} copied={copied} {...opts} />
  );

  return (
    <div className="wv-view">
      <div className="wv-view-head">
        <ItemIcon item={item} />
        <div className="wv-view-title">
          <h2>{item.name}</h2>
          <div className="muted small">
            {CIPHER_TYPES[item.type]}
            {folder && !org && <> · {folder.name}</>}
            {org && (
              <>
                {" "}
                · gedeeld in <b>{org.name}</b>
                {item.collectionIds.length > 0 &&
                  ` (${item.collectionIds
                    .map((id) => org.collections.find((c) => c.id === id)?.name)
                    .filter(Boolean)
                    .join(", ")})`}
                {!item.edit && <Badge tone="neutral">alleen lezen</Badge>}
              </>
            )}
            {item.deletedDate && <Badge tone="warn">in prullenbak</Badge>}
            {item.archivedDate && !item.deletedDate && <Badge tone="neutral">gearchiveerd</Badge>}
            {item.broken && <Badge tone="bad">deels niet te ontsleutelen</Badge>}
          </div>
        </div>
        <div className="wv-view-actions">
          {!item.edit ? (
            <>
              {cloneButton}
              {archiveButton}
            </>
          ) : item.deletedDate ? (
            <>
              <button className="btn" disabled={act.isPending} onClick={() => act.mutate("restore")}>
                Terugzetten
              </button>
              <button
                className="btn btn-danger"
                disabled={act.isPending}
                onClick={() => confirm(`"${item.name}" definitief verwijderen?`) && act.mutate("delete")}
              >
                Definitief verwijderen
              </button>
            </>
          ) : (
            <>
              {!org && (
              <button
                className="btn btn-ghost"
                disabled={act.isPending}
                onClick={() => act.mutate("favorite")}
                aria-label={item.favorite ? "Geen favoriet meer" : "Favoriet maken"}
                title={item.favorite ? "Geen favoriet meer" : "Favoriet maken"}
              >
                {item.favorite ? "★" : "☆"}
              </button>
              )}
              <button className="btn" onClick={onEdit} disabled={!unlocked || item.broken}>
                Bewerken
              </button>
              {cloneButton}
              {rotateOn && item.type === 1 && item.login.password && (
                <button className="btn btn-ghost" onClick={() => setRotating(true)} disabled={!unlocked || item.broken}>
                  Roteren…
                </button>
              )}
              {!org && shareTargets.length > 0 && (
                <button className="btn btn-ghost" onClick={() => setSharing(true)} disabled={!unlocked || item.broken}>
                  Delen…
                </button>
              )}
              {sendsOn && (
                <button
                  className="btn btn-ghost"
                  onClick={() => setLinking(true)}
                  disabled={!unlocked || item.broken}
                  title="Een eenmalige link voor iemand zonder VaultX"
                >
                  Delen via link…
                </button>
              )}
              {archiveButton}
              <button className="btn btn-ghost btn-danger-text" disabled={act.isPending} onClick={() => act.mutate("trash")}>
                Naar prullenbak
              </button>
            </>
          )}
        </div>
      </div>
      <ErrorBox error={act.error} />
      {rotating && <RotateDialog item={item} userKey={userKey} onClose={() => setRotating(false)} />}
      {sharing && <ShareDialog items={[item]} orgs={shareTargets} userKey={userKey} onClose={() => setSharing(false)} />}
      {linking && (
        <Suspense fallback={null}>
          <ShareItemDialog item={item} userKey={userKey} onClose={() => setLinking(false)} />
        </Suspense>
      )}

      {!unlocked ? (
        <Reprompt verify={verifyMasterPassword} onOk={() => setUnlocked(true)} />
      ) : (
        <>
          {item.type === 1 && (
            <div className="wv-group">
              {row("Gebruikersnaam", item.login.username)}
              {item.viewPassword
                ? row("Wachtwoord", item.login.password, { secret: true })
                : row("Wachtwoord", "(verborgen door de beheerder)")}
              {item.login.totp && <Totp secret={item.login.totp} copy={copy} copied={copied} />}
              {!item.login.totp && twofa && (
                <div className="wv-field">
                  <div className="wv-field-label muted small">Tweestapsverificatie</div>
                  {/* Een <p>: de link staat in lopende tekst en is dan onderlijnd (axe link-in-text-block). */}
                  <p className="small wv-twofa-hint">
                    {twofa.domain} biedt het aan met een authenticator-app. Zet het daar aan en bewaar de sleutel
                    hier (Bewerken &gt; TOTP-sleutel).{" "}
                    {twofa.docs && (
                      <a href={twofa.docs} target="_blank" rel="noopener noreferrer">
                        Hoe zet je het aan?
                      </a>
                    )}
                  </p>
                </div>
              )}
              {unsecured && (
                <div className="wv-field">
                  <div className="wv-field-label muted small">Onveilig adres</div>
                  <p className="small wv-unsecured-hint">
                    <code>{unsecured.uri}</code> gebruikt geen https: het wachtwoord gaat leesbaar over het netwerk.{" "}
                    <a href={unsecured.https} target="_blank" rel="noopener noreferrer">
                      Probeer {unsecured.https.replace(/\/$/, "")}
                    </a>
                    ; werkt dat, pas dan het adres aan (Bewerken &gt; Website).
                    {unsecured.local && " Op je eigen netwerk geeft NPM https met een eigen certificaat."}
                  </p>
                </div>
              )}
            </div>
          )}
          {passkeysOn && item.type === 1 && item.login.passkeys.length > 0 && (
            <div className="wv-group" role="group" aria-label="Passkeys">
              <div className="wv-group-head">Passkeys</div>
              {item.login.passkeys.map((p, n) => (
                <div key={n} className="wv-field">
                  <div className="wv-field-label muted small">
                    Passkey{item.login.passkeys.length > 1 ? ` ${n + 1}` : ""}
                    {p.creationDate && <> · aangemaakt {formatDate(p.creationDate)}</>}
                  </div>
                  <div className="wv-field-row">
                    <span className="wv-field-value">{passkeyLabel(p)}</span>
                  </div>
                </div>
              ))}
              <p className="muted small">
                Aanmelden met een passkey uit de kluis kan met VaultX Invuller of de Bitwarden-apps. De private sleutel
                verlaat je kluis niet.
              </p>
            </div>
          )}
          {item.type === 1 && item.login.uris.some((u) => u.uri) && (
            <div className="wv-group">
              {item.login.uris
                .filter((u) => u.uri)
                .map((u, n) => (
                  <FieldRow
                    key={n}
                    label={n === 0 ? "Website" : `Website ${n + 1}`}
                    value={u.uri}
                    link={launchUrl(u.uri)}
                    copy={copy}
                    copied={copied}
                  />
                ))}
            </div>
          )}
          {item.type === 3 && (
            <div className="wv-group">
              {row("Kaarthouder", item.card.cardholderName)}
              {row("Merk", item.card.brand)}
              {row("Kaartnummer", item.card.number, { secret: true })}
              {row(
                "Vervaldatum",
                [item.card.expMonth.padStart(item.card.expMonth ? 2 : 0, "0"), item.card.expYear].filter(Boolean).join(" / "),
              )}
              {row("Beveiligingscode", item.card.code, { secret: true })}
            </div>
          )}
          {item.type === 4 && (
            <div className="wv-group">{IDENTITY_FIELDS.map(([k, label]) => row(label, item.identity[k]))}</div>
          )}
          {item.type === 5 && (
            <div className="wv-group">
              {row("Vingerafdruk", item.sshKey.keyFingerprint, { mono: true })}
              {row("Publieke sleutel", item.sshKey.publicKey, { mono: true, multiline: true })}
              {row("Private sleutel", item.sshKey.privateKey, { secret: true, multiline: true })}
            </div>
          )}
          {sshOn && <SshLinks item={item} items={items} onOpen={onOpen} />}
          {item.notes && <div className="wv-group">{row("Notities", item.notes, { multiline: true })}</div>}
          {shownFields.length > 0 && (
            <div className="wv-group">
              <div className="wv-group-head">Eigen velden</div>
              {shownFields.map((f, n) => (
                <FieldRow
                  key={n}
                  label={f.name || `Veld ${n + 1}`}
                  value={f.type === 2 ? (f.value === "true" ? "Ja" : "Nee") : f.value}
                  secret={f.type === 1}
                  copy={copy}
                  copied={copied}
                />
              ))}
            </div>
          )}
          <Attachments item={item} userKey={userKey} />
          {item.passwordHistory.length > 0 && <PasswordHistory item={item} copy={copy} copied={copied} />}
        </>
      )}
      <div className="muted small wv-dates">
        Laatst gewijzigd {formatDate(item.revisionDate)} · aangemaakt {formatDate(item.creationDate)}
        {item.login.passwordRevisionDate && <> · wachtwoord gewijzigd {formatDate(item.login.passwordRevisionDate)}</>}
      </div>
    </div>
  );
}

function Reprompt({ verify, onOk }: { verify: (pw: string) => Promise<boolean>; onOk: () => void }) {
  const [pw, setPw] = useState("");
  const [busy, setBusy] = useState(false);
  const [wrong, setWrong] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    const ok = await verify(pw).finally(() => setBusy(false));
    if (ok) onOk();
    else setWrong(true);
  };
  return (
    <form className="form wv-group" onSubmit={submit} style={{ maxWidth: 420 }}>
      <p className="muted small" style={{ margin: 0 }}>
        Dit item vraagt je master password opnieuw voor je het kan bekijken.
      </p>
      <label className="field">
        <span>Master password</span>
        <input type="password" autoComplete="current-password" autoFocus value={pw} onChange={(e) => setPw(e.target.value)} />
      </label>
      {wrong && <div className="error-box">Master password is onjuist</div>}
      <div className="form-actions">
        <button className="btn btn-primary" disabled={busy || !pw}>
          {busy ? "Controleren…" : "Tonen"}
        </button>
      </div>
    </form>
  );
}

function PasswordHistory({ item, copy, copied }: { item: ItemView; copy: (l: string, v: string) => Promise<void>; copied: string | null }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="wv-group">
      <button className="btn-link" onClick={() => setOpen(!open)}>
        Wachtwoordgeschiedenis ({item.passwordHistory.length})
      </button>
      {open &&
        item.passwordHistory.map((h, n) => (
          <FieldRow
            key={n}
            label={`Gebruikt tot ${formatDate(h.lastUsedDate)}`}
            value={h.password}
            secret
            copy={copy}
            copied={copied}
          />
        ))}
    </div>
  );
}

function Attachments({ item, userKey }: { item: ItemView; userKey: UserKey }) {
  const vault = useWebVault();
  const { request } = vault;
  const qc = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const download = useMutation({
    mutationFn: async (att: AttachmentView) => {
      const plain = await fetchAttachment(vault, item, att, userKey);
      const url = URL.createObjectURL(new Blob([plain]));
      const a = document.createElement("a");
      a.href = url;
      a.download = att.fileName;
      a.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
    },
  });
  const upload = useMutation({
    mutationFn: async (file: File) => uploadAttachment(vault, item, userKey, file.name, new Uint8Array(await file.arrayBuffer())),
    onSettled: () => qc.invalidateQueries({ queryKey: SYNC_KEY }),
  });
  const remove = useMutation({
    mutationFn: (att: AttachmentView) => request("DELETE", `/api/ciphers/${item.id}/attachment/${att.id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: SYNC_KEY }),
  });
  if (item.deletedDate && !item.attachments.length) return null;
  return (
    <div className="wv-group">
      <div className="wv-group-head">
        Bijlagen
        {!item.deletedDate && item.edit && (
          <>
            <button className="btn-link" onClick={() => input.current?.click()} disabled={upload.isPending}>
              {upload.isPending ? "Versleutelen en uploaden…" : "+ bijlage"}
            </button>
            <input
              ref={input}
              type="file"
              hidden
              aria-label="Bijlage toevoegen"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) upload.mutate(f);
                e.target.value = "";
              }}
            />
          </>
        )}
      </div>
      {!item.attachments.length && <div className="muted small">Geen bijlagen.</div>}
      {item.attachments.map((a) => (
        <div key={a.id} className="wv-field-row">
          <span className="wv-field-value">{a.fileName}</span>
          <span className="muted small">{a.sizeName}</span>
          <span className="wv-field-actions">
            <button className="btn btn-ghost" onClick={() => download.mutate(a)} disabled={download.isPending}>
              Downloaden
            </button>
            {!item.deletedDate && item.edit && (
              <button
                className="btn btn-ghost btn-danger-text"
                onClick={() => confirm(`Bijlage "${a.fileName}" verwijderen?`) && remove.mutate(a)}
                disabled={remove.isPending}
              >
                Verwijderen
              </button>
            )}
          </span>
        </div>
      ))}
      <ErrorBox error={download.error ?? upload.error ?? remove.error} />
    </div>
  );
}

// --------------------------------------------------------------------------- bewerken

function ItemEditor({
  initial,
  folders,
  orgs,
  items,
  userKey,
  notice,
  onCancel,
  onSaved,
}: {
  initial: ItemView;
  folders: FolderView[];
  orgs: OrgView[];
  items: ItemView[];
  userKey: UserKey;
  /** Uitleg boven het formulier, bv. wat niet mee ging bij klonen. */
  notice?: string | null;
  onCancel: () => void;
  onSaved: (id: string) => void;
}) {
  const { request } = useWebVault();
  const qc = useQueryClient();
  const passkeysOn = usePluginOn("passkeys");
  const sshOn = usePluginOn("ssh-kluis");
  const [v, setV] = useState<ItemView>(() => structuredClone({ ...initial, raw: null }));
  const isNew = !initial.id;
  const writableOrgs = orgs.filter((o) => o.manager || writableCollections(o).length > 0);
  const currentOrg = orgs.find((o) => o.id === v.organizationId);
  const set = (patch: Partial<ItemView>) => setV((cur) => ({ ...cur, ...patch }));
  const setLogin = (patch: Partial<ItemView["login"]>) => setV((cur) => ({ ...cur, login: { ...cur.login, ...patch } }));
  const setCard = (patch: Partial<ItemView["card"]>) => setV((cur) => ({ ...cur, card: { ...cur.card, ...patch } }));

  const save = useMutation({
    mutationFn: async () => {
      const full = withPasswordHistory({ ...v, raw: initial.raw }, isNew ? null : initial);
      const body = await encryptCipher(full, userKey);
      const res =
        isNew && v.organizationId
          ? await request<RawCipher>("POST", "/api/ciphers/create", { cipher: body, collectionIds: v.collectionIds })
          : isNew
            ? await request<RawCipher>("POST", "/api/ciphers", body)
            : await request<RawCipher>("PUT", `/api/ciphers/${initial.id}`, body);
      await qc.invalidateQueries({ queryKey: SYNC_KEY });
      return res.id;
    },
    onSuccess: onSaved,
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    save.mutate();
  };

  return (
    <form className="form wv-editor" onSubmit={submit}>
      <div className="wv-view-head">
        <h2>{isNew ? `Nieuw item: ${CIPHER_TYPES[v.type].toLowerCase()}` : `${v.name || "Item"} bewerken`}</h2>
      </div>
      {notice && (
        <p className="muted small" role="status">
          {notice}
        </p>
      )}
      <div className="grid-form">
        <label className="field">
          <span>Naam</span>
          <input required autoFocus={isNew} value={v.name} onChange={(e) => set({ name: e.target.value })} />
        </label>
        {!v.organizationId && (
          <label className="field">
            <span>Map</span>
            <select aria-label="Map" value={v.folderId ?? ""} onChange={(e) => set({ folderId: e.target.value || null })}>
              <option value="">Geen map</option>
              {folders.map((f) => (
                <option key={f.id} value={f.id}>
                  {f.name}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      {isNew && writableOrgs.length > 0 && (
        <div className="grid-form">
          <label className="field">
            <span>Bewaren in</span>
            <select
              aria-label="Bewaren in"
              value={v.organizationId ?? ""}
              onChange={(e) => {
                const o = writableOrgs.find((x) => x.id === e.target.value);
                const first = o ? writableCollections(o)[0]?.id : undefined;
                set({ organizationId: o?.id ?? null, collectionIds: first ? [first] : [], folderId: null });
              }}
            >
              <option value="">Mijn kluis (persoonlijk)</option>
              {writableOrgs.map((o) => (
                <option key={o.id} value={o.id}>
                  Gedeeld: {o.name}
                </option>
              ))}
            </select>
          </label>
          {currentOrg && (
            <fieldset className="field">
              <span>Collecties</span>
              {writableCollections(currentOrg).map((c) => (
                <label key={c.id} className="check">
                  <input
                    type="checkbox"
                    checked={v.collectionIds.includes(c.id)}
                    onChange={(e) =>
                      set({
                        collectionIds: e.target.checked
                          ? [...v.collectionIds, c.id]
                          : v.collectionIds.filter((x) => x !== c.id),
                      })
                    }
                  />
                  {c.name}
                </label>
              ))}
            </fieldset>
          )}
        </div>
      )}

      {v.type === 1 && (
        <>
          <UsernameInput
            value={v.login.username}
            onChange={(username) => setLogin({ username })}
            website={v.login.uris.find((u) => u.uri.trim())?.uri ?? null}
          />
          <PasswordInput value={v.login.password} onChange={(password) => setLogin({ password })} />
          <label className="field">
            <span>TOTP-sleutel (base32 of otpauth://)</span>
            <input autoComplete="off" className="mono" value={v.login.totp} onChange={(e) => setLogin({ totp: e.target.value })} />
          </label>
          {passkeysOn && initial.login.passkeys.length > 0 && (
            <div className="field">
              <span>Passkeys</span>
              {v.login.passkeys.map((p, n) => (
                <div key={n} className="row">
                  <span className="grow">{passkeyLabel(p)}</span>
                  <button
                    type="button"
                    className="btn btn-ghost btn-danger-text"
                    disabled={Boolean(p.raw)}
                    aria-label={`Passkey ${passkeyLabel(p)} verwijderen`}
                    onClick={() => setLogin({ passkeys: v.login.passkeys.filter((_, i) => i !== n) })}
                  >
                    Verwijderen
                  </button>
                </div>
              ))}
              {v.login.passkeys.length < initial.login.passkeys.length && (
                <p className="muted small" role="status">
                  Na Opslaan is de passkey weg uit je kluis. De site kent hem nog: verwijder hem daar ook (bij je
                  beveiligingsinstellingen).
                </p>
              )}
            </div>
          )}
          <div className="field">
            <span>Websites</span>
            {v.login.uris.map((u, n) => (
              <div key={n} className="row">
                <input
                  aria-label={`Website ${n + 1}`}
                  placeholder="https://"
                  value={u.uri}
                  onChange={(e) =>
                    setLogin({ uris: v.login.uris.map((x, i) => (i === n ? { ...x, uri: e.target.value } : x)) })
                  }
                />
                <button
                  type="button"
                  className="btn btn-ghost"
                  aria-label={`Website ${n + 1} weghalen`}
                  onClick={() => setLogin({ uris: v.login.uris.filter((_, i) => i !== n) })}
                >
                  ×
                </button>
              </div>
            ))}
            <div>
              <button type="button" className="btn-link" onClick={() => setLogin({ uris: [...v.login.uris, { uri: "", match: null }] })}>
                + website
              </button>
            </div>
          </div>
        </>
      )}

      {v.type === 3 && (
        <div className="grid-form">
          <label className="field">
            <span>Kaarthouder</span>
            <input value={v.card.cardholderName} onChange={(e) => setCard({ cardholderName: e.target.value })} />
          </label>
          <label className="field">
            <span>Merk</span>
            <select aria-label="Merk" value={v.card.brand} onChange={(e) => setCard({ brand: e.target.value })}>
              {[...new Set(["", "Visa", "Mastercard", "Amex", "Maestro", "Bancontact", "Discover", "Other", v.card.brand])].map((b) => (
                <option key={b} value={b}>
                  {b === "" ? "—" : b === "Other" ? "Andere" : b}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Kaartnummer</span>
            <input autoComplete="off" className="mono" value={v.card.number} onChange={(e) => setCard({ number: e.target.value })} />
          </label>
          <label className="field">
            <span>Beveiligingscode</span>
            <input autoComplete="off" className="mono" value={v.card.code} onChange={(e) => setCard({ code: e.target.value })} />
          </label>
          <label className="field">
            <span>Vervalmaand</span>
            <select aria-label="Vervalmaand" value={v.card.expMonth} onChange={(e) => setCard({ expMonth: e.target.value })}>
              <option value="">—</option>
              {Array.from({ length: 12 }, (_, i) => String(i + 1)).map((m) => (
                <option key={m} value={m}>
                  {m.padStart(2, "0")}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Vervaljaar</span>
            <input inputMode="numeric" value={v.card.expYear} onChange={(e) => setCard({ expYear: e.target.value })} />
          </label>
        </div>
      )}

      {v.type === 4 && (
        <div className="grid-form">
          {IDENTITY_FIELDS.map(([k, label]) => (
            <label key={k} className="field">
              <span>{label}</span>
              <input value={v.identity[k]} onChange={(e) => set({ identity: { ...v.identity, [k]: e.target.value } })} />
            </label>
          ))}
        </div>
      )}

      {v.type === 5 && sshOn && <SshKeyEditor v={v} setV={setV} items={items} />}
      {v.type === 5 && !sshOn && (
        <>
          <label className="field">
            <span>Private sleutel</span>
            <textarea rows={5} className="mono" value={v.sshKey.privateKey} onChange={(e) => set({ sshKey: { ...v.sshKey, privateKey: e.target.value } })} />
          </label>
          <label className="field">
            <span>Publieke sleutel</span>
            <textarea rows={2} className="mono" value={v.sshKey.publicKey} onChange={(e) => set({ sshKey: { ...v.sshKey, publicKey: e.target.value } })} />
          </label>
          <label className="field">
            <span>Vingerafdruk</span>
            <input className="mono" value={v.sshKey.keyFingerprint} onChange={(e) => set({ sshKey: { ...v.sshKey, keyFingerprint: e.target.value } })} />
          </label>
        </>
      )}

      <label className="field">
        <span>Notities</span>
        <textarea rows={v.type === 2 ? 10 : 4} value={v.notes} onChange={(e) => set({ notes: e.target.value })} />
      </label>

      <div className="field">
        <span>Eigen velden</span>
        {v.fields.map((f, n) => {
          if (sshOn && isSshLinkField(v, f.name)) return null; // bij "Hoort bij" hierboven
          const update = (patch: Partial<typeof f>) => set({ fields: v.fields.map((x, i) => (i === n ? { ...x, ...patch } : x)) });
          return (
            <div key={n} className="row">
              <select aria-label={`Soort veld ${n + 1}`} value={f.type} onChange={(e) => update({ type: Number(e.target.value), value: "" })}>
                {Object.entries(FIELD_TYPES).map(([t, label]) => (
                  <option key={t} value={t}>
                    {label}
                  </option>
                ))}
                {f.type === 3 && <option value={3}>Gekoppeld</option>}
              </select>
              <input aria-label={`Naam veld ${n + 1}`} placeholder="Naam" value={f.name} onChange={(e) => update({ name: e.target.value })} />
              {f.type === 2 ? (
                <input
                  type="checkbox"
                  aria-label={`Waarde veld ${n + 1}`}
                  checked={f.value === "true"}
                  onChange={(e) => update({ value: e.target.checked ? "true" : "false" })}
                />
              ) : (
                <input
                  aria-label={`Waarde veld ${n + 1}`}
                  placeholder="Waarde"
                  type={f.type === 1 ? "password" : "text"}
                  autoComplete="off"
                  value={f.value}
                  disabled={f.type === 3}
                  onChange={(e) => update({ value: e.target.value })}
                />
              )}
              <button type="button" className="btn btn-ghost" aria-label={`Veld ${n + 1} weghalen`} onClick={() => set({ fields: v.fields.filter((_, i) => i !== n) })}>
                ×
              </button>
            </div>
          );
        })}
        <div>
          <button type="button" className="btn-link" onClick={() => set({ fields: [...v.fields, { name: "", value: "", type: 0, linkedId: null }] })}>
            + veld
          </button>
        </div>
      </div>

      <label className="check">
        <input type="checkbox" checked={v.favorite} onChange={(e) => set({ favorite: e.target.checked })} />
        Favoriet
      </label>
      <label className="check">
        <input type="checkbox" checked={v.reprompt} onChange={(e) => set({ reprompt: e.target.checked })} />
        Master password opnieuw vragen om dit item te bekijken
      </label>

      <ErrorBox error={save.error} />
      <div className="form-actions row">
        <button type="button" className="btn" onClick={onCancel}>
          Annuleren
        </button>
        <button className="btn btn-primary" disabled={save.isPending || !v.name.trim()}>
          {save.isPending ? "Versleutelen en opslaan…" : "Opslaan"}
        </button>
      </div>
    </form>
  );
}

// Na een wijziging van de instellingen telt pas het wachtwoord dat 1 s bleef staan voor de
// geschiedenis: anders vult elke tik in "Lengte" die met wachtwoorden die niemand zag.
const HISTORY_SETTLE_MS = 1000;

function PasswordInput({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const { key, email } = useWebVault();
  const [shown, setShown] = useState(false);
  const [choice, setChoice] = useState<GeneratorChoice>(loadChoice);
  const [showOpts, setShowOpts] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  // Generatorgeschiedenis (backlog 182): elk gemaakt wachtwoord, versleuteld en enkel in deze browser.
  const pending = useRef<{ value: string; timer: number } | null>(null);
  const remember = useRef((secret: string) => {
    if (key && email) addToHistory(email, key, secret).catch(() => undefined);
  });
  const settle = () => {
    const p = pending.current;
    if (!p) return;
    window.clearTimeout(p.timer);
    pending.current = null;
    remember.current(p.value);
  };
  // Annuleren of opslaan binnen die seconde: het laatste wachtwoord telt toch.
  useEffect(() => settle, []); // eslint-disable-line react-hooks/exhaustive-deps -- enkel bij het sluiten; settle leest alleen refs
  const [genError, setGenError] = useState<Error | null>(null);
  const generate = async (c = choice, viaSettings = false) => {
    let secret: string;
    try {
      // Een wachtwoord komt meteen, in dezelfde klik; een wachtzin wacht de eerste keer op de woordenlijst
      // (die laadt pas dan, backlog 267).
      const out = generateSecret(c);
      secret = typeof out === "string" ? out : await out;
    } catch {
      setGenError(new Error("De woordenlijst voor een wachtzin laadde niet. Probeer het opnieuw."));
      return;
    }
    setGenError(null);
    onChange(secret);
    setShown(true);
    if (pending.current) window.clearTimeout(pending.current.timer);
    pending.current = null;
    if (viaSettings) pending.current = { value: secret, timer: window.setTimeout(settle, HISTORY_SETTLE_MS) };
    else remember.current(secret);
  };
  const update = (next: GeneratorChoice) => {
    setChoice(next);
    saveChoice(next);
    void generate(next, true);
  };
  const setPw = (patch: Partial<GeneratorOptions>) => update({ ...choice, password: { ...choice.password, ...patch } });
  const setPp = (patch: Partial<PassphraseOptions>) =>
    update({ ...choice, passphrase: { ...choice.passphrase, ...patch } });
  const pw = choice.password;
  const pp = choice.passphrase;
  return (
    <div className="field">
      <span>Wachtwoord</span>
      <div className="row">
        <input
          aria-label="Wachtwoord"
          type={shown ? "text" : "password"}
          autoComplete="new-password"
          className="mono"
          value={value}
          onChange={(e) => onChange(e.target.value)}
        />
        <button type="button" className="btn btn-ghost" onClick={() => setShown(!shown)}>
          {shown ? "Verbergen" : "Tonen"}
        </button>
        <button type="button" className="btn" onClick={() => void generate()}>
          Genereren
        </button>
        <button
          type="button"
          className="btn btn-ghost"
          onClick={() => setShowOpts(!showOpts)}
          aria-expanded={showOpts}
          aria-label="Instellingen van de generator"
        >
          ⚙
        </button>
      </div>
      {showOpts && (
        <div className="row wrap wv-gen small">
          <label className="row">
            Soort
            <select
              aria-label="Soort"
              value={choice.kind}
              onChange={(e) => update({ ...choice, kind: e.target.value as GeneratorChoice["kind"] })}
            >
              <option value="password">Wachtwoord</option>
              <option value="passphrase">Wachtzin</option>
            </select>
          </label>
          {choice.kind === "password" ? (
            <>
              <label className="row">
                Lengte
                <input
                  type="number"
                  min={8}
                  max={128}
                  value={pw.length}
                  onChange={(e) => setPw({ length: Number(e.target.value) })}
                  style={{ width: 72 }}
                />
              </label>
              {(
                [
                  ["upper", "A-Z"],
                  ["lower", "a-z"],
                  ["digits", "0-9"],
                  ["symbols", "!@#$"],
                ] as const
              ).map(([k, label]) => (
                <label key={k} className="check">
                  <input type="checkbox" checked={pw[k]} onChange={(e) => setPw({ [k]: e.target.checked })} />
                  {label}
                </label>
              ))}
            </>
          ) : (
            <>
              <label className="row">
                Woorden
                <input
                  type="number"
                  min={3}
                  max={20}
                  value={pp.words}
                  onChange={(e) => setPp({ words: Number(e.target.value) })}
                  style={{ width: 64 }}
                />
              </label>
              <label className="row">
                Scheiding
                <input
                  aria-label="Scheidingsteken"
                  value={pp.separator}
                  maxLength={3}
                  onChange={(e) => setPp({ separator: e.target.value })}
                  style={{ width: 48 }}
                />
              </label>
              <label className="check">
                <input type="checkbox" checked={pp.capitalize} onChange={(e) => setPp({ capitalize: e.target.checked })} />
                Hoofdletter
              </label>
              <label className="check">
                <input type="checkbox" checked={pp.number} onChange={(e) => setPp({ number: e.target.checked })} />
                Cijfer
              </label>
              <span className="muted">≈ {passphraseBits(pp)} bits</span>
            </>
          )}
          <button type="button" className="btn-link" onClick={() => setHistoryOpen(true)}>
            Geschiedenis…
          </button>
        </div>
      )}
      <ErrorBox error={genError} />
      {historyOpen && (
        <Suspense fallback={null}>
          <GeneratorHistoryDialog
            onClose={() => setHistoryOpen(false)}
            onUse={(secret) => {
              onChange(secret);
              setShown(true);
              setHistoryOpen(false);
            }}
          />
        </Suspense>
      )}
    </div>
  );
}

// --------------------------------------------------------------------------- mappen

function FolderDialog({
  folder,
  userKey,
  onClose,
  onDeleted,
}: {
  folder: FolderView | "new" | null;
  userKey: UserKey;
  onClose: () => void;
  onDeleted: (id: string) => void;
}) {
  const { request } = useWebVault();
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const existing = folder && folder !== "new" ? folder : null;
  useEffect(() => setName(existing?.name ?? ""), [folder, existing?.name]);
  const done = async () => {
    await qc.invalidateQueries({ queryKey: SYNC_KEY });
    onClose();
  };
  const save = useMutation({
    mutationFn: async () => {
      const body = { name: await encryptText(name.trim(), userKey) };
      if (existing) await request("PUT", `/api/folders/${existing.id}`, body);
      else await request("POST", "/api/folders", body);
    },
    onSuccess: done,
  });
  const remove = useMutation({
    mutationFn: async () => {
      if (!existing) return;
      await request("DELETE", `/api/folders/${existing.id}`);
      onDeleted(existing.id);
    },
    onSuccess: done,
  });
  return (
    <Modal title={existing ? "Map bewerken" : "Nieuwe map"} open={folder !== null} onClose={onClose}>
      <form
        className="form"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <label className="field">
          <span>Naam</span>
          <input autoFocus required value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <ErrorBox error={save.error ?? remove.error} />
        <div className="form-actions row">
          {existing && (
            <button
              type="button"
              className="btn btn-ghost btn-danger-text"
              disabled={remove.isPending}
              onClick={() => confirm(`Map "${existing.name}" verwijderen? De items blijven bestaan, zonder map.`) && remove.mutate()}
            >
              Verwijderen
            </button>
          )}
          <button className="btn btn-primary" disabled={save.isPending || !name.trim()}>
            Opslaan
          </button>
        </div>
      </form>
    </Modal>
  );
}
