#!/bin/bash
# Jarvis · la Pi usa su propio Pi-hole como DNS (el DNS de Tailscale/router se colgaba a ratos).
set -e
[ "$(id -u)" = 0 ] || { echo "ejecútalo con sudo"; exit 1; }
CON=$(nmcli -g GENERAL.CONNECTION device show wlan0)
echo "Conexión: $CON"
pihole-FTL --config misc.dnsmasq_lines '["server=/ts.net/100.100.100.100"]' >/dev/null
tailscale set --accept-dns=false
nmcli con mod "$CON" ipv4.dns 127.0.0.1 ipv4.ignore-auto-dns yes ipv6.ignore-auto-dns yes
nmcli con up "$CON" >/dev/null 2>&1 || true
sleep 4
echo "--- resolv.conf:"; grep -v '^#' /etc/resolv.conf
f=0; for _ in $(seq 1 15); do timeout 5 getent ahosts auth.openai.com >/dev/null || f=$((f+1)); done
echo "--- fallos de DNS en 15 pruebas: $f"
echo "--- nombres de Tailscale:"; getent hosts daniels-macbook-pro.tail4380e5.ts.net || echo "no resuelve el Mac por nombre"
curl -sS -m 10 -o /dev/null -w "--- openai: %{http_code}\n" https://auth.openai.com/
echo FIN-DNS
