# Jarvis · Raspberry Pi 5 (fase P0)

La Pi ejecuta y vigila; nunca piensa. No lleva CLIs de IA ni credenciales de IA, y no puede abrir
conexiones al Mac. Todo lo que hay aquí sale de la spec (`docs/hq-spec.md`, sección Raspberry Pi 5).

## Lo que necesitas

- Raspberry Pi 5 con su fuente oficial.
- microSD de 32 GB o más. Para P0 basta. Para P1 (sandbox y laboratorio visual) hacen falta un SSD y el Active Cooler.
- Cable de red, o la wifi de casa.

## 1. Preparar la tarjeta (desde el Mac, 10 min)

1. Instala **Raspberry Pi Imager** (`brew install --cask raspberry-pi-imager`).
2. Elige **Raspberry Pi 5** → **Raspberry Pi OS Lite (64-bit)** → tu tarjeta.
3. En «Editar ajustes»:
   - Nombre del equipo: `jarvis-pi`
   - Usuario: `dani` (con una contraseña larga; la usarás para `sudo`)
   - Wifi: la de casa, país NO
   - Servicios → **SSH con clave pública**: pega la clave pública que te dé `jarvis pi ssh-key` en el Mac
4. Graba, mete la tarjeta en la Pi y enciéndela.

## 2. Arranque (desde el Mac, 5 min)

```bash
ssh jarvis-pi.local   # usa la llave de `jarvis pi ssh-key`
curl -fsSL https://raw.githubusercontent.com/Yancha10/saga-dev-hq/main/pi/bootstrap-p0.sh -o bootstrap-p0.sh
less bootstrap-p0.sh   # léelo antes de ejecutarlo
bash bootstrap-p0.sh
sudo tailscale up --hostname=jarvis-pi
```

## 3. Unir las piezas

| Paso | Dónde | Qué |
| --- | --- | --- |
| Reglas de Tailscale | Consola de Tailscale → Access controls | Etiqueta el Mac `tag:mac` y la Pi `tag:pi` y, **en el mismo momento**, pega `pi/tailscale-acl.hujson` (si pegas las reglas sin etiquetar el Mac, el iPhone deja de poder aprobar) |
| Publicar la cola | Pi | `sudo tailscale serve --bg --https=443 --set-path=/q http://127.0.0.1:8740` |
| Publicar ntfy | Pi | `sudo tailscale serve --bg --https=8443 http://127.0.0.1:2586` (ntfy no admite subruta; va en su propio puerto) |
| Usuario de avisos | Pi | `sudo ntfy user add dani`, `sudo ntfy access dani 'jarvis*' rw` y `sudo ntfy token add --label mac dani` (el token va a `~/.saga-hq/notify.json` del Mac) |
| Firma del Mac | Mac → Pi | Copiar `~/.saga-hq/allowed_signers` del Mac a `/srv/hq/etc/allowed_signers` (solo clave pública) |
| Token del Mac | Pi | `jarvis pi token mac` genera el token; en la Pi solo se guarda su sha256 en `/srv/hq/etc/tokens.json` |
| Avisos | iPhone | App ntfy → Settings → Users: servidor `https://jarvis-pi.<tailnet>.ts.net:8443`, usuario `dani`; luego + → tema de `notify.json` con ese servidor |
| Webs a vigilar | Pi | `/srv/hq/etc/audit.toml` (ver ejemplo abajo) |

```toml
# /srv/hq/etc/audit.toml
[[site]]
url = "https://danioterophoto.com"
links = true
```

## 4. El Mac recoge trabajo

- `~/.saga-hq/pi.json` en el Mac: `{"url": "https://jarvis-pi.<tailnet>.ts.net/q", "repos": {"Yancha10/saga-dev-hq": "/Users/…/saga-dev-hq"}}`
- Encolar (firma con Touch ID): `jarvis cola encolar .hq/plans/<plan>.md --profile eco`
- Recoger a mano: `jarvis cola recoger`. O automático cada 5 min con `pi/launchd/com.saga.jarvis-agentd.plist`.
- La clave pública de firma de la cola es la misma llave Touch ID: copia `~/.saga-hq/allowed_signers` a la Pi.

## 5. Comprobar (criterios de P0)

```bash
cd /srv/hq/app && sudo python3 -m pi.doctor
```

- Ninguna CLI de IA ni credencial encontrada.
- Reloj sincronizado; `jarvis-queue`, `ntfy` y `tailscaled` activos.
- Desde la Pi, `nc -z <ip-tailscale-del-mac> 22` **falla** (la Pi no puede entrar al Mac).
- Un aviso de prueba llega al iPhone en menos de 30 s.
- Corte simulado: desenchufa con una tarea en cola; al volver, `GET /q/health` muestra lo mismo, sin duplicados.

## Desinstalar (cada pieza)

- Cola: `sudo systemctl disable --now jarvis-queue jarvis-audit.timer && sudo rm /etc/systemd/system/jarvis-*`
- ntfy: `sudo apt purge ntfy && sudo rm -r /etc/ntfy /var/cache/ntfy`
- Tailscale: `sudo tailscale logout && sudo apt purge tailscale`, y borrar el nodo en la consola.
- Datos: `sudo rm -r /srv/hq` (exporta antes la cola con `sqlite3 /srv/hq/queue.db .dump`).
