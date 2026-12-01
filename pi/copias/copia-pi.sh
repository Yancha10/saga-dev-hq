#!/bin/bash
# Copia cifrada (restic) del estado de la Pi. La lanza el Mac: la Pi nunca abre conexión al Mac.
set -euo pipefail
export PATH=/opt/homebrew/bin:/usr/local/bin:$PATH
REPO="${HQ_COPIAS_REPO:-$HOME/.saga-hq/copias-pi}"
ESPEJO="${HQ_COPIAS_ESPEJO:-$HOME/Library/Mobile Documents/com~apple~CloudDocs/Jarvis-copias-pi-v2}"
PASS="$HOME/.saga-hq/restic-pass"
KEY="$HOME/.ssh/jarvis_pi_ed25519"
export RESTIC_REPOSITORY="$REPO" RESTIC_PASSWORD_FILE="$PASS"
mkdir -p "$HOME/.saga-hq"
if [ ! -f "$PASS" ]; then umask 077; openssl rand -base64 32 > "$PASS"; fi
mkdir -p "$REPO"
restic cat config >/dev/null 2>&1 || restic init -q
for h in jarvis-pi.local 100.126.167.116; do
  if ssh -o BatchMode=yes -o ConnectTimeout=10 -i "$KEY" dani@$h true 2>/dev/null; then HOST=$h; break; fi
done
[ -n "${HOST:-}" ] || { echo "La Pi no responde"; exit 2; }
ssh -o BatchMode=yes -i "$KEY" dani@$HOST 'sudo -n /usr/local/sbin/hq-snapshot' \
  | restic backup --stdin --stdin-filename pi-estado.tar --tag pi
restic forget --tag pi --keep-daily 7 --keep-weekly 4 --keep-monthly 6 --prune -q
restic check --read-data-subset=1/5 -q
( mkdir -p "$ESPEJO"
  restic -r "$ESPEJO" --password-file "$PASS" cat config >/dev/null 2>&1 || restic -r "$ESPEJO" --password-file "$PASS" init -q
  restic -r "$ESPEJO" --password-file "$PASS" copy --from-repo "$REPO" --from-password-file "$PASS" -q && echo "ESPEJADA-EN-ICLOUD" ) || echo "AVISO: no se pudo espejar a iCloud (la copia local esta bien)"
echo "COPIA-OK $(date +%F\ %H:%M)"
