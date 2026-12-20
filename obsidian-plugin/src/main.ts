// VaultX Sync: Obsidian-plugin die deze kluis synchroniseert met de notities in VaultX.
// Obsidian blijft de editor, met al je community-plugins (Dataview, Tasks, Excalidraw, Kanban,
// Templater, ...): die werken op gewone bestanden. VaultX bewaart alles end-to-end versleuteld en
// toont dezelfde notities in de webinterface.

import {
  type App,
  Modal,
  Notice,
  Platform,
  Plugin,
  PluginSettingTab,
  Setting,
  TAbstractFile,
  TFile,
  getLanguage,
  normalizePath,
  requestUrl,
} from "obsidian";
import { type Http, NeedsTwoFactor, RemoteCache, type Session, VaultXRemote, login, lowerHeaders, refreshSession } from "./api";
import { type LocalFs, type SyncState, emptyState, renameInState, syncOnce, syncable } from "./engine";
import { chooseLanguage, pt } from "./texts";

interface Settings {
  server: string;
  email: string;
  intervalMinutes: number;
  syncConfig: boolean;
  deviceId: string;
  refreshToken?: string;
  rememberToken?: string;
  lastSync?: string;
  state: SyncState;
}

const DEFAULTS: Settings = {
  server: "",
  email: "",
  intervalMinutes: 5,
  syncConfig: false,
  deviceId: "",
  state: emptyState(),
};

const MAX_FILE_BYTES = 25 * 1024 * 1024;

const http: Http = async (req) => {
  const r = await requestUrl({ url: req.url, method: req.method, headers: req.headers, body: req.body, throw: false });
  let text = "";
  try {
    text = r.text;
  } catch {
    text = "";
  }
  return { status: r.status, text, bytes: r.arrayBuffer, headers: lowerHeaders(r.headers) };
};

function deviceType(): number {
  if (Platform.isAndroidApp) return 0;
  if (Platform.isIosApp) return 1;
  if (Platform.isMacOS) return 7;
  if (Platform.isWin) return 6;
  return 8; // Linux-desktop
}

/** Bestanden via de Obsidian-API (zodat de editor en plugins alles meteen zien), .obsidian via de adapter. */
class ObsidianFs implements LocalFs {
  constructor(private app: App) {}

  private hidden(path: string) {
    return path.startsWith(".");
  }

  async list(): Promise<string[]> {
    const out = this.app.vault.getFiles().map((f) => f.path);
    const walk = async (dir: string) => {
      const listing = await this.app.vault.adapter.list(dir);
      out.push(...listing.files);
      for (const sub of listing.folders) await walk(sub);
    };
    if (await this.app.vault.adapter.exists(this.app.vault.configDir)) await walk(this.app.vault.configDir);
    return out;
  }

  async readText(path: string) {
    const f = this.app.vault.getAbstractFileByPath(path);
    return f instanceof TFile ? this.app.vault.read(f) : this.app.vault.adapter.read(path);
  }

  async readBytes(path: string) {
    const f = this.app.vault.getAbstractFileByPath(path);
    return new Uint8Array(f instanceof TFile ? await this.app.vault.readBinary(f) : await this.app.vault.adapter.readBinary(path));
  }

  private async ensureFolder(path: string) {
    const dir = path.split("/").slice(0, -1).join("/");
    if (!dir || (await this.app.vault.adapter.exists(dir))) return;
    if (this.hidden(dir)) await this.app.vault.adapter.mkdir(dir);
    else await this.app.vault.createFolder(dir).catch(() => undefined);
  }

  async writeText(path: string, text: string) {
    path = normalizePath(path);
    const f = this.app.vault.getAbstractFileByPath(path);
    if (f instanceof TFile) return this.app.vault.modify(f, text);
    await this.ensureFolder(path);
    if (this.hidden(path)) return this.app.vault.adapter.write(path, text);
    await this.app.vault.create(path, text);
  }

