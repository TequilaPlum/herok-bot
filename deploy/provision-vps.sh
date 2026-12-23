#!/usr/bin/env bash
# One-time / idempotent VPS provisioning for Personal Hermes Bot on Debian 12.
# Runs on the VPS as root. Safe alongside existing Docker containers or other host services.
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive
APP_DIR="${APP_DIR:-/opt/hermes-bot}"
HERMES_HOME_DIR="${HERMES_HOME_DIR:-/root/.hermes}"

echo "==> [1/6] Ensuring 4GB swap file for Chromium + Bot Desktop memory safety..."
if ! swapon --show | grep -q '/swapfile'; then
  if [ ! -f /swapfile ]; then
    fallocate -l 4G /swapfile || dd if=/dev/zero of=/swapfile bs=1M count=4096 status=none
    chmod 600 /swapfile
    mkswap /swapfile
  fi
  swapon /swapfile
  grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
free -h

echo "==> [2/6] Installing system tools, Bot Desktop (Xvnc/Xfce), real Chromium, CJK fonts, ffmpeg, yt-dlp..."
apt-get update -qq
apt-get install -y --no-install-recommends \
  curl ca-certificates gnupg rsync unzip jq ffmpeg \
  tigervnc-standalone-server xfce4-panel xfwm4 xfdesktop4 xfce4-settings xfce4-terminal \
  dbus-x11 x11-xserver-utils x11-utils x11-xkb-utils xauth \
  fonts-dejavu-core fonts-noto-cjk fonts-noto-color-emoji papirus-icon-theme poppler-utils \
  systemd-timesyncd chromium python3-venv python3-pip
systemctl enable --now systemd-timesyncd || true
timedatectl set-ntp true || true
loginctl enable-linger root || true

if ! command -v yt-dlp >/dev/null 2>&1; then
  curl -fsSL https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp -o /usr/local/bin/yt-dlp
  chmod +x /usr/local/bin/yt-dlp
fi

echo "==> [3/6] Installing Caddy for automatic HTTPS reverse proxy..."
if ! command -v caddy >/dev/null 2>&1; then
  apt-get install -y --no-install-recommends debian-keyring debian-archive-keyring apt-transport-https
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' > /etc/apt/sources.list.d/caddy-stable.list
  apt-get update -qq
  apt-get install -y --no-install-recommends caddy
fi

echo "==> [4/6] Installing uv for fast, isolated Python 3.11 runtime..."
if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi
export PATH="/root/.local/bin:$PATH"

echo "==> [5/6] Preparing Python 3.14 virtualenv under ${APP_DIR}/.venv..."
mkdir -p "$APP_DIR" "$HERMES_HOME_DIR"
if [ -f "${APP_DIR}/pyproject.toml" ]; then
  cd "$APP_DIR"
  uv python install 3.14
  uv venv --python 3.14 .venv --clear
  uv pip install --python .venv/bin/python -e ".[all,messaging,ddgs,google-meet]"
  uv pip install --python .venv/bin/python sympy numpy pypdf
  ln -sf "${APP_DIR}/.venv/bin/hermes" /usr/local/bin/hermes
fi

echo "==> [6/6] Installing systemd unit hermes-personal.service..."
cat > /etc/systemd/system/hermes-personal.service <<EOF
[Unit]
Description=Personal Hermes Bot Gateway & WebApp
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=root
WorkingDirectory=${APP_DIR}
Environment=HOME=/root
Environment=HERMES_HOME=${HERMES_HOME_DIR}
Environment=HERMES_SHARED_BOT_DESKTOP=1
Environment=HERMES_BD_GEOMETRY=1280x800
Environment=PATH=${APP_DIR}/.venv/bin:/root/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
Environment=PYTHONUNBUFFERED=1
ExecStart=${APP_DIR}/.venv/bin/hermes gateway run --external-supervisor
Restart=always
RestartSec=3
LimitNOFILE=65536

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable hermes-personal.service
echo "==> VPS provisioning complete!"
