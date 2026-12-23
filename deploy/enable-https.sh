#!/usr/bin/env bash
# Configure automatic HTTPS via Caddy for Personal Hermes WebApp on the VPS.
# Usage (from local Mac):
#   SSHPASS='...' ./deploy/enable-https.sh agent.yourdomain.com
# Or directly on VPS:
#   bash /opt/hermes-bot/deploy/enable-https.sh --local agent.yourdomain.com
set -euo pipefail

LOCAL_MODE=0
if [ "${1:-}" = "--local" ]; then
  LOCAL_MODE=1
  shift
fi

DOMAIN="${1:-}"
if [ -z "$DOMAIN" ]; then
  echo "Usage: $0 [--local] <domain.example.com>"
  exit 1
fi

REMOTE_SCRIPT=$(cat <<'EOS'
set -euo pipefail
DOMAIN="__DOMAIN__"
APP_DIR="/opt/hermes-bot"

# Refuse to silently overwrite an unrelated existing Caddyfile unless FORCE_CADDY=1.
if [[ -s /etc/caddy/Caddyfile ]] && ! grep -qF "${DOMAIN}" /etc/caddy/Caddyfile && [[ "${FORCE_CADDY:-0}" != "1" ]]; then
  echo 'Existing Caddyfile detected for another configuration. Set FORCE_CADDY=1 to overwrite.' >&2
  exit 1
fi

cat > /etc/caddy/Caddyfile <<EOF
${DOMAIN} {
    @static {
        path /assets/* /ds-assets/* /hermes-frames/* /apple-touch-icon.png /manifest.webmanifest /hermes-sprite.png /hermes.png /nous-girl.png /nous-girl-dark.png
    }
    handle @static {
        root * ${APP_DIR}/apps/desktop/dist-webapp
        @manifest path /manifest.webmanifest
        header @manifest Content-Type application/manifest+json
        header @manifest Cache-Control "no-cache"
        @immutable path /assets/*
        header @immutable Cache-Control "public, max-age=31536000, immutable"
        encode zstd gzip
        file_server {
            precompressed zstd gzip
        }
    }

    @display_ws path /api/display/ws
    handle @display_ws {
        reverse_proxy 127.0.0.1:9120 {
            header_up -Sec-WebSocket-Extensions
            flush_interval -1
        }
    }

    handle {
        encode zstd gzip
        reverse_proxy 127.0.0.1:9120 {
            flush_interval -1
        }
    }
}
EOF

"${APP_DIR}/.venv/bin/python" - <<PY
from pathlib import Path
import yaml

p = Path("/root/.hermes/config.yaml")
cfg = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
cfg.setdefault("webapp", {})
cfg["webapp"]["enabled"] = True
cfg["webapp"]["host"] = "127.0.0.1"
cfg["webapp"]["port"] = 9120
cfg["webapp"]["public_url"] = f"https://${DOMAIN}"
p.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
print("Updated webapp.public_url -> https://${DOMAIN}")
PY

systemctl enable --now caddy
systemctl reload caddy || systemctl restart caddy
systemctl restart hermes-personal.service
sleep 2
systemctl is-active caddy hermes-personal.service
echo "HTTPS ready at: https://${DOMAIN}"
EOS
)
REMOTE_SCRIPT="${REMOTE_SCRIPT//__DOMAIN__/${DOMAIN}}"

if [ "$LOCAL_MODE" = "1" ]; then
  bash -c "$REMOTE_SCRIPT"
else
  ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
  # shellcheck source=target.sh
  source "${ROOT_DIR}/deploy/target.sh"
  "${SSH_CMD[@]}" "$VPS_DEST" bash -s <<< "$REMOTE_SCRIPT"
fi
