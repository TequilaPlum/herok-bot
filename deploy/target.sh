# Shared by local release commands.
# Configure your target host in deploy/.env.vps (gitignored; see deploy/.env.vps.example).
if [[ -f "${ROOT_DIR}/deploy/.env.vps" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "${ROOT_DIR}/deploy/.env.vps"
  set +a
fi

VPS_HOST="${VPS_HOST:-}"
VPS_PORT="${VPS_PORT:-22}"
VPS_USER="${VPS_USER:-root}"
VPS_EXPECTED_HOSTNAME="${VPS_EXPECTED_HOSTNAME:-}"

if [[ -z "$VPS_HOST" ]]; then
  echo "VPS_HOST is not set. Create deploy/.env.vps (see deploy/.env.vps.example) or export VPS_HOST." >&2
  exit 2
fi

SSH_CMD=(ssh -p "$VPS_PORT" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=12 -o ServerAliveInterval=10 -o ServerAliveCountMax=3)
if [[ -n "${SSHPASS:-}" ]]; then
  export SSHPASS
  SSH_CMD=(sshpass -e "${SSH_CMD[@]}")
else
  SSH_CMD+=(-o BatchMode=yes)
fi
RSYNC_RSH="${SSH_CMD[*]}"
VPS_DEST="${VPS_USER}@${VPS_HOST}"
