import { type ComponentType, lazy, useEffect } from "react";
import { Navigate, Outlet, createBrowserRouter } from "react-router";
import { ApiError, loginUrl } from "./api/client";
import { useMe } from "./api/hooks";
import { Layout } from "./components/Layout";
import { SsoTabsLayout } from "./components/ssoTabs";
import { ErrorBox, Loading } from "./components/ui";
import { loadNamespaces, t } from "./i18n";
import { DashboardPage } from "./pages/Dashboard";
import { LoginPage } from "./pages/Login";

// Enkel de loginpagina en het dashboard zitten in de eerste download. De andere pagina's laden
// pas als je ze opent (Notities met Markdown en grafieken, de kluis met zijn crypto, de
// beheerpagina's). Na een update kan een open tabblad nog naar oude bestandsnamen vragen: dan één
// keer de pagina herladen.
// `ns`: de naamruimten met de teksten van de pagina (src/i18n/locales/<taal>/<naam>.json); die laden
// mee, zodat de pagina meteen in de juiste taal rendert.
function page<K extends string>(load: () => Promise<Record<K, ComponentType<any>>>, name: K, ns: string[] = []) {
  return lazy(() =>
    Promise.all([load(), loadNamespaces(...ns)]).then(
      ([m]) => {
        try {
          sessionStorage.removeItem(RELOAD_KEY);
        } catch {
          /* geen opslag: niets te doen */
        }
        return { default: m[name] };
      },
      (err: unknown) => {
        let reloaded = false;
        try {
          reloaded = sessionStorage.getItem(RELOAD_KEY) === "1";
          if (!reloaded) sessionStorage.setItem(RELOAD_KEY, "1");
        } catch {
          reloaded = true;
        }
        if (!reloaded) window.location.reload();
        throw err;
      },
    ),
  );
}
const RELOAD_KEY = "vx-chunk-reload";

const NotesPage = page(() => import("./pages/Notes"), "NotesPage", ["notesUi"]);
const ConfigsPage = page(() => import("./pages/Configs"), "ConfigsPage", ["configsUi"]);
const LinksPage = page(() => import("./pages/Links"), "LinksPage", ["linksUi"]);
const ShareToLinksPage = page(() => import("./pages/Links"), "ShareToLinks", ["linksUi"]);
const AccessPage = page(() => import("./pages/Access"), "AccessPage", ["authentikUi"]);
const ApplicationDetailPage = page(() => import("./pages/ApplicationDetail"), "ApplicationDetailPage", ["audit", "ssoMigration", "authentikUi", "npmUi"]);
const AuditPageView = page(() => import("./pages/Audit"), "AuditPageView", ["audit"]);
const CatalogPage = page(() => import("./pages/Catalog"), "CatalogPage", ["npmSetup"]);
const ConfigExportsPage = page(() => import("./pages/ConfigExports"), "ConfigExportsPage", ["configsUi"]);
const BrowserExtensionsPage = page(() => import("./pages/BrowserExtensions"), "BrowserExtensionsPage", ["extensions"]);
const IntegrationsPage = page(() => import("./pages/Integrations"), "IntegrationsPage", ["integrations", "npmSetup", "npmUi"]);
const PluginsPage = page(() => import("./pages/Plugins"), "PluginsPage", ["plugins"]);
const SsoPluginsPage = page(() => import("./pages/SsoPlugins"), "SsoPluginsPage", ["ssoPlugins"]);
const SsoBeheerPage = page(() => import("./pages/SsoBeheer"), "SsoBeheerPage", ["sso", "notesUi"]);
const VerloopPage = page(() => import("./pages/Verloop"), "VerloopPage", ["notesUi"]);
const SysteemPage = page(() => import("./pages/Systeem"), "SysteemPage", ["systemStatus"]);
const AboutPage = page(() => import("./pages/About"), "AboutPage");
const NpmConnectionDetailPage = page(() => import("./pages/NpmConnectionDetail"), "NpmConnectionDetailPage", ["npmUi"]);
const NpmConnectionsPage = page(() => import("./pages/NpmConnections"), "NpmConnectionsPage", ["npmUi"]);
const NpmManagePage = page(() => import("./pages/NpmManage"), "NpmManagePage", ["npmUi"]);
const OrganizationDetailPage = page(() => import("./pages/OrganizationDetail"), "OrganizationDetailPage", ["audit", "authentikUi"]);
const OrganizationsPage = page(() => import("./pages/Organizations"), "OrganizationsPage");
const SsoMigrationPage = page(() => import("./pages/SsoMigration"), "SsoMigrationPage", ["ssoMigration", "npmSetup", "authentikUi", "npmUi"]);
const TeamDetailPage = page(() => import("./pages/TeamDetail"), "TeamDetailPage", ["authentikUi"]);
const TeamsPage = page(() => import("./pages/Teams"), "TeamsPage");
const UserDetailPage = page(() => import("./pages/UserDetail"), "UserDetailPage", ["users", "audit"]);
const UsersPage = page(() => import("./pages/Users"), "UsersPage", ["users"]);
const VaultsPage = page(() => import("./pages/Vaults"), "VaultsPage", ["vaults"]);
const VaultPage = page(() => import("./pages/Vault"), "VaultPage", ["myvault", "items", "sharing", "transfer", "notesUi"]);
const MyAppsPage = page(() => import("./pages/MyApps"), "MyAppsPage", ["apps"]);
const SendReceivePage = page(() => import("./pages/SendReceive"), "SendReceivePage", ["send"]);
const SharedCollectionPage = page(() => import("./pages/SharedCollection"), "SharedCollectionPage", ["linksUi"]);
const PublishedNotePage = page(() => import("./pages/PublishedNote"), "PublishedNotePage", ["notesUi"]);
const NewIdentityPage = page(() => import("./pages/NewIdentity"), "NewIdentityPage");

