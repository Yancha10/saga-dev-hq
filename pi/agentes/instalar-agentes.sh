#!/bin/bash
# Jarvis · la Pi como puesto de trabajo con el Mac apagado: Claude Code, Codex y Gemini CLI
# (con tus suscripciones, sin API), Node 22, gh, tmux y la carpeta ~/proyectos.
# Uso en la Pi:  sudo bash instalar-agentes.sh      Se puede repetir.
set -u
[ "$(id -u)" = 0 ] || { echo "ejecútalo con sudo"; exit 1; }
U=dani; H=/home/$U; UID_D=$(id -u $U)
OK=(); MAL=()
bien() { OK+=("$1"); echo "OK: $1"; }
mal()  { MAL+=("$1"); echo "FALLO: $1"; }
export DEBIAN_FRONTEND=noninteractive

echo "=== Paquetes base"
apt-get update -qq && apt-get install -y -qq tmux gh git curl ca-certificates ffmpeg build-essential >/dev/null \
  && bien "tmux, gh, git, ffmpeg" || mal "paquetes base"

echo "=== Node 22"
if ! node -v 2>/dev/null | grep -q '^v2[2-9]'; then
  curl -fsSL https://deb.nodesource.com/setup_22.x -o /tmp/nodesource.sh && bash /tmp/nodesource.sh >/dev/null \
    && apt-get install -y -qq nodejs >/dev/null
fi
node -v 2>/dev/null | grep -q '^v2[2-9]' && bien "Node $(node -v)" || mal "Node 22"

echo "=== Codex y Gemini CLI"
npm install -g --silent @openai/codex @google/gemini-cli >/dev/null 2>&1
command -v codex >/dev/null && bien "codex $(codex --version 2>/dev/null | head -1)" || mal "codex"
command -v gemini >/dev/null && bien "gemini $(gemini --version 2>/dev/null | head -1)" || mal "gemini"

echo "=== Claude Code"
if [ ! -x $H/.local/bin/claude ]; then
  sudo -u $U -H bash -c 'curl -fsSL https://claude.ai/install.sh | bash' >/dev/null 2>&1
fi
[ -x $H/.local/bin/claude ] && bien "claude $(sudo -u $U -H $H/.local/bin/claude --version 2>/dev/null | head -1)" || mal "claude"
grep -q '.local/bin' $H/.bashrc || echo 'export PATH="$HOME/.local/bin:$PATH"' >> $H/.bashrc
# Sin llavero en la Pi: Gemini guarda la sesión en archivo (si no, la pierde al reiniciarse)
grep -q GEMINI_FORCE_FILE_STORAGE $H/.bashrc || echo 'export GEMINI_FORCE_FILE_STORAGE=true' >> $H/.bashrc

echo "=== Carpeta de proyectos y tmux"
sudo -u $U mkdir -p $H/proyectos
[ -f $H/.tmux.conf ] || sudo -u $U tee $H/.tmux.conf >/dev/null <<'EOF'
set -g mouse on
set -g history-limit 50000
set -g status-style bg=colour22,fg=white
set -g status-left " Jarvis Pi "
EOF
bien "carpeta proyectos y tmux"

echo "=== Límites para el trabajo de los agentes (protegen Pi-hole, avisos y cola)"
mkdir -p /etc/systemd/system/user-$UID_D.slice.d
printf '[Slice]\nMemoryMax=5G\nCPUQuota=300%%\n' > /etc/systemd/system/user-$UID_D.slice.d/limites.conf
systemctl daemon-reload
bien "sesiones de $U: máximo 5 GB de RAM y 3 de 4 núcleos"

echo "=== Temperatura ahora: $(vcgencmd measure_temp 2>/dev/null | cut -d= -f2)"
echo "--- bien: ${#OK[@]}  fallos: ${#MAL[@]}"
for m in "${MAL[@]}"; do echo "  FALLO: $m"; done
echo FIN-AGENTES
