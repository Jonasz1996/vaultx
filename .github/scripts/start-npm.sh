#!/usr/bin/env bash
# Nginx Proxy Manager starten voor de e2e-jobs van CI (npm-e2e en authentik-e2e, backlog 235).
#
# NPM krijgt poort 81 (beheer), 8080 (http) en 8443 (https) van de runner, niet 80 en 443: die waren
# af en toe bezet ("failed to bind host port for 0.0.0.0:443 ... address already in use") en dan faalde
# authentik-e2e nog vóór de test. De e2e-scripts krijgen --http-port 8080 --https-port 8443 mee; de
# browser blijft gewone URL's gebruiken (resolver_rules in e2e/authentik_npm_e2e.py).
#
# Start de container niet, dan toont dit wie op die poorten luistert en probeert het nog twee keer.
# Antwoordt NPM na drie minuten niet op /api/, dan faalt de stap met de log van de container.
set -u

IMAGE="docker.io/jc21/nginx-proxy-manager:2.16.0"

for attempt in 1 2 3; do
  if docker run -d --name npm -p 81:81 -p 8080:80 -p 8443:443 \
    -v npmdata:/data -v npmle:/etc/letsencrypt "$IMAGE"; then
    for _ in $(seq 1 60); do
      if curl -sf http://localhost:81/api/ >/dev/null; then
        echo "NPM antwoordt op http://localhost:81 (http op 8080, https op 8443)"
        exit 0
      fi
      sleep 3
    done
    echo "::error::NPM antwoordt niet op http://localhost:81/api/"
    docker logs npm 2>&1 | tail -40
    exit 1
  fi
  echo "::warning::NPM-container startte niet (poging $attempt van 3). Wie luistert op 81, 8080 of 8443:"
  sudo ss -ltnp | awk 'NR == 1 || /:(81|8080|8443) /' || true
  docker ps -a --format '{{.Names}}  {{.Status}}  {{.Ports}}' || true
  docker rm -f npm >/dev/null 2>&1 || true
  sleep $((attempt * 10))
done

echo "::error::NPM-container start niet: een poort van de runner blijft bezet (zie hierboven)"
exit 1