/** Laat enkel ingelogde gebruikers door; anders naar de loginpagina. */
function RequireAuth() {
  const { data, error, isLoading } = useMe();
  const unauthenticated = error instanceof ApiError && error.status === 401;
  useEffect(() => {
    if (unauthenticated) {
      window.location.replace(loginUrl());
    }
  }, [unauthenticated]);
  if (isLoading || unauthenticated) return <Loading />;
  if (error || !data)
    return (
      <div className="content">
        <ErrorBox error={error} />
        <a href={loginUrl()}>{t("ui.app.logInAgain")}</a>
      </div>
    );
  return <Outlet />;
}

// Een Send-link (zoals de Bitwarden-apps ze maken: /#/send/<id>/<sleutel>) naar de publieke pagina,
// vóór de router de URL leest. De sleutel blijft in het #-deel en gaat dus nooit naar een server.
if (window.location.pathname === "/" && window.location.hash.startsWith("#/send/")) {
  window.history.replaceState(null, "", "/send" + window.location.hash);
}

export const router = createBrowserRouter([
  { path: "/login", element: <LoginPage /> },
  // Een onbekende Authentik-identiteit: koppelen aan je account of bewust een nieuw account.
  { path: "/login/nieuw", element: <NewIdentityPage /> },
  // Een Send-link openen kan zonder account.
  { path: "/send", element: <SendReceivePage /> },
  // Een gedeelde collectie uit Links (plugin links-delen): ook zonder account, enkel lezen.
  { path: "/gedeeld", element: <SharedCollectionPage /> },
  // Een gepubliceerde notitie (plugin notities-publiceren): ook zonder account, enkel lezen.
  { path: "/gepubliceerd", element: <PublishedNotePage /> },
  {
    element: <RequireAuth />,
    children: [
      {
        element: <Layout />,
        children: [
          { index: true, element: <DashboardPage /> },
          { path: "vault", element: <VaultPage tab="items" /> },
          { path: "vault/settings", element: <VaultPage tab="settings" /> },
          {
            path: "notes",
            element: <NotesPage />,
          },
          {
            path: "links",
            element: <LinksPage />,
          },
          // Delen > VaultX op je telefoon (manifest, plugin app-installeren): Link toevoegen ingevuld.
          { path: "links/delen", element: <ShareToLinksPage /> },
          { path: "configs", element: <ConfigsPage /> },
          { path: "users", element: <UsersPage /> },
          { path: "kluizen", element: <VaultsPage /> },
          { path: "users/:userId", element: <UserDetailPage /> },
          { path: "organizations", element: <OrganizationsPage /> },
          { path: "organizations/:orgId", element: <OrganizationDetailPage /> },
          { path: "organizations/:orgId/teams/:teamId", element: <TeamDetailPage /> },
          { path: "teams", element: <TeamsPage /> },
          { path: "catalog", element: <CatalogPage /> },
          { path: "catalog/:orgId/:appId", element: <ApplicationDetailPage /> },
          {
            path: "sso",
            element: <SsoTabsLayout />,
            children: [
              { index: true, element: <SsoBeheerPage /> },
              { path: "migratie", element: <SsoMigrationPage /> },
              { path: "plugins", element: <SsoPluginsPage /> },
            ],
          },
          { path: "npm", element: <NpmConnectionsPage /> },
          { path: "npm/:orgId/:connId", element: <NpmConnectionDetailPage /> },
          { path: "npm/:orgId/:connId/beheer", element: <NpmManagePage /> },
          { path: "audit", element: <AuditPageView /> },
          { path: "config-exports", element: <ConfigExportsPage /> },
          { path: "verloop", element: <VerloopPage /> },
          { path: "systeem", element: <SysteemPage /> },
          { path: "over", element: <AboutPage /> },
          { path: "browserextensies", element: <BrowserExtensionsPage /> },
          { path: "instellingen/integraties", element: <IntegrationsPage /> },
          { path: "instellingen/plugins", element: <PluginsPage /> },
          // Oude adressen (bladwijzers) van voor het menu SSO met tabs.
          { path: "sso-plugins", element: <Navigate to="/sso/plugins" replace /> },
          { path: "sso-beheer", element: <Navigate to="/sso" replace /> },
          { path: "toegang", element: <AccessPage /> },
          { path: "mijn-apps", element: <MyAppsPage /> },
        ],
      },
    ],
  },
]);
