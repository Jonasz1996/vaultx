// Mijn kluis > Apps, apparaten en beveiliging: vaultx-ssh-agent downloaden (plugin ssh-kluis, backlog 118). Het commando
// wordt mee gebouwd met de webinterface (vite.config.ts) en staat op /ssh/vaultx-ssh-agent.mjs.

import type { VaultStatus } from "../api/types";
import { Checksums, releaseFiles, useRelease } from "../components/downloads";
import { Card } from "../components/ui";
import { useT } from "../i18n";

const DIR = "/ssh";
const FILE = `${DIR}/vaultx-ssh-agent.mjs`;

export function SshAgentCard({ s }: { s: VaultStatus }) {
  const t = useT();
  const release = useRelease(DIR);
  return (
    <Card title="SSH-agent">
      <p className="small">
        Met <strong>vaultx-ssh-agent</strong> gebruiken ssh, git, scp en rsync de SSH-sleutels uit je kluis. De agent
        ontsleutelt op je toestel (Node.js 20 of nieuwer) en houdt de private sleutels enkel in het geheugen: niets op
        schijf, en na 8 uur zonder handtekening vergrendelt hij.
      </p>
      <p className="row">
        <span>Downloaden:</span>
        <a className="btn" href={FILE} download="vaultx-ssh-agent.mjs">
          vaultx-ssh-agent.mjs
        </a>
        {release.data && <span className="muted small">{t("common.download.version", { version: release.data.version })}</span>}
      </p>
      <Checksums entries={releaseFiles(release.data, ["vaultx-ssh-agent.mjs"])} />
      <pre className="command small mono">
        node vaultx-ssh-agent.mjs start --server {s.server_url} --email {s.email}
      </pre>
      <ol className="steps small">
        <li>
          Laat het venster open: de agent loopt tot Ctrl+C. Hij toont de regel <code>export SSH_AUTH_SOCK=…</code>{" "}
          voor je shell.
        </li>
        <li>
          Zet bovenaan <code>~/.ssh/config</code> de regel <code>Include ~/.config/vaultx-ssh/ssh_config</code>. Elke
          login met een adres <code>ssh://gebruiker@host</code> en een gekoppelde sleutel wordt een Host: bv.{" "}
          <code>ssh proxmox-root</code> kiest zelf gebruiker, poort en sleutel.
        </li>
        <li>
          Windows: zet eerst de dienst <em>OpenSSH Authentication Agent</em> uit; ssh en git van Windows vinden de agent
          dan vanzelf.
        </li>
      </ol>
      <p className="muted small">
        Heeft een sleutel een wachtzin, dan vraagt de agent die bij het starten; PuTTY-sleutels (.ppk) zet hij zelf
        om. Wijzigingen in je kluis komen vanzelf binnen, en een nieuwere versie van de agent meldt hij. Stoppen met
        dit toestel: <code>node vaultx-ssh-agent.mjs logout</code> en het toestel afmelden bij Apparaten.
      </p>
    </Card>
  );
}
