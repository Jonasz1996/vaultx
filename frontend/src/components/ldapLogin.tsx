// ESSO voor LDAP-apps (punt 3, 30/11): je Authentik-login als kluisitem met "vx:ldap", zodat
// VaultX Invuller hem invult op elke app die via de LDAP-outpost aanmeldt (OPNsense, TrueNAS, …).
// Met een TOTP-sleutel vult de extensie "wachtwoord;code" in, zoals de outpost met MFA verwacht.

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { emptyItem, encryptCipher, type RawCipher } from "../vault/items";
import { useWebVault } from "../vault/webSession";
import { Card, ErrorBox } from "./ui";

export function LdapLoginCard({ username: suggested, apps }: { username: string; apps: string[] }) {
  const { key, request } = useWebVault();
  const qc = useQueryClient();
  const [username, setUsername] = useState(suggested);
  const [password, setPassword] = useState("");
  const [totp, setTotp] = useState("");
  const [mfa, setMfa] = useState<"code" | "push" | "nee">("code");
  const [done, setDone] = useState(false);

  const create = useMutation({
    mutationFn: async () => {
      if (!key) throw new Error("Ontgrendel eerst je kluis.");
      const item = emptyItem(1);
      item.name = "Authentik (LDAP-apps)";
      item.login.username = username.trim();
      item.login.password = password;
      item.login.totp = mfa === "code" ? totp.trim() : "";
      item.login.uris = [];
      item.notes =
        "Je Authentik-login voor apps die via de LDAP-outpost aanmelden. VaultX Invuller vult hem in op de " +
        "hosts die VaultX als LDAP-app kent" +
        (mfa === "code" ? ", met ;code achter het wachtwoord." : ".");
      item.fields = [
        { name: "vx:ldap", value: "ja", type: 0, linkedId: null },
        { name: "vx:ldap-mfa", value: mfa, type: 0, linkedId: null },
      ];
      await request<RawCipher>("POST", "/api/ciphers", await encryptCipher(item, key));
      void qc.invalidateQueries({ queryKey: ["webvault", "sync"] });
    },
    onSuccess: () => {
      setPassword("");
      setTotp("");
      setDone(true);
    },
  });

  return (
    <Card title="Automatisch inloggen op LDAP-apps (VaultX Invuller)">
      <p className="muted small" style={{ marginTop: 0 }}>
        {apps.length ? `${apps.join(", ")} melden` : "Apps achter de LDAP-outpost melden"} aan met je Authentik-account.
        Bewaar die login één keer in je kluis: VaultX Invuller vult hem dan in op elk van die apps, zonder dat je per
        app een item nodig hebt. Gebruik je een authenticator-app in Authentik, geef dan de sleutel mee: de extensie zet
        zelf <code>;123456</code> achter het wachtwoord. Bij push (Authentik vraagt het op je telefoon) vult ze enkel
        het wachtwoord in.
      </p>
      {done ? (
        <div className="info-box small">
          Bewaard als <Link to="/vault">Authentik (LDAP-apps)</Link>. De extensie haalt het op bij de volgende
          synchronisatie.
        </div>
      ) : !key ? (
        <div className="warn-box small">
          Je kluis is vergrendeld in dit tabblad. <Link to="/vault">Ontgrendel ze op Mijn kluis</Link> en kom daarna
          terug.
        </div>
      ) : (
        <form
          className="form"
          style={{ maxWidth: 520 }}
          onSubmit={(e) => {
            e.preventDefault();
            create.mutate();
          }}
        >
          <label className="field">
            <span>Gebruikersnaam in Authentik</span>
            <input required value={username} onChange={(e) => setUsername(e.target.value)} />
          </label>
          <label className="field">
            <span>Wachtwoord in Authentik</span>
            <input
              required
              type="password"
              autoComplete="off"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          <label className="field">
            <span>Tweede factor op de LDAP-outpost</span>
            <select value={mfa} onChange={(e) => setMfa(e.target.value as "code" | "push" | "nee")}>
              <option value="code">Code uit een authenticator-app (wachtwoord;code)</option>
              <option value="push">Push of andere melding van Authentik</option>
              <option value="nee">Geen</option>
            </select>
          </label>
          {mfa === "code" && (
            <label className="field">
              <span>TOTP-sleutel of otpauth://-link (dezelfde als in je authenticator-app)</span>
              <input autoComplete="off" value={totp} onChange={(e) => setTotp(e.target.value)} />
            </label>
          )}
          <ErrorBox error={create.error} />
          <div className="form-actions">
            <button className="btn btn-primary" disabled={create.isPending || !password || !username.trim()}>
              In mijn kluis bewaren
            </button>
          </div>
        </form>
      )}
    </Card>
  );
}
