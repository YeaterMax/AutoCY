#!/usr/bin/env bash
# One-time setup for an Ubuntu 22.04/24.04 server. Run as root:
#   BRANCH=claude/cyprus-car-listings-pwa-td60me bash <(curl -fsSL https://raw.githubusercontent.com/YeaterMax/AutoCY/claude/cyprus-car-listings-pwa-td60me/deploy/install.sh)
# (the repo must be public while it downloads; make it private again afterwards)
# Re-running it is safe; it updates the code and keeps your settings.
set -euo pipefail

REPO="YeaterMax/AutoCY"
BRANCH="${BRANCH:-main}"
APP=/opt/autocy
ENV_FILE=/etc/autocy.env
DATA=/var/lib/autocy

[ "$(id -u)" = 0 ] || { echo "Run as root (sudo -i first)."; exit 1; }
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:${PATH:-}"
ask() { local v; read -r -p "$1" v </dev/tty; echo "$v"; }
# Visible input on purpose: hidden prompts confuse people pasting into web consoles. Clear the screen after.
ask_secret() { local v; read -r -p "$1" v </dev/tty; echo "$v"; }

echo "==> Packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q git curl gpg python3-venv python3-pip debian-keyring debian-archive-keyring apt-transport-https ufw
if ! command -v caddy >/dev/null; then
  curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/gpg.key | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt > /etc/apt/sources.list.d/caddy-stable.list
  apt-get update -q && apt-get install -y -q caddy
fi

if ! command -v node >/dev/null || ! node -v | grep -qE '^v(1[89]|[2-9][0-9])'; then
  curl -fsSL https://deb.nodesource.com/setup_20.x | bash - >/dev/null
  apt-get install -y -q nodejs
fi

echo "==> Swap (keeps the headless browser from running out of memory on 2 GB)"
if ! swapon --show | grep -q /swapfile; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  grep -q /swapfile /etc/fstab || echo "/swapfile none swap sw 0 0" >> /etc/fstab
fi

echo "==> Code"
id autocy >/dev/null 2>&1 || useradd --system --home "$DATA" --shell /usr/sbin/nologin autocy
mkdir -p "$DATA" && chown autocy:autocy "$DATA"
if [ ! -d "$APP/.git" ]; then
  # Public repo: no token needed. Private repo: use GH_TOKEN or ask for one.
  if ! GIT_TERMINAL_PROMPT=0 git clone -q --branch "$BRANCH" "https://github.com/${REPO}.git" "$APP" 2>/dev/null </dev/null; then
    TOKEN="${GH_TOKEN:-$(ask_secret 'GitHub read-only token for the repo: ')}"
    git clone --branch "$BRANCH" "https://x-access-token:${TOKEN}@github.com/${REPO}.git" "$APP"
  fi
else
  git -C "$APP" fetch -q origin "$BRANCH" && git -C "$APP" checkout -q "$BRANCH" && git -C "$APP" reset -q --hard "origin/$BRANCH"
fi

echo "==> Settings"
if [ ! -f "$ENV_FILE" ]; then
  # No questions: the app password is generated and shown at the end; Monid and the Telegram/Facebook
  # accounts are entered in the app (Sources).
  PASSWORD="${AUTOCY_PASSWORD:-$(openssl rand -base64 12 | tr -dc 'A-Za-z0-9' | head -c 12)}"
  MONID=""
  TG_ID="" TG_HASH=""
  install -m 640 -o root -g autocy /dev/null "$ENV_FILE"
  cat > "$ENV_FILE" <<EOF
AUTOCY_DATA=$DATA
AUTOCY_PASSWORD=$PASSWORD
AUTOCY_SECRET=$(openssl rand -hex 32)
MONID_API_KEY=$MONID
TELEGRAM_API_ID=$TG_ID
TELEGRAM_API_HASH=$TG_HASH
# Optional cap on Monid spend per search run in USD (unset = no cap; spend is shown in the app).
#AUTOCY_MONID_BUDGET=
# Default monthly Monid limit in USD; change it in the app under Sources.
#AUTOCY_MONTHLY_BUDGET=5
# Default schedule (Cyprus time); change it in the app under Sources.
AUTOCY_SCHEDULE=09:00,14:00,20:00
EOF
  chown root:autocy "$ENV_FILE" && chmod 640 "$ENV_FILE"
fi

umask 022
echo "==> Backend"
# Call Python by its full path from a directory that exists: a bare "python3" fails here on some images
# ("Unable to determine path to the running Python interpreter").
cd /
PY=$(readlink -f /usr/bin/python3 2>/dev/null || true)
[ -x "${PY:-}" ] || PY=$(readlink -f "$(command -v python3)")
"$PY" -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q --upgrade pip
"$APP/.venv/bin/pip" install -q -r "$APP/backend/requirements.txt"
chmod -R a+rX "$APP"  # earlier runs may have left the venv unreadable for the service user
"$APP/.venv/bin/patchright" install-deps chromium >/dev/null
sudo -u autocy -H env PLAYWRIGHT_BROWSERS_PATH="$DATA/browsers" "$APP/.venv/bin/patchright" install chromium >/dev/null

echo "==> Frontend"
(cd "$APP/frontend" && npm ci --no-audit --no-fund --loglevel=error && npm run build >/dev/null)
chmod -R a+rX "$APP"

echo "==> Service"
cat > /etc/systemd/system/autocy.service <<EOF
[Unit]
Description=AutoCY
After=network-online.target
Wants=network-online.target

