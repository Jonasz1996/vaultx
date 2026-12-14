// Menu SSO: één plek met tabs voor het overzicht (echte stand uit Authentik), de migratie en de
// SSO-plugins. Elke tab hoort bij zijn plugin; een uitgezette plugin verdwijnt als tab.
import { NavLink, Navigate, Outlet, useLocation } from "react-router";
import { useMe, usePlugins, pluginOn } from "../api/hooks";
import { useT } from "../i18n";
import { Loading } from "./ui";

/** `label` is een vertaalsleutel. */
export const SSO_TABS = [
  { to: "/sso", label: "sso.tabs.overview", plugin: "sso-beheer", end: true, adminOnly: false },
  { to: "/sso/migratie", label: "sso.tabs.migration", plugin: "sso-migratie", end: false, adminOnly: false },
  { to: "/sso/plugins", label: "sso.tabs.plugins", plugin: "sso-plugins", end: false, adminOnly: true },
];

export function SsoTabsLayout() {
  const { data: plugins, isError } = usePlugins();
  const { data: me } = useMe();
  const { pathname } = useLocation();
  const t = useT();
  if (!plugins && !isError) return <Loading />;
  const tabs = SSO_TABS.filter((x) => pluginOn(plugins?.enabled, x.plugin) && (!x.adminOnly || me?.is_admin));
  // Het overzicht staat uit: naar de eerste tab die wel aan staat.
  if (pathname.replace(/\/$/, "") === "/sso" && !tabs.some((x) => x.to === "/sso") && tabs.length) {
    return <Navigate to={tabs[0].to} replace />;
  }
  return (
    <>
      <nav className="tabs" aria-label="SSO">
        {tabs.map((tab) => (
          <NavLink key={tab.to} to={tab.to} end={tab.end} className={({ isActive }) => (isActive ? "tab active" : "tab")}>
            {t(tab.label)}
          </NavLink>
        ))}
      </nav>
      <Outlet />
    </>
  );
}
