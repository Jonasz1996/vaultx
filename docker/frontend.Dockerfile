# VaultX admin UI (React/Vite) + nginx die ook de backend proxyt.
#   docker build -f docker/frontend.Dockerfile -t vaultx-web .
FROM node:26-alpine AS build
# Dezelfde mappen als in de repo: vite.config.ts bouwt ../obsidian-plugin (VaultX Sync, die
# ../../frontend/src/vault/crypto importeert) en pakt ../extension in (VaultX Invuller, met
# ../LICENSE erbij).
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
COPY obsidian-plugin/ /src/obsidian-plugin/
COPY extension/ /src/extension/
COPY LICENSE /src/LICENSE
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.31-alpine
COPY docker/nginx/default.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /src/frontend/dist /usr/share/nginx/html
ENV VAULTX_BACKEND=backend:8000
EXPOSE 8080
