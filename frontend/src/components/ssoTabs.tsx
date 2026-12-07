// Menu SSO: één plek met tabs voor het overzicht (echte stand uit Authentik), de migratie en de
// SSO-plugins. Elke tab hoort bij zijn plugin; een uitgezette plugin verdwijnt als tab.
import { NavLink, Navigate, Outlet, useLocation } from "react-router";
import { useMe, usePlugins, pluginOn } from "../api/hooks";
import { Loading } from "./ui";

export const SSO_TABS = [
  { to: "/sso", label: "Overzicht", plugin: "sso-beheer", end: true, adminOnly: false },
  { to: "/sso/migratie", label: "Migratie", plugin: "sso-migratie", end: false, adminOnly: false },
  { to: "/sso/plugins", label: "SSO-plugins", plugin: "sso-plugins", end: false, adminOnly: true },
];

export function SsoTabsLayout() {
  const { data: plugins, isError } = usePlugins();
  const { data: me } = useMe();
  const { pathname } = useLocation();
  if (!plugins && !isError) return <Loading />;
  const tabs = SSO_TABS.filter((t) => pluginOn(plugins?.enabled, t.plugin) && (!t.adminOnly || me?.is_admin));
  // Het overzicht staat uit: naar de eerste tab die wel aan staat.
  if (pathname.replace(/\/$/, "") === "/sso" && !tabs.some((t) => t.to === "/sso") && tabs.length) {
    return <Navigate to={tabs[0].to} replace />;
  }
  return (
    <>
      <nav className="tabs" aria-label="SSO">
        {tabs.map((t) => (
          <NavLink key={t.to} to={t.to} end={t.end} className={({ isActive }) => (isActive ? "tab active" : "tab")}>
            {t.label}
          </NavLink>
        ))}
      </nav>
      <Outlet />
    </>
  );
}
