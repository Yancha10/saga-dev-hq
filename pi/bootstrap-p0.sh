#!/bin/bash
# Jarvis · Raspberry Pi 5 — fase P0 (spec: "Fases de la Pi").
# Idempotente: se puede repetir. Se ejecuta en la Pi como el usuario administrador, con sudo.
# Instala solo lo de P0: Tailscale, SQLite, ntfy, Restic, auditorías y la cola firmada.
# Nunca instala CLIs de IA ni guarda credenciales de IA o tokens de GitHub con escritura.
set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/Yancha10/saga-dev-hq.git}"
ROOT=/srv/hq
say() { printf '\n== %s\n' "$*"; }

[ "$(uname -m)" = "aarch64" ] || { echo "Esto es para la Pi (aarch64)."; exit 1; }
grep -q "Raspberry Pi 5" /proc/device-tree/model 2>/dev/null || echo "aviso: no parece una Pi 5; sigo igualmente"

say "Paquetes base"
sudo apt-get update -qq
sudo apt-get install -y -qq git sqlite3 python3 curl ca-certificates openssl restic chrony jq unattended-upgrades

say "Usuarios: hq-infra (cola y avisos), hq-sandbox (tests, sin sudo), hq-backup (copias)"
for u in hq-infra hq-sandbox hq-backup; do
  id "$u" >/dev/null 2>&1 || sudo useradd --system --create-home --shell /usr/sbin/nologin "$u"
done
sudo deluser hq-sandbox sudo >/dev/null 2>&1 || true

say "Árbol /srv/hq"
sudo mkdir -p $ROOT/{app,etc,jobs,previews,reports,audits,backups}
sudo chown -R hq-infra:hq-infra $ROOT/app $ROOT/etc $ROOT/reports $ROOT/audits
sudo chown hq-sandbox:hq-sandbox $ROOT/jobs $ROOT/previews
sudo chown hq-backup:hq-backup $ROOT/backups
sudo chmod 750 $ROOT/etc $ROOT/backups
sudo chmod 755 $ROOT
sudo chown hq-infra:hq-infra $ROOT   # la cola crea aquí queue.db

say "Código de la cola (solo lectura para el servicio)"
if [ -d $ROOT/app/.git ]; then sudo -u hq-infra git -C $ROOT/app pull -q; else sudo -u hq-infra git clone -q "$REPO_URL" $ROOT/app; fi

say "Tailscale"
if ! command -v tailscale >/dev/null; then curl -fsSL https://tailscale.com/install.sh | sh; fi
tailscale status >/dev/null 2>&1 || echo ">>> Ejecuta: sudo tailscale up --hostname=jarvis-pi   (inicia sesión con tu cuenta)"

say "ntfy (servidor de avisos, solo dentro de la tailnet)"
if ! command -v ntfy >/dev/null; then
  sudo mkdir -p /etc/apt/keyrings
  sudo curl -fsSL -o /etc/apt/keyrings/ntfy.gpg https://archive.ntfy.sh/apt/keyring.gpg
  echo "deb [arch=arm64 signed-by=/etc/apt/keyrings/ntfy.gpg] https://archive.ntfy.sh/apt stable main" \
    | sudo tee /etc/apt/sources.list.d/ntfy.list >/dev/null
  sudo apt-get update -qq && sudo apt-get install -y -qq ntfy
fi
sudo tee /etc/ntfy/server.yml >/dev/null <<'YML'
# Jarvis: ntfy solo en local; se publica con tailscale serve (sin Funnel).
listen-http: "127.0.0.1:2586"
base-url: "https://jarvis-pi.TAILNET.ts.net:8443"
auth-file: "/var/lib/ntfy/user.db"
auth-default-access: "deny-all"
cache-file: "/var/cache/ntfy/cache.db"
behind-proxy: true
YML
sudo mkdir -p /var/lib/ntfy /var/cache/ntfy
sudo chown ntfy:ntfy /var/lib/ntfy /var/cache/ntfy 2>/dev/null || true
sudo systemctl enable --now ntfy >/dev/null 2>&1 || true

say "Servicios de Jarvis (systemd)"
sudo install -m 644 $ROOT/app/pi/systemd/*.service $ROOT/app/pi/systemd/*.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now jarvis-queue.service jarvis-audit.timer

say "Reloj: los timers de cuota esperan a NTP"
timedatectl show -p NTPSynchronized --value

say "Hecho. Comprueba con: cd $ROOT/app && sudo python3 -m pi.doctor"
echo "Pasos manuales que quedan: ver pi/README.md (tailscale up, tailscale serve, clave pública del Mac, token del Mac, ntfy en el iPhone)."
