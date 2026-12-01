#!/bin/bash
# Orden forzada de la llave de Termius (iPhone). Se instala en ~/.local/bin de la Pi, no necesita sudo.
# Sesión interactiva: se queda abierta para que puedas leer la respuesta y pedir otra cosa.
# Las órdenes automáticas de Termius (SSH_ORIGINAL_COMMAND) siguen yendo directas a pedir.py, que las ignora.
PEDIR=/srv/hq/app/pi/pedir.py
if [ -n "${SSH_ORIGINAL_COMMAND:-}" ] || [ ! -t 0 ]; then
  exec /usr/bin/python3 "$PEDIR" --via iphone
fi
/usr/bin/python3 "$PEDIR" --via iphone
while true; do
  echo
  read -r -p "¿Algo más? (Enter vacío para salir) " x || break
  x="${x#"${x%%[![:space:]]*}"}"
  [ -z "$x" ] && break
  case "$x" in salir|exit|adios|adiós) break ;; esac
  /usr/bin/python3 "$PEDIR" --via iphone -- "$x"
done