  async writeBytes(path: string, data: Uint8Array) {
    path = normalizePath(path);
    const buf = data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength) as ArrayBuffer;
    const f = this.app.vault.getAbstractFileByPath(path);
    if (f instanceof TFile) return this.app.vault.modifyBinary(f, buf);
    await this.ensureFolder(path);
    if (this.hidden(path)) return this.app.vault.adapter.writeBinary(path, buf);
    await this.app.vault.createBinary(path, buf);
  }

  async remove(path: string) {
    const f = this.app.vault.getAbstractFileByPath(path);
    // Naar de prullenbak (volgens je Obsidian-instelling), nooit hard weg.
    if (f) await this.app.fileManager.trashFile(f);
    else if (await this.app.vault.adapter.exists(path)) await this.app.vault.adapter.remove(path);
  }

  async rename(from: string, to: string) {
    const f = this.app.vault.getAbstractFileByPath(from);
    await this.ensureFolder(to);
    if (f) await this.app.fileManager.renameFile(f, to);
    else await this.app.vault.adapter.rename(from, to);
  }
}

/** De taal van Obsidian; getLanguage() bestaat pas sinds Obsidian 1.8.7, daarvoor stond ze in localStorage. */
function appLanguage(): string | null {
  try {
    return getLanguage();
  } catch {
    return window.localStorage.getItem("language");
  }
}

export default class VaultXSync extends Plugin {
  settings: Settings = { ...DEFAULTS };
  private session: Session | null = null;
  /** Wat de vorige sync zag (backlog 224): enkel in het geheugen, weg bij vergrendelen. */
  private cache = new RemoteCache();
  private running = false;
  private timer: number | null = null;
  private status!: HTMLElement;

  async onload() {
    chooseLanguage(appLanguage());
    this.settings = { ...DEFAULTS, ...((await this.loadData()) as Partial<Settings> | null) };
    if (!this.settings.deviceId) {
      this.settings.deviceId = crypto.randomUUID();
      await this.save();
    }
    this.status = this.addStatusBarItem();
    this.setStatus();
    this.addSettingTab(new VaultXSettingTab(this.app, this));
    this.addRibbonIcon("refresh-cw", pt("main.vaultxSync"), () => void this.syncNow());
    this.addCommand({ id: "sync", name: pt("main.syncNow"), callback: () => void this.syncNow() });
    this.addCommand({ id: "unlock", name: pt("main.unlock"), callback: () => this.askUnlock() });
    this.addCommand({ id: "lock", name: pt("main.lock"), callback: () => this.lock() });

    // Wijzigingen: na 10 s stilte synchroniseren. Hernoemen: stand meeverhuizen.
    const soon = () => this.schedule(10_000);
    this.registerEvent(this.app.vault.on("modify", soon));
    this.registerEvent(this.app.vault.on("create", soon));
    this.registerEvent(this.app.vault.on("delete", soon));
    this.registerEvent(
      this.app.vault.on("rename", (file: TAbstractFile, oldPath: string) => {
        this.settings.state = renameInState(this.settings.state, oldPath, file.path);
        void this.save();
        soon();
      }),
    );
    this.registerInterval(window.setInterval(() => void this.syncNow(true), Math.max(1, this.settings.intervalMinutes) * 60_000));
    this.app.workspace.onLayoutReady(() => {
      if (this.settings.server && this.settings.email) this.askUnlock();
    });
  }

  onunload() {
    this.lock();
  }

  async save() {
    await this.saveData(this.settings);
  }

  private setStatus(text?: string) {
    const locked = !this.session;
    this.status.setText(text ?? (locked ? pt("main.vaultxLocked") : `VaultX: ${this.settings.lastSync ? pt("main.synced") : pt("main.ready")}`));
  }

  private schedule(ms: number) {
    if (!this.session) return;
    if (this.timer) window.clearTimeout(this.timer);
    this.timer = window.setTimeout(() => void this.syncNow(true), ms);
  }

