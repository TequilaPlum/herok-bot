#!/usr/bin/env bash
# Opt-in only. Run as root on the personal deployment using its PM-managed Node build.
set -euo pipefail
umask 077
cd /opt/hermes-bot
export HERMES_HOME=/root/.hermes
tools="${HERMES_RUNTIME_DIR:-$PWD/.probe/tools}"
node_bin=$(find "$tools" -path '*/node-*-linux-*/bin/node' -type f | sort -V | tail -1)
npm_bin=$(find "$tools" -path '*/npm-*-linux-*/bin/npm' | sort -V | tail -1)
test -x "$node_bin" && test -x "$npm_bin" || { echo 'Managed Node/npm missing'; exit 1; }
export PATH="$(dirname "$node_bin"):$(dirname "$npm_bin"):$PWD/.venv/bin:$PATH"
hub=personal_pack/hub
data="$HERMES_HOME/personal-data"
test ! -L "$data"
install -d -m 700 "$data" "$HERMES_HOME/personal_pack/hub" "$HERMES_HOME/personal_pack/scripts"
if ! (cd "$hub"; test -f node_modules/.installed-lock && cmp -s package-lock.json node_modules/.installed-lock); then
  npm ci --prefix "$hub" --ignore-scripts --no-audit --no-fund
  cp "$hub/package-lock.json" "$hub/node_modules/.installed-lock"
fi
if [[ ! -f "$data/vapid.json" ]]; then
  test ! -e "$data/vapid.pub"
  node "$hub/sender.cjs" generate > "$data/vapid.tmp"
  mv "$data/vapid.tmp" "$data/vapid.json"
fi
node -e 'process.stdout.write(JSON.parse(require("node:fs").readFileSync(process.argv[1])).publicKey)' "$data/vapid.json" > "$data/vapid.pub"
ln -sfn "$node_bin" "$data/node"
install -m 600 "$hub"/{__init__,records}.py "$HERMES_HOME/personal_pack/hub/"
install -m 700 personal_pack/scripts/records.py "$HERMES_HOME/personal_pack/scripts/"
install -Dm600 personal_pack/skills/personal-records/SKILL.md "$HERMES_HOME/skills/personal-records/SKILL.md"
install -m 644 deploy/hermes-inbox.service /etc/systemd/system/hermes-inbox.service
touch "$data/enabled"
systemctl daemon-reload
systemctl enable hermes-inbox.service
systemctl restart hermes-inbox.service
