import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router/dom";
import { ApiError } from "./api/client";
import { router } from "./App";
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

// Plain http op een IP-adres: naar de https-domeinnaam (VAULTX_HTTP_REDIRECT). /login?lokaal=1
// blijft hier werken als noodtoegang wanneer de domeinnaam of NPM plat ligt.
async function httpRedirect(): Promise<boolean> {
  if (location.protocol !== "http:" || new URLSearchParams(location.search).has("lokaal")) return false;
  try {
    const r = await fetch("/auth/methods", { credentials: "same-origin" });
    const target = r.ok ? ((await r.json()) as { redirect_to?: string | null }).redirect_to : null;
    if (!target) return false;
    location.replace(target + location.pathname + location.search + location.hash);
    return true;
  } catch {
    return false;
  }
}

void httpRedirect().then((moved) => {
  if (!moved) render();
});

function render() {
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    </StrictMode>,
  );
}