[Service]
User=autocy
EnvironmentFile=$ENV_FILE
Environment=PLAYWRIGHT_BROWSERS_PATH=$DATA/browsers
WorkingDirectory=$APP/backend
ExecStart=$APP/.venv/bin/python -m autocy serve --host 127.0.0.1 --port 8000
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
cat > /usr/local/bin/autocy <<EOF
#!/bin/sh
# Run an AutoCY command as the service user, e.g.: autocy telegram-login | autocy backfill
set -a; . $ENV_FILE; set +a
export PLAYWRIGHT_BROWSERS_PATH=$DATA/browsers
if [ "\$1" = telegram-login ]; then
  if [ -z "\$TELEGRAM_API_ID" ] || [ -z "\$TELEGRAM_API_HASH" ]; then
    echo "Telegram app keys: https://my.telegram.org -> API development tools (any app name works)."
    printf 'api_id: '; read TELEGRAM_API_ID
    printf 'api_hash: '; read TELEGRAM_API_HASH
    sed -i "s/^TELEGRAM_API_ID=.*/TELEGRAM_API_ID=\$TELEGRAM_API_ID/; s/^TELEGRAM_API_HASH=.*/TELEGRAM_API_HASH=\$TELEGRAM_API_HASH/" $ENV_FILE
    export TELEGRAM_API_ID TELEGRAM_API_HASH
  fi
  systemctl stop autocy
  rm -f $DATA/telegram.session
  cd $APP/backend && sudo -E -u autocy $APP/.venv/bin/python -m autocy telegram-login
  systemctl start autocy
  exit
fi
cd $APP/backend && exec sudo -E -u autocy $APP/.venv/bin/python -m autocy "\$@"
EOF
chmod +x /usr/local/bin/autocy
systemctl daemon-reload
systemctl enable -q autocy

# "Update" button in the app: it writes $DATA/update-request; this runs the installer again as root.
cat > /etc/systemd/system/autocy-update.service <<EOF
[Unit]
Description=Update AutoCY from GitHub
[Service]
Type=oneshot
Environment=BRANCH=$BRANCH
ExecStart=/bin/bash -c 'cd $APP && git fetch -q origin "\$BRANCH" && git reset -q --hard "origin/\$BRANCH" && bash deploy/install.sh > $DATA/update.log 2>&1 || echo "update failed (is the GitHub repo public?)" >> $DATA/update.log'
EOF
cat > /etc/systemd/system/autocy-update.path <<EOF
[Unit]
Description=Watch for update requests from the AutoCY app
[Path]
PathChanged=$DATA/update-request
[Install]
WantedBy=multi-user.target
EOF
# Automatic updates: every 10 minutes, if GitHub has a newer version, ask for an update as the button does.
cat > /etc/systemd/system/autocy-autoupdate.service <<EOF
[Unit]
Description=Check GitHub for a newer AutoCY
[Service]
Type=oneshot
Environment=BRANCH=$BRANCH
ExecStart=/bin/bash -c 'cd $APP && git fetch -q origin "\$BRANCH" && [ "\$\$(git rev-parse HEAD)" != "\$\$(git rev-parse FETCH_HEAD)" ] && date +%%s > $DATA/update-request || true'
EOF
cat > /etc/systemd/system/autocy-autoupdate.timer <<EOF
[Unit]
Description=Check GitHub for a newer AutoCY every 10 minutes
[Timer]
OnBootSec=5min
OnUnitActiveSec=10min
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable -q --now autocy-update.path
systemctl enable -q --now autocy-autoupdate.timer
systemctl restart autocy

echo "==> HTTPS"
IP=$(curl -fsS https://api.ipify.org || hostname -I | awk '{print $1}')
HOST="${DOMAIN:-$(echo "$IP" | tr . -).sslip.io}"
cat > /etc/caddy/Caddyfile <<EOF
$HOST {
    encode gzip
    reverse_proxy 127.0.0.1:8000
}
EOF
systemctl reload caddy || systemctl restart caddy
# Keep SSH reachable on whatever port(s) sshd actually uses (some hosts use e.g. 22022, not 22).
SSH_PORTS=$( (sshd -T 2>/dev/null | awk '/^port /{print $2}'; ss -Htlnp 2>/dev/null | awk '/sshd/{n=split($4,a,":"); print a[n]}') | sort -u)
for p in ${SSH_PORTS:-22}; do ufw allow "$p/tcp" >/dev/null; done
ufw allow 80/tcp >/dev/null && ufw allow 443/tcp >/dev/null && ufw --force enable >/dev/null
echo "Firewall: allowing SSH on port(s) ${SSH_PORTS:-22}, plus 80 and 443"

clear 2>/dev/null || true
echo "AutoCY is running at:  https://$HOST"
echo "Firewall: SSH port(s) ${SSH_PORTS:-22}, plus 80 and 443 are open"
echo "Open it on your phone and use 'Add to Home Screen'."
echo
echo "$(git -C "$APP" rev-parse --short HEAD) $(date -u +%Y-%m-%dT%H:%MZ)" > "$DATA/version"
echo "App password:  $(sed -n 's/^AUTOCY_PASSWORD=//p' "$ENV_FILE")"
echo
echo "Next, in the app under Sources: add the Monid key, connect Telegram and Facebook (spare accounts),"
echo "then tap 'Search all sources now'."
