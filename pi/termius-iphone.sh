#!/bin/bash
# Orden forzada de la llave de Termius (iPhone). Se instala en ~/.local/bin de la Pi, no necesita sudo.
# Sesión interactiva: se queda abierta para que puedas leer la respuesta y pedir otra cosa.
# Las órdenes automáticas de Termius (SSH_ORIGINAL_COMMAND) siguen yendo directas a pedir.py, que las ignora.
PEDIR=/srv/hq/app/pi/pedir.py
HQ_REPO="$HOME/proyectos/saga-dev-hq"   # Jarvis de la Pi: aquí se aprueban las tareas que corren en la Pi
aprobar() {  # aprobar | rechazar | pendientes | sí | no  →  registro de aprobaciones de la Pi
  [ -d "$HQ_REPO/hq" ] || { echo "En esta Pi no hay Jarvis instalado para aprobar."; return; }
  SSH_ORIGINAL_COMMAND="$1" PYTHONPATH="$HQ_REPO" /usr/bin/python3 -m hq ssh-approve --key iphone
}
if [ -n "${SSH_ORIGINAL_COMMAND:-}" ] || [ ! -t 0 ]; then
  exec /usr/bin/python3 "$PEDIR" --via iphone
fi
# Si hay algo esperando tu aprobación, primero eso; si no, lo de siempre: ¿qué quieres que haga?
p=""; [ -d "$HQ_REPO/hq" ] && p=$(aprobar pendientes 2>/dev/null)
case "$p" in
  *"pendiente de tu aprobación"*) echo "$p" ;;
  *) /usr/bin/python3 "$PEDIR" --via iphone ;;
esac
while true; do
  echo
  read -r -p "¿Algo más? (aprobar · rechazar · un pedido · Enter para salir) " x || break
  x="${x#"${x%%[![:space:]]*}"}"
  [ -z "$x" ] && break
  case "$x" in salir|exit|adios|adiós) break ;; esac
  case "${x,,}" in
    aprobar|aprobar\ *|rechazar|rechazar\ *|pendientes|si|sí|no|ok) aprobar "$x"; continue ;;
  esac
  /usr/bin/python3 "$PEDIR" --via iphone -- "$x"
done
