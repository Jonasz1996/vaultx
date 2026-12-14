import { existsSync } from "node:fs";
import { copyFile, mkdir, readFile, writeFile } from "node:fs/promises";
import { fileURLToPath, pathToFileURL } from "node:url";
import { dirname, relative, resolve } from "node:path";
import { type Plugin, build, defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { licenseHeader } from "./scripts/license-header.mjs";
import { writeReleaseInfo } from "./scripts/release-info.mjs";
import { securityTxt } from "./scripts/security-txt.mjs";

const here = fileURLToPath(new URL(".", import.meta.url));

// De Obsidian-plugin VaultX Sync (../obsidian-plugin) wordt mee gebouwd met de webinterface en
// staat daarna in dist/obsidian/vaultx-sync/ (main.js + manifest.json), zodat je hem uit VaultX
// zelf kan downloaden (Notities > ⋯ > Obsidian). Een plugin in plaats van een tweede commando,
// zodat `npm run build -- --outDir dist.new` (update.sh) beide op dezelfde plaats zet. Daarnaast
// vaultx-notes.mjs: dezelfde sync voor een gewone map, zonder Obsidian-plugin (Node 20+, backlog 115),
// en dist/ssh/vaultx-ssh-agent.mjs: de SSH-agent met de sleutels uit de kluis (backlog 118).
function obsidianPlugin(): Plugin {
  let outDir = "dist";
  return {
    name: "vaultx-obsidian-sync",
    apply: "build",
    configResolved(c) {
      outDir = resolve(c.root, c.build.outDir);
    },
    async closeBundle() {
      const src = resolve(here, "../obsidian-plugin");
      if (!existsSync(resolve(src, "src/main.ts"))) {
        this.warn("obsidian-plugin/ ontbreekt: VaultX Sync wordt niet mee gebouwd");
        return;
      }
      const out = resolve(outDir, "obsidian/vaultx-sync");
      await build({
        configFile: false,
        publicDir: false,
        logLevel: "warn",
        resolve: { alias: { "hash-wasm": resolve(here, "node_modules/hash-wasm") } },
        build: {
          outDir: out,
          emptyOutDir: true,
          minify: true,
          sourcemap: false,
          target: "es2022",
          lib: { entry: resolve(src, "src/main.ts"), formats: ["cjs"], fileName: () => "main.js" },
          rollupOptions: {
            external: ["obsidian", "electron"],
            output: {
              exports: "default",
              codeSplitting: false,
              // Na het minifiëren, anders haalt de minifier het commentaar weg.
              postBanner: (chunk) => licenseHeader("VaultX Sync for Obsidian", chunk.moduleIds),
            },
          },
        },
      });
      await mkdir(out, { recursive: true });
      await copyFile(resolve(src, "manifest.json"), resolve(out, "manifest.json"));
      // Het commando: een ES-module voor Node, met de ingebouwde node:-modules extern.
      await build({
        configFile: false,
        publicDir: false,
        logLevel: "warn",
        resolve: { alias: { "hash-wasm": resolve(here, "node_modules/hash-wasm") } },
        ssr: { target: "node", noExternal: true },
        build: {
          outDir: out,
          emptyOutDir: false,
          minify: false,
          sourcemap: false,
          target: "node20",
          ssr: resolve(src, "src/vaultx-notes.ts"),
          rollupOptions: {
            external: [/^node:/],
            output: {
              format: "es",
              entryFileNames: "vaultx-notes.mjs",
              banner: (chunk) => `#!/usr/bin/env node\n${licenseHeader("vaultx-notes", chunk.moduleIds)}`,
              codeSplitting: false,
            },
          },
        },
      });
      // De SSH-agent (Mijn kluis > Apps, apparaten en beveiliging > SSH-agent), op dezelfde manier.
      await build({
        configFile: false,
        publicDir: false,
        logLevel: "warn",
        resolve: { alias: { "hash-wasm": resolve(here, "node_modules/hash-wasm") } },
        ssr: { target: "node", noExternal: true },
        build: {
          outDir: resolve(outDir, "ssh"),
          emptyOutDir: true,
          minify: false,
          sourcemap: false,
          target: "node20",
          ssr: resolve(src, "src/vaultx-ssh-agent.ts"),
          rollupOptions: {
            external: [/^node:/],
            output: {
              format: "es",
              entryFileNames: "vaultx-ssh-agent.mjs",
              banner: (chunk) => `#!/usr/bin/env node\n${licenseHeader("vaultx-ssh-agent", chunk.moduleIds)}`,
              codeSplitting: false,
            },
          },
        },
      });
      // versie.json met de sha256 van elke download (client-apps 14/12, punt 3): de webinterface toont
      // ze bij de knoppen, de commando's melden er een nieuwere versie mee.
      const json = async (file: string) => JSON.parse(await readFile(resolve(src, file), "utf8")) as { version: string };
      await writeReleaseInfo(out, "VaultX Sync", (await json("manifest.json")).version, [
        "main.js",
        "manifest.json",
        "vaultx-notes.mjs",
      ]);
      await writeReleaseInfo(resolve(outDir, "ssh"), "vaultx-ssh-agent", (await json("ssh-agent.json")).version, [
        "vaultx-ssh-agent.mjs",
      ]);
    },
  };
}

// VaultX Invuller (../extension) wordt mee ingepakt: dist/extensies/ krijgt de Chromium-zip, de
// Firefox-XPI en versie.json (extension/build.mjs). De pagina Browserextensies biedt ze aan en de
// extensie zelf leest versie.json om te zien of er een nieuwere versie is.
function invullerPackages(): Plugin {
  let outDir = "dist";
  return {
    name: "vaultx-invuller-packages",
    apply: "build",
    configResolved(c) {
      outDir = resolve(c.root, c.build.outDir);
    },
    async closeBundle() {
      const script = resolve(here, "../extension/build.mjs");
      if (!existsSync(script)) {
        this.warn("extension/ ontbreekt: VaultX Invuller wordt niet mee ingepakt");
        return;
      }
      const { buildPackages } = (await import(pathToFileURL(script).href)) as {
        buildPackages: (out: string) => { version: string };
      };
      buildPackages(resolve(outDir, "extensies"));
    },
  };
}

// Welke npm-pakketten in welk stuk JavaScript zitten (backlog 172), voor `npm run budget`: zo ziet CI
// dat Mermaid, KaTeX en Cytoscape niet in de eerste download of statisch in een pagina belanden.
// Buiten dist/, zodat nginx het niet uitlevert.
const CHUNK_MAP = resolve(here, "node_modules/.cache/vaultx/chunks.json");
const packageOf = (id: string): string | null =>
  /node_modules\/((?:@[^/]+\/)?[^/]+)\//.exec(id.replaceAll("\\", "/"))?.[1] ?? null;

function chunkMap(): Plugin {
  return {
    name: "vaultx-chunk-map",
    apply: "build",
    async generateBundle(_options, bundle) {
      const chunks = Object.values(bundle).flatMap((c) =>
        c.type === "chunk"
          ? [
              {
                file: c.fileName,
                entry: c.isEntry,
                // De pagina of module waar dit stuk voor staat (bv. src/pages/Notes.tsx), los van de hash.
                facade: c.facadeModuleId ? relative(here, c.facadeModuleId).replaceAll("\\", "/") : null,
                imports: c.imports,
                dynamicImports: c.dynamicImports,
                packages: [...new Set(c.moduleIds.map(packageOf).filter((p): p is string => p !== null))].sort(),
              },
            ]
          : [],
      );
      await mkdir(dirname(CHUNK_MAP), { recursive: true });
      await writeFile(CHUNK_MAP, JSON.stringify({ chunks }, null, 1));
    },
  };
}

// /.well-known/security.txt in dist, bij elke build opnieuw (scripts/security-txt.mjs).
function securityTxtFile(): Plugin {
  return {
    name: "vaultx-security-txt",
    apply: "build",
    generateBundle() {
      this.emitFile({ type: "asset", fileName: ".well-known/security.txt", source: securityTxt() });
    },
  };
}

// Dezelfde Permissions-Policy als nginx in productie (PERMISSIONS_POLICY in backend/app/core/headers.py).
const PERMISSIONS_POLICY =
  "accelerometer=(), camera=(), display-capture=(), geolocation=(), gyroscope=(), magnetometer=(), " +
  "microphone=(), midi=(), payment=(), usb=()";

// In ontwikkeling proxyt Vite de backend, zodat cookies first-party blijven
// (zelfde situatie als in productie achter nginx/NPM).
const backend = process.env.VAULTX_BACKEND_URL ?? "http://127.0.0.1:8000";

const proxy = {
  "/api": backend,
  "/auth": backend,
  "/health": backend,
  "/identity": backend,
};

export default defineConfig({
  plugins: [react(), chunkMap(), obsidianPlugin(), invullerPackages(), securityTxtFile()],
  server: {
    port: 5173,
    proxy,
  },
  // `vite preview` (o.a. de e2e-tests) met dezelfde Content-Security-Policy en Permissions-Policy als
  // nginx in productie, zodat een bibliotheek die inline stijlen, eval of een uitgezette functie
  // nodig heeft daar al faalt.
  preview: {
    proxy,
    headers: {
      "Content-Security-Policy":
        "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self' 'wasm-unsafe-eval'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
      "Permissions-Policy": PERMISSIONS_POLICY,
    },
  },
  build: {
    outDir: "dist",
    sourcemap: false,
    // Mermaid brengt grote diagrammotoren mee (elk, cytoscape) die enkel laden als een notitie zo'n
    // diagram bevat. Wat echt telt, de eerste download en de pagina's, bewaakt `npm run budget`.
    chunkSizeWarningLimit: 1600,
  },
});
