#!/bin/bash
# Jarvis · la Pi trabaja sola cuando el Mac está apagado:
#   - lanzador `jarvis` (usa el repo ~/proyectos/saga-dev-hq), identidad de git y mapa de proyectos
#   - token propio de la Pi en la cola (solo puede leer pedidos) y avisos ntfy para Jarvis de la Pi
#   - timer de usuario jarvis-cola: cada 5 min, si el Mac no está en Tailscale, lee la cuota y atiende pedidos
#   - aprobaciones desde el iPhone: la llave de Termius de la Pi también acepta «aprobar»/«rechazar»
# Uso en la Pi:  sudo bash ~/proyectos/saga-dev-hq/pi/agentes/instalar-jarvis.sh      Se puede repetir.
# Nunca imprime tokens. Sin API de pago: Codex y Claude van con tus suscripciones.
set -u
[ "$(id -u)" = 0 ] || { echo "ejecútalo con sudo"; exit 1; }
U=dani; H=/home/$U; UID_D=$(id -u $U)
REPO=$H/proyectos/saga-dev-hq; HQ=$H/.saga-hq; AQUI=$(cd "$(dirname "$0")" && pwd)
OK=(); MAL=()
bien() { OK+=("$1"); echo "OK: $1"; }
mal()  { MAL+=("$1"); echo "FALLO: $1"; }
como() { sudo -u $U -H env XDG_RUNTIME_DIR=/run/user/$UID_D "$@"; }
[ -d "$REPO/hq" ] || { echo "falta $REPO (clona saga-dev-hq en ~/proyectos)"; exit 1; }
como mkdir -p $H/.local/bin $HQ && chmod 700 $HQ

echo "=== Lanzador jarvis"
como tee $H/.local/bin/jarvis >/dev/null <<'L'
#!/bin/bash
export PATH="$HOME/.local/bin:$PATH"
exec python3 -c "import sys; sys.path.insert(0, \"$HOME/proyectos/saga-dev-hq\"); from hq.cli import main; sys.exit(main())" "$@"
L
chmod 755 $H/.local/bin/jarvis
como $H/.local/bin/jarvis --help >/dev/null 2>&1 && bien "jarvis en ~/.local/bin" || mal "lanzador jarvis"

echo "=== Identidad de git"
if como git config --global user.name >/dev/null; then bien "git firma como $(como git config --global user.name)"
else mal "git sin nombre: git config --global user.name/user.email (los mismos que en el Mac)"; fi

echo "=== Proyectos (voz.json y pi.json)"
como python3 - "$H/proyectos" "$HQ" <<'P' && bien "proyectos de ~/proyectos registrados" || mal "voz.json / pi.json"
import json, os, re, subprocess, sys
from pathlib import Path
base, hq = Path(sys.argv[1]), Path(sys.argv[2])
repos, voz = {}, {}
for d in sorted(base.iterdir()):
    if not (d / ".git").exists():
        continue
    url = subprocess.run(["git", "-C", str(d), "remote", "get-url", "origin"], capture_output=True, text=True).stdout
    m = re.search(r"github\.com[:/]([^/]+/[^/\s]+?)(\.git)?$", url.strip())
    if m:
        repos[m.group(1)] = str(d)
    voz[d.name] = str(d)
vp = hq / "voz.json"
old = json.loads(vp.read_text()) if vp.exists() else {}
for k, v in voz.items():
    old.setdefault("proyectos", {}).setdefault(k.lower(), v)
vp.write_text(json.dumps(old, indent=2, ensure_ascii=False) + "\n")
pp = hq / "pi.json"
conf = json.loads(pp.read_text()) if pp.exists() else {}
conf["url"] = "http://127.0.0.1:8740"
conf["device"] = "pi"
conf.setdefault("repos", {}).update(repos)
pp.write_text(json.dumps(conf, indent=2, ensure_ascii=False) + "\n")
P

