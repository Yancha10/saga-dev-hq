#!/bin/bash
# Jarvis · servicios de casa en la Pi: Pi-hole, nodo de salida de Tailscale, vigía de red y webs,
# test de velocidad diario y lector de noticias (FreshRSS).
# Uso en la Pi (con vigia.py en la misma carpeta):  sudo bash instalar-casa.sh
# Se puede repetir sin miedo: lo que ya está instalado se salta.
set -u
[ "$(id -u)" = 0 ] || { echo "ejecútalo con sudo"; exit 1; }
AQUI="$(cd "$(dirname "$0")" && pwd)"
OK=(); MAL=()
paso() { echo; echo "=== $*"; }
bien() { OK+=("$1"); echo "OK: $1"; }
mal()  { MAL+=("$1"); echo "FALLO: $1"; }

IFACE=$(ip route get 1.1.1.1 | awk '{for(i=1;i<=NF;i++) if($i=="dev") print $(i+1)}')
LANIP=$(ip route get 1.1.1.1 | awk '{for(i=1;i<=NF;i++) if($i=="src") print $(i+1)}')
TSDNS=$(tailscale status --json 2>/dev/null | jq -r '.Self.DNSName' | sed 's/\.$//')
echo "Interfaz: $IFACE  IP de casa: $LANIP  Tailscale: $TSDNS"

paso "Paquetes"
DEBIAN_FRONTEND=noninteractive apt-get update -qq && \
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq speedtest-cli bind9-dnsutils jq git curl \
  apache2 libapache2-mod-php php-curl php-xml php-mbstring php-sqlite3 php-intl php-zip php-gmp >/dev/null \
  && bien "paquetes" || mal "paquetes"

limites() {  # unidad memoria cpu
  mkdir -p "/etc/systemd/system/$1.service.d"
  printf '[Service]\nMemoryMax=%s\nCPUQuota=%s\n' "$2" "$3" > "/etc/systemd/system/$1.service.d/limites.conf"
}

# ---------------------------------------------------------------- Pi-hole
paso "Pi-hole (bloqueo de anuncios para toda la casa)"
if command -v pihole >/dev/null; then
  bien "Pi-hole ya estaba instalado"
else
  install -d -m 755 /etc/pihole
  cat > /etc/pihole/pihole.toml <<EOF
[dns]
  upstreams = ["1.1.1.1", "9.9.9.9"]
  interface = "$IFACE"
  listeningMode = "ALL"
[webserver]
  port = "8081o,[::]:8081o"
EOF
  echo "https://raw.githubusercontent.com/StevenBlack/hosts/master/hosts" > /etc/pihole/adlists.list
  for i in 1 2 3 4 5; do getent hosts raw.githubusercontent.com >/dev/null && break; sleep 3; done
  getent hosts raw.githubusercontent.com >/dev/null || { echo "DNS de la Pi:"; cat /etc/resolv.conf; dig +short raw.githubusercontent.com @1.1.1.1; }
  if curl -fsSL --retry 3 --retry-delay 3 https://install.pi-hole.net -o /tmp/pihole-install.sh && \
     PIHOLE_SKIP_OS_CHECK=true bash /tmp/pihole-install.sh --unattended; then
    pihole -g >/dev/null 2>&1
    bien "Pi-hole instalado"
  else
    mal "Pi-hole (mira el texto de arriba)"
  fi
fi
limites pihole-FTL 384M 50%
if [ "$(dig +short @127.0.0.1 doubleclick.net | head -1)" = "0.0.0.0" ]; then bien "Pi-hole bloquea (doubleclick.net → 0.0.0.0)"; else mal "Pi-hole no bloquea todavía"; fi

# ---------------------------------------------------------------- nodo de salida
paso "Nodo de salida de Tailscale (navegar como desde casa cuando estés fuera)"
printf 'net.ipv4.ip_forward = 1\nnet.ipv6.conf.all.forwarding = 1\n' > /etc/sysctl.d/99-tailscale.conf
sysctl -q -p /etc/sysctl.d/99-tailscale.conf
if tailscale set --advertise-exit-node; then bien "nodo de salida anunciado (falta aprobarlo en la consola)"; else mal "nodo de salida"; fi

# ---------------------------------------------------------------- avisos desde la Pi
paso "Avisos al móvil desde la Pi"
NTFY=/srv/hq/etc/ntfy.json
if [ -f "$NTFY" ]; then
  bien "ntfy.json ya existía (tema: $(jq -r .topic "$NTFY"))"
else
  TK=$(ntfy token add --label pi-vigia dani 2>&1 | grep -o 'tk_[A-Za-z0-9]*' | head -1)
  if [ -n "$TK" ]; then
    (umask 077; printf '{"url": "http://127.0.0.1:2586", "topic": "jarvis-casa", "token": "%s"}\n' "$TK" > "$NTFY")
    chown root:hq-infra "$NTFY"; chmod 640 "$NTFY"
    unset TK
    bien "ntfy.json creado (tema jarvis-casa; suscríbete en la app ntfy)"
  else
    mal "no pude crear el token de ntfy (¿existe el usuario dani en ntfy?)"
  fi
fi

# ---------------------------------------------------------------- vigía
paso "Vigía de red y webs (cada 5 min) y velocidad (cada día)"
install -m 644 "$AQUI/vigia.py" /srv/hq/app/pi/vigia.py
install -d -o hq-infra -g hq-infra -m 750 /srv/hq/state
[ -f /srv/hq/etc/vigia.toml ] || printf '[[site]]\nurl = "https://danioterophoto.com"\n' > /srv/hq/etc/vigia.toml
chmod 644 /srv/hq/etc/vigia.toml /srv/hq/app/pi/vigia.py
for modo in vigia velocidad; do
  if [ $modo = vigia ]; then ARG=""; DESC="vigía de red y webs"; else ARG=" --velocidad"; DESC="test de velocidad"; fi
  cat > /etc/systemd/system/jarvis-$modo.service <<EOF
