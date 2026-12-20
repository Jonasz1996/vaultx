import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router/dom";
import { ApiError, rememberLocal } from "./api/client";
import { router } from "./App";
import { isSsoHash, startBitwardenSso } from "./bitwardenSso";
import { installCrashReporter, reportCrash } from "./crashReporter";
import { installFocusKeeper } from "./focus";
import { ready } from "./i18n";
import "./styles.css";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 15_000,
      refetchOnWindowFocus: false,
      retry: (count, err) => !(err instanceof ApiError && err.status < 500) && count < 2,
    },
  },
});

// Een Bitwarden-app (extensie, desktop, CLI) die via Authentik aanmeldt, opent {webkluis}/#/sso?…:
// geen webinterface, meteen door naar /identity/connect/authorize (plugin bitwarden-sso, zie
// bitwardenSso.ts). Komt die hash in een tabblad waar VaultX al open staat, dan opnieuw laden.
window.addEventListener("hashchange", () => {
  if (isSsoHash(window.location.hash)) window.location.reload();
});
if (isSsoHash(window.location.hash)) {
  void startBitwardenSso(window.location.hash, document.getElementById("root")!);
} else {
  // Standalone (1/12): de webapp stuurt nooit door naar een ander adres (vroeger plain http op een
  // IP naar de domeinnaam). ?lokaal=1 onthouden we voor dit tabblad (zie isLocal).
  rememberLocal();
  // Een knop die tijdens zijn verzoek uitgeschakeld is, krijgt daarna de focus terug (backlog 230).
  installFocusKeeper();
  // Fouten die niemand opving naar Crashrapporten (enkel als die plugin aan staat, zie Layout).
  installCrashReporter();
  // Engels zit in de eerste download; een andere gekozen taal laadt eerst, zodat de pagina niet
  // eerst in het Engels verschijnt.
  void ready().then(render);
}

function render() {
  createRoot(document.getElementById("root")!, {
    // Een fout bij het tekenen die geen enkele foutgrens opving (de pagina wordt dan leeg).
    onUncaughtError: (error) => reportCrash(error, "react"),
  }).render(
    <StrictMode>
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    </StrictMode>,
  );
}
