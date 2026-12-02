# Jarvis · Raspberry Pi 5 (fase P0)

La Pi ejecuta y vigila; nunca piensa. No lleva CLIs de IA ni credenciales de IA. Desde el
2026-12-02 el Mac y la Pi se hablan en los dos sentidos (decisión de Dani). Todo lo que hay aquí sale de la spec (`docs/hq-spec.md`, sección Raspberry Pi 5).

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

## 4b. Pedir desde el iPhone con el Mac apagado

La Pi apunta pedidos de texto y el Mac los recoge cada 5 minutos (o al despertar) como si se los
hubieras dicho a Siri: elige proyecto, planifica y pide aprobación para lo delicado. La Pi no piensa
ni ejecuta nada.

| Paso | Dónde | Qué |
| --- | --- | --- |
| Token del iPhone | Pi | Token aleatorio en `~/.config/jarvis/pedidos-token` (600, usuario dani); su sha256 en `tokens.json` con `{"device": "iphone", "can": ["pedido"]}`. El del Mac añade `"pedidos"`. |
| Llaves | Pi, `~/.ssh/authorized_keys` | `restrict,pty,command="/home/dani/.local/bin/termius-iphone.sh" <llave de Termius>` y `restrict,command="/usr/bin/python3 /srv/hq/app/pi/pedir.py --via siri" <llave del atajo>` |
| Termius | iPhone | Host nuevo «Jarvis Pi»: IP de Tailscale de la Pi, usuario `dani`, la llave biométrica de siempre |
| Siri | iPhone | Atajo «Jarvis apunta»: Ejecutar script por SSH en la Pi con la llave del atajo; el script es el texto dictado |
| Recoger | Mac | `jarvis cola recoger` (ya lo hace el servicio cada 5 min) atiende primero los pedidos y avisa por ntfy |

## 4e. Servicios de casa

`sudo bash pi/casa/instalar-casa.sh` (con `pi/vigia.py` al lado). Se puede repetir.

| Servicio | Qué hace | Dónde |
| --- | --- | --- |
| Pi-hole | Bloquea anuncios y rastreo a toda la casa | Panel `https://<pi>:8445/admin`. Router: DNS = IP de la Pi en casa. Tailscale → DNS: nameserver = IP de Tailscale de la Pi |
| Nodo de salida | Navegar como desde Oslo estando fuera | Aprobar en Tailscale → Machines → jarvis-pi → Edit route settings. En el iPhone: Tailscale → Exit node → jarvis-pi |
| Vigía | Internet caído/vuelto, webs caídas/vueltas, certificado < 14 días (cada 5 min) | `jarvis-vigia.timer`, webs en `/srv/hq/etc/vigia.toml` |
| Velocidad | Test diario a las 05:10; aviso si baja de la mitad de lo normal | `jarvis-velocidad.timer` |
| FreshRSS | Lector de noticias, actualiza cada 30 min | `https://<pi>:8444` |

Los avisos salen por ntfy con el tema de `/srv/hq/etc/ntfy.json` (si no existía, `jarvis-casa`).

## 5. Comprobar (criterios de P0)

```bash
cd /srv/hq/app && sudo python3 -m pi.doctor
```

- Ninguna CLI de IA ni credencial encontrada.
- Reloj sincronizado; `jarvis-queue`, `ntfy` y `tailscaled` activos.
- Desde la Pi, `nc -z <ip-tailscale-del-mac> 22` **falla** (la Pi no puede entrar al Mac).
- Un aviso de prueba llega al iPhone en menos de 30 s.
- Corte simulado: desenchufa con una tarea en cola; al volver, `GET /q/health` muestra lo mismo, sin duplicados.

## 4d. Límites de recursos de la Pi

La Pi sigue en la tarjeta SD (hay espacio de sobra). `pi/limites/instalar-en-pi.sh` (con `sudo`, en la Pi) pone techo de memoria, CPU y procesos a la cola, la auditoría y ntfy mediante drop-ins de systemd; `--quitar` los deshace.

## Desinstalar (cada pieza)

- Cola: `sudo systemctl disable --now jarvis-queue jarvis-audit.timer && sudo rm /etc/systemd/system/jarvis-*`
- ntfy: `sudo apt purge ntfy && sudo rm -r /etc/ntfy /var/cache/ntfy`
- Tailscale: `sudo tailscale logout && sudo apt purge tailscale`, y borrar el nodo en la consola.
- Datos: `sudo rm -r /srv/hq` (exporta antes la cola con `sqlite3 /srv/hq/queue.db .dump`).

**Termius**: `pi/termius-iphone.sh` (copiado a `~/.local/bin/` de la Pi, sin sudo) mantiene la sesión abierta tras cada respuesta para poder leerla; Enter vacío o «salir» la cierra.

## 4c. Copias de seguridad de la Pi (restic, las lanza el Mac)

La Pi no abre conexión al Mac: es el Mac quien pide una foto del estado y la guarda cifrada.

1. Una vez, en la Pi: copiar `pi/copias/hq-snapshot` e `instalar-en-pi.sh` a `/tmp` y ejecutar `sudo bash /tmp/instalar-en-pi.sh`.
   Deja `/usr/local/sbin/hq-snapshot` (root, solo lee) y una regla sudo que permite a `dani` ejecutar solo ese script.
   Se niega a copiar si encuentra credenciales de IA en `/srv/hq`.
2. En el Mac: `brew install restic` y `pi/copias/copia-pi.sh` (copiado a `~/.saga-hq/bin/`).
   Repo restic local en `~/.saga-hq/copias-pi` y espejo (`restic copy`) en iCloud Drive `Jarvis-copias-pi-v2`.
   Contraseña del repo en `~/.saga-hq/restic-pass` (se genera sola, no se imprime).
3. La misma copia guarda también la configuración del Mac (`~/.saga-hq`, sin la contraseña, los logs ni las copias) con la etiqueta `mac`.
   Programada a diario con launchd (`com.saga.jarvis-copia-pi`). Conserva 7 diarias, 4 semanales y 6 mensuales.
4. Restaurar: `restic dump latest pi-estado.tar | tar -xf - -C carpeta/`. La `queue.db` restaurada pasa `pragma integrity_check`.

## Pedidos desde el dot de ChatGPT (issues de GitHub)

El dot no llega a la cola de la Pi (está cerrada dentro de Tailscale), pero sí puede crear issues con la app de GitHub de ChatGPT.
- Pídeselo al dot: «crea una issue en Yancha10/KOVA con la etiqueta jarvis: que el historial se filtre por ejercicio».
- Cada 5 minutos, `jarvis-cola-pi` ejecuta `jarvis issues`, que convierte las issues abiertas con `jarvis` en pedidos de la cola y les añade un comentario y la etiqueta `jarvis-recogido`.
- Solo valen las issues creadas por tu cuenta, cada una se apunta una sola vez y lo que parece una orden de terminal se ignora.
- Repos: los de `~/.saga-hq/pi.json`. Para crear las etiquetas en todos ellos: `jarvis issues --etiquetas`.
- Ojo: en un repo público, cualquiera puede leer las issues. Para algo privado, usa un repo privado.