[Unit]
Description=Jarvis · $DESC
After=network-online.target

[Service]
Type=oneshot
User=hq-infra
WorkingDirectory=/srv/hq/app
ExecStart=/usr/bin/python3 -m pi.vigia$ARG
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/srv/hq/state
PrivateTmp=true
TimeoutStartSec=300
EOF
done
cat > /etc/systemd/system/jarvis-vigia.timer <<'EOF'
[Unit]
Description=Jarvis · vigía cada 5 minutos

[Timer]
OnBootSec=2min
OnUnitActiveSec=5min

[Install]
WantedBy=timers.target
EOF
cat > /etc/systemd/system/jarvis-velocidad.timer <<'EOF'
[Unit]
Description=Jarvis · test de velocidad diario

[Timer]
OnCalendar=*-*-* 05:10
Persistent=true
RandomizedDelaySec=15m

[Install]
WantedBy=timers.target
EOF
limites jarvis-vigia 128M 30%
limites jarvis-velocidad 256M 60%
systemctl daemon-reload
systemctl enable --now jarvis-vigia.timer jarvis-velocidad.timer >/dev/null 2>&1
if systemctl start jarvis-vigia.service; then bien "vigía funcionando"; else mal "vigía"; journalctl -u jarvis-vigia -n 12 --no-pager -o cat; fi

# ---------------------------------------------------------------- FreshRSS
paso "Lector de noticias (FreshRSS)"
echo "Listen 127.0.0.1:8082" > /etc/apache2/ports.conf
cat > /etc/apache2/sites-available/freshrss.conf <<'EOF'
<VirtualHost 127.0.0.1:8082>
  DocumentRoot /srv/freshrss/p
  <Directory /srv/freshrss/p>
    AllowOverride AuthConfig FileInfo Indexes Limit
    Require all granted
  </Directory>
</VirtualHost>
EOF
a2dissite -q 000-default >/dev/null 2>&1; a2ensite -q freshrss >/dev/null; a2enmod -q headers expires rewrite >/dev/null
if [ ! -d /srv/freshrss ]; then
  TAG=$(curl -fsS https://api.github.com/repos/FreshRSS/FreshRSS/releases/latest | jq -r .tag_name)
  git clone -q --depth 1 -b "$TAG" https://github.com/FreshRSS/FreshRSS.git /srv/freshrss
fi
if [ -d /srv/freshrss ]; then
  (cd /srv/freshrss && ./cli/access-permissions.sh >/dev/null 2>&1)
  if [ ! -f /srv/freshrss/data/applied_migrations.txt ]; then
    sudo -u www-data php /srv/freshrss/cli/do-install.php --default-user dani --auth-type none \
      --environment production --base-url "https://$TSDNS:8444" --language es --title Jarvis \
      --db-type sqlite --disable-update >/dev/null && \
    sudo -u www-data php /srv/freshrss/cli/create-user.php --user dani --language es >/dev/null
  fi
  cat > /etc/systemd/system/freshrss-actualizar.service <<'EOF'
[Unit]
Description=FreshRSS · actualizar fuentes

[Service]
Type=oneshot
User=www-data
ExecStart=/usr/bin/php /srv/freshrss/app/actualize_script.php
EOF
  cat > /etc/systemd/system/freshrss-actualizar.timer <<'EOF'
[Unit]
Description=FreshRSS · actualizar cada 30 min

[Timer]
OnBootSec=5min
OnUnitActiveSec=30min

[Install]
WantedBy=timers.target
EOF
  limites apache2 256M 40%
  limites freshrss-actualizar 256M 40%
  systemctl daemon-reload
  systemctl enable --now freshrss-actualizar.timer >/dev/null 2>&1
  systemctl restart apache2
  tailscale serve --bg --https=8444 http://127.0.0.1:8082 >/dev/null 2>&1
  if curl -fsS -o /dev/null http://127.0.0.1:8082/i/; then bien "FreshRSS en https://$TSDNS:8444"; else mal "FreshRSS no responde"; fi
else
  mal "no pude descargar FreshRSS"
fi

# ---------------------------------------------------------------- panel de Pi-hole por HTTPS
tailscale serve --bg --https=8445 http://127.0.0.1:8081 >/dev/null 2>&1
systemctl daemon-reload; systemctl try-restart pihole-FTL

paso "Resumen"
echo "--- servicios:"
for u in pihole-FTL apache2 jarvis-queue ntfy; do echo "$u: $(systemctl is-active $u)"; done
for t in jarvis-vigia jarvis-velocidad freshrss-actualizar; do echo "$t.timer: $(systemctl is-active $t.timer)"; done
echo "--- memoria libre: $(free -m | awk '/Mem/ {print $7}') MB"
echo "--- bien: ${#OK[@]}  fallos: ${#MAL[@]}"
for m in "${MAL[@]}"; do echo "  FALLO: $m"; done
echo
echo "Panel de Pi-hole:  https://$TSDNS:8445/admin   (pon contraseña: sudo pihole setpassword)"
echo "Noticias:          https://$TSDNS:8444"
echo "IP de la Pi en casa: $LANIP  (ponla como DNS en el router)"
echo FIN-CASA