echo "=== Token de la Pi en la cola (solo pedidos)"
TOK=$HQ/pi-token-pi
[ -s "$TOK" ] || (umask 077; como bash -c "umask 077; python3 -c 'import secrets; print(secrets.token_urlsafe(32))' > $TOK")
SHA=$(tr -d '\n' < "$TOK" | sha256sum | cut -d' ' -f1)
TJ=/srv/hq/etc/tokens.json
python3 - "$TJ" "$SHA" <<'P' && bien "token «pi» autorizado solo para leer pedidos" || mal "tokens.json"
import json, sys
p, sha = sys.argv[1], sys.argv[2]
d = json.load(open(p))
d = {k: v for k, v in d.items() if v.get("device") != "pi" or k == sha}
d[sha] = {"device": "pi", "can": ["pedidos"]}
json.dump(d, open(p, "w"), indent=2)
P
systemctl restart jarvis-queue && sleep 2
CODE=$(curl -s -o /dev/null -w '%{http_code}' -X POST -H "Authorization: Bearer $(cat $TOK)" \
  -H 'Content-Type: application/json' -d '{"limit":0}' http://127.0.0.1:8740/pedidos)
[ "$CODE" = 200 ] && bien "la cola acepta a la Pi" || mal "la cola responde $CODE al token de la Pi"

echo "=== Avisos ntfy para Jarvis de la Pi"
NJ=$HQ/notify.json; MACNJ_TOPIC=${TOPIC:-}
if [ -s "$NJ" ]; then bien "notify.json ya existía"
elif [ -z "$MACNJ_TOPIC" ]; then mal "falta TOPIC=<tema de avisos del Mac> para crear notify.json"
else
  TK=$(ntfy token add --label pi-jarvis $U 2>&1 | grep -o 'tk_[A-Za-z0-9]*' | head -1)
  if [ -n "$TK" ]; then
    ( umask 077; printf '{"url": "http://127.0.0.1:2586", "topic": "%s", "token": "%s"}\n' "$MACNJ_TOPIC" "$TK" > $NJ )
    chown $U:$U $NJ; unset TK
    bien "notify.json creado (mismo tema que el Mac)"
    como python3 -c "import sys; sys.path.insert(0, '$REPO'); from pathlib import Path; from hq import notify; \
sys.exit(0 if notify.send(Path('$HQ'), 'Jarvis de la Pi', 'Ya puedo avisarte yo también cuando el Mac esté apagado.') else 1)" \
      && bien "aviso de prueba enviado al iPhone" || mal "ntfy no acepta el aviso (¿permiso del tema?)"
  else mal "no he podido crear el token de ntfy"; fi
fi

echo "=== Aprobaciones desde el iPhone"
install -o $U -g $U -m 755 "$AQUI/../termius-iphone.sh" $H/.local/bin/termius-iphone.sh
bien "Termius → Pi acepta «aprobar», «rechazar» y «pendientes»"

echo "=== Timer jarvis-cola (atiende pedidos si el Mac está apagado)"
install -o $U -g $U -m 755 "$AQUI/jarvis-cola-pi" $H/.local/bin/jarvis-cola-pi
como mkdir -p $H/.config/systemd/user
install -o $U -g $U -m 644 "$AQUI/jarvis-cola.service" "$AQUI/jarvis-cola.timer" $H/.config/systemd/user/
loginctl enable-linger $U   # los timers de usuario siguen aunque no haya nadie conectado
sleep 1
como systemctl --user daemon-reload && como systemctl --user enable --now jarvis-cola.timer >/dev/null 2>&1 \
  && bien "jarvis-cola.timer activo (cada 5 min)" || mal "jarvis-cola.timer"

echo "--- bien: ${#OK[@]}  fallos: ${#MAL[@]}"
for m in "${MAL[@]}"; do echo "  FALLO: $m"; done
echo FIN-JARVIS
