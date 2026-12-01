#!/bin/bash
# Jarvis · límites de recursos de la Pi (sin SSD): ningún servicio puede comerse la memoria ni la CPU.
# Uso en la Pi:  sudo bash instalar-en-pi.sh      (deshacer: sudo bash instalar-en-pi.sh --quitar)
set -e
[ "$(id -u)" = 0 ] || { echo "ejecútalo con sudo"; exit 1; }
UNITS="jarvis-queue jarvis-audit ntfy"
for u in $UNITS; do
  d=/etc/systemd/system/$u.service.d
  if [ "$1" = "--quitar" ]; then rm -f "$d/limites.conf"; rmdir "$d" 2>/dev/null || true; continue; fi
  case $u in
    ntfy) MEM=256M; CPU=50%; TASKS=128 ;;
    jarvis-queue) MEM=256M; CPU=50%; TASKS=64 ;;
    jarvis-audit) MEM=256M; CPU=40%; TASKS=64 ;;
  esac
  mkdir -p "$d"
  printf '[Service]\nMemoryMax=%s\nCPUQuota=%s\nTasksMax=%s\n' "$MEM" "$CPU" "$TASKS" > "$d/limites.conf"
done
systemctl daemon-reload
for u in jarvis-queue ntfy; do systemctl try-restart $u.service; done
echo "--- límites activos:"
for u in $UNITS; do echo "$u: $(systemctl show $u.service -p MemoryMax -p CPUQuotaPerSecUSec -p TasksMax --value | tr '\n' ' ')"; done
echo "--- servicios:"; systemctl is-active jarvis-queue ntfy
curl -fsS http://127.0.0.1:8740/health && echo
echo FIN-LIMITES
