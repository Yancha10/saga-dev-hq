#!/bin/bash
# Jarvis · instala el menú de la Pi (usuario dani, sin sudo). Al entrar por SSH abre tmux con el menú.
set -e
AQUI="$(cd "$(dirname "$0")" && pwd)"
install -m 755 "$AQUI/jarvis-menu" "$HOME/.local/bin/jarvis-menu"
B="$HOME/.bashrc"
grep -q "alias j=" "$B" || echo "alias j='jarvis-menu'" >> "$B"
if ! grep -q "JARVIS_NOMENU" "$B"; then cat >> "$B" <<'RC'
# Jarvis: al entrar por SSH de forma interactiva, sesión tmux "jarvis" con el menú (JARVIS_NOMENU=1 lo evita)
if [ -n "$SSH_CONNECTION" ] && [ -z "$TMUX" ] && [ -z "$JARVIS_NOMENU" ] && [[ $- == *i* ]] && command -v tmux >/dev/null; then
  exec tmux new -A -s jarvis "$HOME/.local/bin/jarvis-menu"
fi
RC
fi
grep -q "bind j" "$HOME/.tmux.conf" 2>/dev/null || echo "bind j new-window -n menu $HOME/.local/bin/jarvis-menu" >> "$HOME/.tmux.conf"
tmux source-file "$HOME/.tmux.conf" 2>/dev/null || true
echo "FIN-MENU"