  lock() {
    this.session = null; // de user key verdwijnt uit het geheugen
    // En de ontsleutelde notities ook: een nieuw object, zodat een sync die nog loopt niets terugzet.
    this.cache = new RemoteCache();
    this.setStatus();
  }

  askUnlock() {
    if (!this.settings.server || !this.settings.email) {
      new Notice(pt("main.vaultxFirstFillInThe"));
      return;
    }
    new UnlockModal(this.app, this).open();
  }

  async unlock(masterPassword: string, totp?: string) {
    this.session = await login(
      http,
      this.settings.server,
      this.settings.email,
      masterPassword,
      { deviceId: this.settings.deviceId, refreshToken: this.settings.refreshToken, rememberToken: this.settings.rememberToken },
      `Obsidian (${this.app.vault.getName()})`,
      deviceType(),
      totp,
    );
    this.cache = new RemoteCache();
    this.settings.refreshToken = this.session.credentials.refreshToken;
    this.settings.rememberToken = this.session.credentials.rememberToken;
    await this.save();
    this.setStatus();
    await this.syncNow();
  }

  async syncNow(quiet = false) {
    if (!this.session) {
      if (!quiet) this.askUnlock();
      return;
    }
    if (this.running) return;
    this.running = true;
    this.setStatus(pt("main.vaultxWorking"));
    try {
      const remote = new VaultXRemote(http, this.settings.server, this.session, async (s) => {
        const fresh = await refreshSession(http, this.settings.server, s);
        this.session = fresh;
        this.settings.refreshToken = fresh.credentials.refreshToken;
        return fresh;
      }, this.manifest.version);
      remote.cache = this.cache;
      // Backlog 126: VaultX limiteert per toestel. Wacht de sync, dan staat dat in de statusbalk, met
      // één melding per sync (niet bij elke 429 van een grote eerste sync).
      let told = false;
      remote.onWait = (seconds) => {
        this.setStatus(pt("main.vaultxWaitingSecondsSLimit", { seconds }));
        window.setTimeout(() => {
          if (this.running) this.setStatus(pt("main.vaultxWorking"));
        }, seconds * 1000);
        if (!told) {
          told = true;
          new Notice(pt("main.vaultxTooManyRequestsFrom", { seconds }));
        }
      };
      const pluginDir = `${this.app.vault.configDir}/plugins/${this.manifest.id}`;
      const { state, report } = await syncOnce(new ObsidianFs(this.app), remote, this.settings.state, {
        syncConfig: this.settings.syncConfig,
        maxFileBytes: MAX_FILE_BYTES,
        pluginDir,
      });
      this.settings.state = state;
      this.settings.lastSync = new Date().toISOString();
      await this.save();
      this.setStatus();
      for (const c of report.conflicts) new Notice(pt("main.vaultxConflictYourVersionIs", { c }));
      if (report.skipped.length) new Notice(pt("main.vaultxTooLargeNotSynced", { v: report.skipped.join(", ") }));
      if (!quiet) new Notice(pt("main.vaultxPulledInPushedSent", { pulled: report.pulled, pushed: report.pushed, v: report.deletedLocal + report.deletedRemote }));
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      this.setStatus(pt("main.vaultxError"));
      new Notice(`VaultX: ${msg}`);
      if ((err as { status?: number }).status === 401) this.lock();
    } finally {
      this.running = false;
    }
  }

  isUnlocked() {
    return this.session !== null;
  }

  syncablePath(path: string) {
    return syncable(path, { syncConfig: this.settings.syncConfig, pluginDir: `${this.app.vault.configDir}/plugins/${this.manifest.id}` });
  }
}

class UnlockModal extends Modal {
  private password = "";
  private totp = "";
  private needsCode = false;

  constructor(
    app: App,
    private plugin: VaultXSync,
  ) {
    super(app);
  }

  onOpen() {
    this.render();
  }

