#!/usr/bin/env bash
# Install the BroomBuster service and its auto-update timer (run once on the host, and after a unit change).
set -euo pipefail
cd "$(dirname "$0")/.."
trap '[ $? = 0 ] || echo "install.sh failed: auto-deploy stays paused until it completes" >&2' EXIT

# No deploy while installing: stop the timer, let a running update finish.
sudo systemctl stop broombuster-update.timer 2>/dev/null || true
while systemctl is-active --quiet broombuster-update.service; do sleep 1; done

UV_PYTHON_PREFERENCE=only-system uv sync --locked --extra api --compile-bytecode
mkdir -p "$HOME/.cache/uv"   # writable for the update service (missing paths are skipped)

# Sign-in settings (secrets): created once, edited by hand.
[ -f .env ] || install -m 600 .env.example .env

# The service can write only /var/lib/broombuster, so a BB_DB in .env must point there.
if grep '^BB_DB=' .env | grep -Evq '^BB_DB="?/var/lib/broombuster/[^/.][^/]*$'; then
  echo ".env: BB_DB must be under /var/lib/broombuster/ (or remove the line)" >&2
  exit 1
fi

for unit in broombuster.service broombuster-update.service broombuster-update.timer; do
  sed -e "s#__USER__#$(id -un)#g" -e "s#__REPO__#$PWD#g" -e "s#__HOME__#$HOME#g" "deploy/$unit" \
    | sudo tee "/etc/systemd/system/$unit" >/dev/null
done

# The update timer runs as this user and may restart the service, nothing else.
SUDOERS=/etc/sudoers.d/broombuster-update
printf '%s ALL=(root) NOPASSWD: %s restart broombuster\n' "$(id -un)" "$(command -v systemctl)" \
  | sudo tee "$SUDOERS" >/dev/null
sudo chmod 440 "$SUDOERS"
sudo visudo -cf "$SUDOERS" >/dev/null

sudo systemctl daemon-reload
sudo systemctl enable --now broombuster
sudo systemctl restart broombuster
sudo systemctl enable --now broombuster-update.timer
