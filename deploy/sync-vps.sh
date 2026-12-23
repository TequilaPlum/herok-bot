#!/usr/bin/env bash
# Local Mac -> VPS build, sync, and restart pipeline.
# Usage:
#   ./deploy/sync-vps.sh --web-only   # WebApp assets only, no service restart
#   ./deploy/sync-vps.sh              # Full VPS release including backend restart
# Optional:
#   SKIP_BUILD=1  (skip local webapp build when only editing Python/skills)
#   SYNC_DEPS=1   (re-run uv pip install on VPS after syncing)
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_DIR="${APP_DIR:-/opt/hermes-bot}"

# shellcheck source=target.sh
source "${ROOT_DIR}/deploy/target.sh"
case "${1:-}" in
  --web-only|"") ;;
  *) echo "Usage: $0 [--web-only]" >&2; exit 2 ;;
esac
if [[ -n "${VPS_EXPECTED_HOSTNAME:-}" ]]; then
  "${SSH_CMD[@]}" "$VPS_DEST" "test \"\$(hostname -s)\" = '${VPS_EXPECTED_HOSTNAME}' && test -d '${APP_DIR}/apps/desktop'" </dev/null
else
  "${SSH_CMD[@]}" "$VPS_DEST" "test -d '${APP_DIR}/apps/desktop'" </dev/null
fi

cd "${ROOT_DIR}"

if [ "${SKIP_BUILD:-0}" != "1" ]; then
  echo "==> [1/3] Building customized Hermes WebApp bundle + precompressed assets locally..."
  NODE_VER="$(node -p "require('./pm/lock.json').packages.node.version")"
  if [[ "$(node -p process.versions.node)" != "$NODE_VER" ]]; then
    NODE_BIN="$(npx -y "node@${NODE_VER}" -p 'require("path").dirname(process.execPath)')"
    export PATH="$NODE_BIN:$PATH"
  fi
  PNPM_VER="$(python3 -c "import json; print(json.load(open('pm/lock.json'))['packages']['pnpm']['version'])")"
  npx -y "pnpm@${PNPM_VER}" --filter hermes run build:webapp
  # Precompress static assets so Caddy file_server serves zero-CPU zstd/gzip directly
  find apps/desktop/dist-webapp -type f \( -name '*.js' -o -name '*.css' -o -name '*.svg' -o -name '*.json' -o -name '*.webmanifest' -o -name '*.wasm' \) -size +1024c -print0 | \
    xargs -0 -P 4 -I {} sh -c 'gzip -kf -9 "$1" && (command -v zstd >/dev/null 2>&1 && zstd -q -f -15 -k "$1" || true)' _ {}
fi

if [[ "${1:-}" == --web-only ]]; then
  dist=apps/desktop/dist-webapp
  test -s "$dist/index.html"
  test -s "$dist/renderer-manifest.json"
  echo "==> [2/3] Uploading WebApp assets to ${VPS_HOST}..."
  # Old tabs still request hashed chunks. Publish the entry point only after its dependencies.
  rsync -az --checksum --timeout=90 --no-perms --no-owner --no-group --exclude=/index.html \
    -e "$RSYNC_RSH" "$dist/" "$VPS_DEST:$APP_DIR/$dist/"
  (cd "$dist" && find . -type f ! -path ./index.html -print0 | xargs -0 shasum -a 256) | \
    "${SSH_CMD[@]}" "$VPS_DEST" "cd '$APP_DIR/$dist' && sha256sum --quiet -c -"
  echo "==> [3/3] Switching the WebApp entry point..."
  "${SSH_CMD[@]}" "$VPS_DEST" "cd '$APP_DIR/$dist' && bash -s" <<'CHECK'
