import { Suspense, lazy, useEffect } from "react";
import { Outlet, createBrowserRouter } from "react-router";
import { ApiError, loginUrl } from "./api/client";
import { useMe } from "./api/hooks";
import { Layout } from "./components/Layout";
import { ErrorBox, Loading } from "./components/ui";
import { AccessPage } from "./pages/Access";
import { ApplicationDetailPage } from "./pages/ApplicationDetail";
import { AuditPageView } from "./pages/Audit";
import { CatalogPage } from "./pages/Catalog";
import { ConfigExportsPage } from "./pages/ConfigExports";
import { DashboardPage } from "./pages/Dashboard";
import { LoginPage } from "./pages/Login";
import { NpmConnectionDetailPage } from "./pages/NpmConnectionDetail";
import { NpmConnectionsPage } from "./pages/NpmConnections";
import { NpmManagePage } from "./pages/NpmManage";
import { OrganizationDetailPage } from "./pages/OrganizationDetail";
import { OrganizationsPage } from "./pages/Organizations";
import { SsoMigrationPage } from "./pages/SsoMigration";
import { TeamDetailPage } from "./pages/TeamDetail";
import { TeamsPage } from "./pages/Teams";
import { UserDetailPage } from "./pages/UserDetail";
import { UsersPage } from "./pages/Users";
import { VaultPage } from "./pages/Vault";
import { MyAppsPage } from "./pages/MyApps";

// Notities (Markdown, grafiek, zip) laden pas wanneer je ze opent.
const NotesPage = lazy(() => import("./pages/Notes").then((m) => ({ default: m.NotesPage })));
const LinksPage = lazy(() => import("./pages/Links").then((m) => ({ default: m.LinksPage })));

/** Laat enkel ingelogde gebruikers door; anders naar de loginpagina. */
function RequireAuth() {
  const { data, error, isLoading } = useMe();
  const unauthenticated = error instanceof ApiError && error.status === 401;
  useEffect(() => {
    if (unauthenticated) {
      const next = window.location.pathname + window.location.search + window.location.hash;
      window.location.replace(`/login?next=${encodeURIComponent(next)}`);
    }
  }, [unauthenticated]);
  if (isLoading || unauthenticated) return <Loading />;
  if (error || !data)
    return (
      <div className="content">
        <ErrorBox error={error} />
        <a href={loginUrl()}>Opnieuw inloggen</a>
      </div>
    );
  return <Outlet />;
}

export const router = createBrowserRouter([
  { path: "/login", element: <LoginPage /> },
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
            element: (
              <Suspense fallback={<Loading />}>
                <NotesPage />
              </Suspense>
            ),
          },
          {
            path: "links",
            element: (
              <Suspense fallback={<Loading />}>
                <LinksPage />
              </Suspense>
            ),
          },
          { path: "users", element: <UsersPage /> },
          { path: "users/:userId", element: <UserDetailPage /> },
          { path: "organizations", element: <OrganizationsPage /> },
          { path: "organizations/:orgId", element: <OrganizationDetailPage /> },
          { path: "organizations/:orgId/teams/:teamId", element: <TeamDetailPage /> },
          { path: "teams", element: <TeamsPage /> },
          { path: "catalog", element: <CatalogPage /> },
          { path: "catalog/:orgId/:appId", element: <ApplicationDetailPage /> },
          { path: "sso", element: <SsoMigrationPage /> },
          { path: "npm", element: <NpmConnectionsPage /> },
          { path: "npm/:orgId/:connId", element: <NpmConnectionDetailPage /> },
          { path: "npm/:orgId/:connId/beheer", element: <NpmManagePage /> },
          { path: "audit", element: <AuditPageView /> },
          { path: "config-exports", element: <ConfigExportsPage /> },
          { path: "toegang", element: <AccessPage /> },
          { path: "mijn-apps", element: <MyAppsPage /> },
        ],
      },
    ],
  },
]);