  private render() {
    const { contentEl } = this;
    contentEl.empty();
    contentEl.createEl("h3", { text: pt("main.unlockVaultx") });
    contentEl.createEl("p", { text: pt("main.emailOnServer", { email: this.plugin.settings.email, server: this.plugin.settings.server }) });
    new Setting(contentEl).setName("Master password").addText((t) => {
      t.inputEl.type = "password";
      t.inputEl.autocomplete = "current-password";
      t.setValue(this.password).onChange((v) => (this.password = v));
      t.inputEl.addEventListener("keydown", (e) => e.key === "Enter" && void this.submit());
      window.setTimeout(() => t.inputEl.focus(), 0);
    });
    if (this.needsCode) {
      new Setting(contentEl).setName(pt("main.codeFromYourAuthenticatorApp")).addText((t) => {
        t.inputEl.inputMode = "numeric";
        t.inputEl.autocomplete = "one-time-code";
        t.onChange((v) => (this.totp = v.trim()));
        t.inputEl.addEventListener("keydown", (e) => e.key === "Enter" && void this.submit());
        window.setTimeout(() => t.inputEl.focus(), 0);
      });
    }
    new Setting(contentEl).addButton((b) => b.setButtonText(pt("main.unlock")).setCta().onClick(() => void this.submit()));
  }

  private async submit() {
    try {
      await this.plugin.unlock(this.password, this.needsCode ? this.totp : undefined);
      this.password = "";
      this.close();
    } catch (err) {
      if (err instanceof NeedsTwoFactor && !this.needsCode) {
        this.needsCode = true;
        this.render();
        return;
      }
      new Notice(`VaultX: ${err instanceof Error ? err.message : String(err)}`);
    }
  }

  onClose() {
    this.password = "";
    this.contentEl.empty();
  }
}

class VaultXSettingTab extends PluginSettingTab {
  constructor(
    app: App,
    private plugin: VaultXSync,
  ) {
    super(app, plugin);
  }

  display() {
    const { containerEl } = this;
    const s = this.plugin.settings;
    containerEl.empty();
    new Setting(containerEl)
      .setName("VaultX-server")
      .setDesc(pt("main.eGHttpsVaultxExample"))
      .addText((t) =>
        t.setValue(s.server).onChange(async (v) => {
          s.server = v.trim();
          await this.plugin.save();
        }),
      );
    new Setting(containerEl).setName(pt("main.emailAddress")).addText((t) =>
      t.setValue(s.email).onChange(async (v) => {
        s.email = v.trim();
        await this.plugin.save();
      }),
    );
    new Setting(containerEl)
      .setName(pt("main.everyHowManyMinutes"))
      .setDesc(pt("main.also10SAfterEvery"))
      .addText((t) =>
        t.setValue(String(s.intervalMinutes)).onChange(async (v) => {
          s.intervalMinutes = Math.max(1, Number.parseInt(v, 10) || 5);
          await this.plugin.save();
        }),
      );
    new Setting(containerEl)
      .setName(pt("main.syncSettings"))
      .setDesc(pt("main.theObsidianFolderThemesCommunity"))
      .addToggle((t) =>
        t.setValue(s.syncConfig).onChange(async (v) => {
          s.syncConfig = v;
          await this.plugin.save();
        }),
      );
    new Setting(containerEl)
      .setName(this.plugin.isUnlocked() ? pt("main.unlocked") : pt("main.locked"))
      .setDesc(s.lastSync ? pt("main.lastSyncV", { v: new Date(s.lastSync).toLocaleString() }) : pt("main.notSyncedYet"))
      .addButton((b) =>
        b.setButtonText(this.plugin.isUnlocked() ? pt("main.syncNow") : pt("main.unlock")).onClick(() => {
          if (this.plugin.isUnlocked()) void this.plugin.syncNow();
          else this.plugin.askUnlock();
        }),
      )
      .addButton((b) =>
        b.setButtonText(pt("main.signOut")).onClick(async () => {
          this.plugin.lock();
          s.refreshToken = undefined;
          s.rememberToken = undefined;
          await this.plugin.save();
          this.display();
        }),
      );
  }
}