set -euo pipefail
runuser -u caddy -- test -r manifest.webmanifest
systemctl is-active --quiet hermes-personal.service
curl -fsS --max-time 10 http://127.0.0.1:9120/login >/dev/null
CHECK
  rsync -az --timeout=45 --checksum --no-perms --no-owner --no-group \
    -e "$RSYNC_RSH" "$dist/index.html" "$VPS_DEST:$APP_DIR/$dist/index.html"
  expected="$(shasum -a 256 "$dist/index.html" | cut -d' ' -f1)"
  "${SSH_CMD[@]}" "$VPS_DEST" "cd '$APP_DIR/$dist' && echo '$expected  index.html' | sha256sum -c - && curl -fsS --max-time 10 http://127.0.0.1:9120/login >/dev/null"
  echo "WebApp published. Bot services unchanged."
  exit 0
fi

echo "==> [2/3] Syncing repository + prebuilt webapp bundle to ${VPS_USER}@${VPS_HOST}:${APP_DIR}..."
# Keep server directory permissions (including Caddy's traverse-only ACL).
rsync -az --no-perms --no-owner --no-group --delete \
  -e "${RSYNC_RSH}" \
  --exclude '.git/' \
  --exclude '.build/' \
  --exclude '/.probe/' \
  --exclude '/.hub-stage/' \
  --exclude '/Task/' \
  --exclude '/.unipi/' \
  --exclude 'node_modules/' \
  --exclude 'apps/*/node_modules/' \
  --exclude 'web/node_modules/' \
  --exclude 'ui-tui/node_modules/' \
  --exclude '.venv/' \
  --exclude '__pycache__/' \
  --exclude '*.pyc' \
  --exclude '.pytest_cache/' \
  --exclude 'tests/' \
  --exclude 'tests-js/' \
  --exclude 'website/' \
  --exclude 'evals/' \
  --exclude 'deploy/.env*' \
  "${ROOT_DIR}/" "${VPS_USER}@${VPS_HOST}:${APP_DIR}/"

echo "==> [3/3] Refreshing personal skills and restarting hermes-personal on VPS..."
"${SSH_CMD[@]}" "${VPS_USER}@${VPS_HOST}" bash -s <<EOF
set -euo pipefail
export PATH="${APP_DIR}/.venv/bin:/root/.local/bin:\$PATH"
if [ "${SYNC_DEPS:-0}" = "1" ]; then
  cd "${APP_DIR}"
  uv pip install --python .venv/bin/python -e .
fi
mkdir -p /root/.hermes/personal_pack /root/.hermes/skills
# Only refresh skills still identical to the previous packaged version.
for src in "${APP_DIR}"/personal_pack/skills/*/; do
  skill=\$(basename "\$src")
  prev="/root/.hermes/personal_pack/skills/\$skill"
  live="/root/.hermes/skills/\$skill"
  if [[ ! -e "\$live" && ! -L "\$live" ]]; then
    cp -a "\$src" "\$live"
  elif [[ ! -L "\$live" && -d "\$prev" ]] && diff -qr --exclude=__pycache__ "\$prev" "\$live" >/dev/null; then
    cp -a "\$src." "\$live/"
  else
    echo "Keeping customized skill: \$skill"
  fi
done
cp -a "${APP_DIR}/personal_pack/." /root/.hermes/personal_pack/
chmod +x /root/.hermes/personal_pack/scripts/*.py || true
if systemctl is-enabled hermes-inbox.service >/dev/null 2>&1; then
  bash "${APP_DIR}/deploy/install-inbox.sh"
fi
if systemctl is-enabled hermes-personal.service >/dev/null 2>&1; then
  systemctl restart hermes-personal.service
  runuser -u caddy -- test -r "${APP_DIR}/apps/desktop/dist-webapp/manifest.webmanifest"
  for _ in \$(seq 1 45); do
    if curl -sf http://127.0.0.1:9120/login >/dev/null 2>&1; then
      break
    fi
    sleep 1
  done
  systemctl is-active hermes-personal.service
  curl -sf http://127.0.0.1:9120/login >/dev/null && echo "==> Healthcheck OK: /login responds 200"
  echo "==> Recent warnings/errors (if any):"
  journalctl -u hermes-personal.service --since "2 minutes ago" --no-pager | grep -E "WARNING|ERROR|Traceback" | tail -n 20 || true
fi
EOF

echo "==> Sync & deploy complete!"
