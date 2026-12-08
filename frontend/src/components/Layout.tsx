import { Suspense } from "react";
import { Link, NavLink, Outlet } from "react-router";
import { logout } from "../api/client";
import { PAGE_PLUGIN, pluginOn, useMe, usePlugins } from "../api/hooks";
import { userLabel } from "../format";
import { VaultKeyProvider } from "../notes/session";
import { WebVaultProvider } from "../vault/webSession";
import { Loading } from "./ui";

const nav = [
  { to: "/", label: "Dashboard", end: true },
  { to: "/mijn-apps", label: "Mijn apps" },
  { to: "/vault", label: "Mijn kluis" },
  { to: "/notes", label: "Notities" },
  { to: "/configs", label: "Configs-kluis" },
  { to: "/links", label: "Links" },
  { to: "/browserextensies", label: "Browserextensies" },
  { to: "/users", label: "Gebruikers", adminOnly: true },
  { to: "/kluizen", label: "Kluizen", adminOnly: true },
  { to: "/organizations", label: "Organisaties" },
  { to: "/teams", label: "Teams" },
  { to: "/catalog", label: "Catalogus" },
  { to: "/sso", label: "SSO" },
  { to: "/toegang", label: "Toegang" },
  { to: "/npm", label: "NPM" },
  { to: "/audit", label: "Audit" },
  { to: "/config-exports", label: "Config-back-up", adminOnly: true },
  { to: "/verloop", label: "Verloopoverzicht" },
  { to: "/systeem", label: "Systeemstatus", adminOnly: true },
  { to: "/instellingen/integraties", label: "Integraties", adminOnly: true },
  { to: "/instellingen/plugins", label: "Plugins", adminOnly: true },
];

export function Layout() {
  const { data: me } = useMe();
  const { data: plugins } = usePlugins();
  return (
    <div className="shell">
      <aside className="sidebar" aria-label="Hoofdmenu">
        <div className="brand">
          <img src="/favicon.svg" alt="" width={28} height={28} />
          <span>VaultX</span>
          <small>admin</small>
        </div>
        <nav aria-label="Pagina's">
          {nav
            .filter((n) => (!n.adminOnly || me?.is_admin) && pluginOn(plugins?.enabled, PAGE_PLUGIN[n.to]))
            .map((n) => (
              <NavLink key={n.to} to={n.to} end={n.end}>
                {n.label}
              </NavLink>
            ))}
        </nav>
        {me && (
          <div className="whoami">
            <Link className="whoami-name" to={`/users/${me.id}`} title="Mijn account">
              {userLabel(me)}
            </Link>
            <div className="muted small">{me.is_admin ? "Instantiebeheerder" : me.email}</div>
            <button className="btn btn-ghost" onClick={() => void logout()}>
              Uitloggen
            </button>
          </div>
        )}
      </aside>
      <main className="content">
        <VaultKeyProvider>
          <WebVaultProvider>
            <Suspense fallback={<Loading />}>
              <Outlet />
            </Suspense>
          </WebVaultProvider>
        </VaultKeyProvider>
      </main>
    </div>
  );
}
