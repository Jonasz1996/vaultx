// ESSO voor LDAP-apps (punt 3, 30/11): je Authentik-login als kluisitem met "vx:ldap", zodat
// VaultX Invuller hem invult op elke app die via de LDAP-outpost aanmeldt (OPNsense, TrueNAS, …).
// Met een TOTP-sleutel vult de extensie "wachtwoord;code" in, zoals de outpost met MFA verwacht.

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { emptyItem, encryptCipher, type RawCipher } from "../vault/items";
import { useWebVault } from "../vault/webSession";
import { Card, ErrorBox } from "./ui";
import { t } from "../i18n";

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
      if (!key) throw new Error(t("authentikUi.ldapLogin.unlockYourVaultFirst"));
      const item = emptyItem(1);
      item.name = "Authentik (LDAP-apps)";
      item.login.username = username.trim();
      item.login.password = password;
      item.login.totp = mfa === "code" ? totp.trim() : "";
      item.login.uris = [];
      item.notes =
        t("authentikUi.ldapLogin.yourAuthentikLoginForApps") +
        t("authentikUi.ldapLogin.hostsVaultxKnowsAsLdap") +
        (mfa === "code" ? t("authentikUi.ldapLogin.withCodeAfterThePassword") : ".");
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
    <Card title={t("authentikUi.ldapLogin.automaticLoginToLdapApps")}>
      <p className="muted small" style={{ marginTop: 0 }}>
        {apps.length ? t("authentikUi.ldapLogin.vSignIn", { v: apps.join(", ") }) : t("authentikUi.ldapLogin.appsBehindTheLdapOutpost")} {t("authentikUi.ldapLogin.withYourAuthentikAccountSave")} <code>;123456</code> {t("authentikUi.ldapLogin.afterThePasswordItselfWith")}
      </p>
      {done ? (
        <div className="info-box small">
          {t("authentikUi.ldapLogin.savedAs")} <Link to="/vault">Authentik (LDAP-apps)</Link>{t("authentikUi.ldapLogin.theExtensionFetchesItOn")}
        </div>
      ) : !key ? (
        <div className="warn-box small">
          {t("authentikUi.ldapLogin.yourVaultIsLockedIn")} <Link to="/vault">{t("authentikUi.ldapLogin.unlockItOnMyVault")}</Link> {t("authentikUi.ldapLogin.andComeBackAfterwards")}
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
            <span>{t("authentikUi.ldapLogin.usernameInAuthentik")}</span>
            <input required value={username} onChange={(e) => setUsername(e.target.value)} />
          </label>
          <label className="field">
            <span>{t("authentikUi.ldapLogin.passwordInAuthentik")}</span>
            <input
              required
              type="password"
              autoComplete="off"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          <label className="field">
            <span>{t("authentikUi.ldapLogin.secondFactorOnTheLdap")}</span>
            <select value={mfa} onChange={(e) => setMfa(e.target.value as "code" | "push" | "nee")}>
              <option value="code">{t("authentikUi.ldapLogin.codeFromAnAuthenticatorApp")}</option>
              <option value="push">{t("authentikUi.ldapLogin.pushOrOtherNotificationFrom")}</option>
              <option value="nee">{t("authentikUi.ldapLogin.none")}</option>
            </select>
          </label>
          {mfa === "code" && (
            <label className="field">
              <span>{t("authentikUi.ldapLogin.totpKeyOrOtpauthLink")}</span>
              <input autoComplete="off" value={totp} onChange={(e) => setTotp(e.target.value)} />
            </label>
          )}
          <ErrorBox error={create.error} />
          <div className="form-actions">
            <button className="btn btn-primary" disabled={create.isPending || !password || !username.trim()}>
              {t("authentikUi.ldapLogin.saveInMyVault")}
            </button>
          </div>
        </form>
      )}
    </Card>
  );
}
