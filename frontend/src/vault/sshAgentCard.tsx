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
    <Card title={t("myvault.sshAgentCard.title")}>
      <p className="small">
        {t("myvault.sshAgentCard.introBefore")}{" "}<strong>vaultx-ssh-agent</strong>{" "}{t("myvault.sshAgentCard.introAfter")}
      </p>
      <p className="row">
        <span>{t("myvault.sshAgentCard.download")}</span>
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
          {t("myvault.sshAgentCard.runBefore")}{" "}<code>export SSH_AUTH_SOCK=…</code>{" "}{t("myvault.sshAgentCard.runAfter")}
        </li>
        <li>
          {t("myvault.sshAgentCard.configBefore")}{" "}<code>~/.ssh/config</code>{" "}{t("myvault.sshAgentCard.configLine")}{" "}<code>Include ~/.config/vaultx-ssh/ssh_config</code>{t("myvault.sshAgentCard.configMiddle")}{" "}<code>{t("myvault.sshAgentCard.exampleUrl")}</code>{" "}{t("myvault.sshAgentCard.configHost")}{" "}
          <code>ssh proxmox-root</code>{" "}{t("myvault.sshAgentCard.configAfter")}
        </li>
        <li>
          {t("myvault.sshAgentCard.windowsBefore")}{" "}<em>OpenSSH Authentication Agent</em>{" "}{t("myvault.sshAgentCard.windowsAfter")}
        </li>
      </ol>
      <p className="muted small">
        {t("myvault.sshAgentCard.stopBefore")}{" "}<code>node vaultx-ssh-agent.mjs logout</code>{" "}{t("myvault.sshAgentCard.stopAfter")}
      </p>
    </Card>
  );
}
