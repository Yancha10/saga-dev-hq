#!/bin/bash
# Se ejecuta en la Pi con sudo. Instala hq-snapshot y deja que dani lo lance sin contraseña (solo ese).
set -euo pipefail
install -o root -g root -m 755 /tmp/hq-snapshot /usr/local/sbin/hq-snapshot
echo 'dani ALL=(root) NOPASSWD: /usr/local/sbin/hq-snapshot' > /etc/sudoers.d/hq-snapshot
chmod 440 /etc/sudoers.d/hq-snapshot
visudo -cf /etc/sudoers.d/hq-snapshot
/usr/local/sbin/hq-snapshot | tar -tf - | head -20
echo INSTALADO-OK
