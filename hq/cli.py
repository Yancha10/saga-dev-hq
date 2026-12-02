"""Interfaz de línea de comandos de HQ (Fase 1)."""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from pathlib import Path

from . import __version__, billing, doctor, policy, quota
from .plan import PlanError, check_file
from .route import narrate, route
from .skills import build_index


def hq_home() -> Path:
    return Path(os.environ.get("HQ_HOME", "~/.saga-hq")).expanduser()


def _write(path: str | None, data: dict) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if path in (None, "-"):
        return
    Path(path).write_text(text, encoding="utf-8")


def cmd_doctor(a) -> int:
    checks = doctor.run()
    print(json.dumps(checks, ensure_ascii=False, indent=2) if a.json else doctor.render(checks))
    return 1 if any(c["state"] == "fail" for c in checks) else 0


def cmd_informe(a) -> int:
    from . import informe
    now = quota.parse_ts(a.now) if a.now is not None else None
    if a.now is not None and now is None:
        print("No se pudo generar el informe: --now debe ser una fecha ISO válida.", file=sys.stderr)
        return 2
    try:
        text = informe.generate(hq_home() / "metrics/runs.csv", now=now)
    except (OSError, ValueError, csv.Error) as e:
        print(f"No se pudo generar el informe: {e}", file=sys.stderr)
        return 2
    sys.stdout.write(text)
    return 0


def cmd_plan_check(a) -> int:
    pol = policy.load(a.policy_dir)
    try:
        plan = check_file(Path(a.plan), pol)
    except PlanError as e:
        print("PLAN inválido:", *(f"  - {x}" for x in e.errors), sep="\n", file=sys.stderr)
        return 2
    _write(a.output, plan)
    if a.output in (None, "-"):
        print(json.dumps(plan, ensure_ascii=False, indent=2))
    return 0


def cmd_route(a) -> int:
    if not a.dry_run:
        print("Para ejecutar de verdad usa `hq run PLAN.md`; `hq route` solo hace --dry-run.", file=sys.stderr)
        return 3
    pol = policy.load(a.policy_dir)
    try:
        plan = check_file(Path(a.plan), pol)
    except PlanError as e:
        print("PLAN inválido:", *(f"  - {x}" for x in e.errors), sep="\n", file=sys.stderr)
        return 2
    quotas = quota.load_dir(Path(a.quota_dir) if a.quota_dir else hq_home() / "state/quota")
    findings = billing.check(repo=Path(a.plan).resolve().parent, run_commands=False)
    idx = build_index()
    index = idx if idx["skills"] else None
    now = quota.parse_ts(a.now) if a.now else quota.now_utc()
    r = route(plan, pol, quotas, findings, index, now, profile=a.profile, dry_run=True)
    _write(a.output, r)
    print(json.dumps(r, ensure_ascii=False, indent=2) if a.json else narrate(r))
    return {"proceed": 0, "ask": 10, "abort": 11}[r["decision"]]


def cmd_vigilante(a) -> int:
    from . import vigilante
    for title in vigilante.run(hq_home()):
        print(f"aviso enviado: {title}")
    return 0


def cmd_resumen(a) -> int:
    from . import resumen
    print("\n".join(resumen.run(hq_home())))
    return 0


def cmd_quota(a) -> int:
    directory = Path(a.quota_dir) if a.quota_dir else hq_home() / "state/quota"
    if a.action == "refresh":
        from . import codex_quota
        from .claude_statusline import write_atomic
        try:
            snap = codex_quota.to_snapshot(codex_quota.read(), quota.now_utc())
        except codex_quota.CodexQuotaError as e:
            print(f"codex: no se pudo leer la cuota ({e})", file=sys.stderr)
            return 5
        write_atomic(directory / "codex.json", snap)
        print(f"codex: {len(snap['windows'])} ventanas guardadas en {directory / 'codex.json'}")
        if snap["paid_credits_present"]:
            print("  aviso: la cuenta tiene créditos de pago; HQ nunca los usará")
    snaps = quota.load_dir(directory)
    now = quota.now_utc()
    for p in quota.PROVIDERS:
        s = quota.status(snaps.get(p), now, 100.0)
        print(f"{p:7} {s['state']:8} {s['reason']}")
        for window in (snaps.get(p) or {}).get("windows") or []:
            scope = window.get("scope", "all")
            minutes = window.get("window_min")
            duration = f"{minutes} min" if minutes is not None else "duración desconocida"
            print(f"  {scope} / {duration}: {quota.reset_countdown(window.get('resets_at'), now)}")
    return 0


def cmd_statusline(a) -> int:
    from . import claude_statusline as cs
    home = Path.home()
    repo = Path(__file__).resolve().parent.parent
    if a.action == "run":
        sys.stdout.write(cs.run(sys.stdin.read(), hq_home() / "state/quota", hq_home() / "statusline-chain.json"))
        return 0
    if a.action == "install":
        print(cs.install(home, hq_home(), repo))
    elif a.action == "uninstall":
        print(cs.uninstall(home, hq_home()))
    else:
        print(cs.status(home, repo))
    return 0


def _approvals_store():
    from .approvals import Store
    return Store(hq_home() / "state/approvals")


def cmd_ssh_approve(a) -> int:
    from .approvals import interactive, ssh_command
    original = os.environ.get("SSH_ORIGINAL_COMMAND")
    if not original and sys.stdin.isatty():
        return interactive(_approvals_store(), a.key)
    code, text = ssh_command(_approvals_store(), a.key, original)
    print(text)
    return code


def cmd_approvals(a) -> int:
    from . import approvals as ap
    store = _approvals_store()
    try:
        if a.action == "verify":
            from . import signing
            entries = store.verify()
            signed = [e for e in entries if e.get("sig")]
            allowed = hq_home() / "allowed_signers"
            bad = 0
            if signed and allowed.exists():
                ident = allowed.read_text().split()[0]
                bad = sum(not signing.verify(ap.signed_text(e), e["sig"], allowed, ident) for e in signed)
            print(f"Registro correcto: {len(entries)} entradas, {len(signed)} firmadas con Touch ID"
                  + (f", {bad} FIRMAS INVÁLIDAS" if bad else ""))
            return 7 if bad else 0
        elif a.action in ("aprobar", "rechazar"):
            from . import signing
            if not a.id:
                print(f"Uso: jarvis approvals {a.action} <id>", file=sys.stderr)
                return 2
            key = signing.default_key(hq_home())
            if not key:
                print("No hay llave de Touch ID en ~/.saga-hq/keys", file=sys.stderr)
                return 6
            req = store.peek(a.id)
            print(f"{a.action.capitalize()} {req['id']}: {req['task']} — {req['summary']}\n"
                  "Pon el dedo en el sensor para firmar…")
            try:
                e = store.decide(a.id, a.action == "aprobar", "mac", "touchid",
                                 signer=lambda t: signing.sign(t, key))
            except signing.SignError as err:
                print(f"No firmado: {err}", file=sys.stderr)
                return 6
            print(f"{'Aprobada' if e['approved'] else 'Rechazada'} y firmada con Touch ID (registro #{e['seq']})")
        elif a.action == "request":
            if not (a.task and a.plan_hash):
                print("request necesita --task y --plan-hash", file=sys.stderr)
                return 2
            r = store.request(a.task, a.plan_hash, a.summary or a.task)
            print(f"Pendiente {r['id']}: {r['task']} (caduca {r['expires_at']})")
        elif a.action == "add-phone-key":
            pub = sys.stdin.read() if a.pubkey in (None, "-") else a.pubkey
            repo = Path(__file__).resolve().parent.parent
            line = ap.authorized_line(pub, a.label, sys.executable, repo, mode="voz" if a.voz else "approve")
            how = ap.install_key(Path.home() / ".ssh/authorized_keys", line)
            print(f"Llave '{a.label}' {how}; solo puede ejecutar " + ("hq voz" if a.voz else "hq ssh-approve"))
        else:
            _, text = ap.ssh_command(store, "local", "pendientes")
            print(text)
    except ap.ApprovalError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 6
    return 0


def cmd_run(a) -> int:
    from .run import Runner, RunError
    try:
        r = Runner(Path(a.plan), hq_home(), profile=a.profile, push=not a.no_push,
                   policy_dir=Path(a.policy_dir) if a.policy_dir else None, timeout=a.timeout,
                   wait_minutes=a.wait)
        return r.execute()
    except RunError as e:
        from . import notify
        notify.send(hq_home(), "Jarvis se ha parado", str(e)[:600], priority="high", tags=["warning"])
        print(f"Parado: {e}", file=sys.stderr)
        return e.code
    except PlanError as e:
        print("PLAN inválido:", *(f"  - {x}" for x in e.errors), sep="\n", file=sys.stderr)
        return 2


def cmd_pide(a) -> int:
    from . import planner
    from .run import Runner, RunError
    request = " ".join(a.peticion).strip()
    if a.nuevo:
        from . import nuevo
        try:
            repo = nuevo.create(a.nuevo, request or a.nuevo, hq_home(), Path.home() / "SagaDevHQ" / "proyectos")
        except nuevo.NuevoError as e:
            print(f"No he podido crear el proyecto: {e}", file=sys.stderr)
            return 12
        print(f"Jarvis: proyecto nuevo en {repo} (GitHub privado, rama main).")
    else:
        repo = Path(a.repo or ".").resolve()
    pol = policy.load(a.policy_dir)
    idx = build_index()
    if not request:
        print("Dime qué quieres: jarvis pide \"añade modo oscuro a la app\"", file=sys.stderr)
        return 2
    print(f"Jarvis: planificando en {repo.name}…")
    try:
        path, plan = planner.make_plan(request, repo, pol, sorted(idx["skills"]), profile=a.profile,
                                       log_dir=hq_home() / "planner")
    except planner.PlannerError as e:
        print(f"No he podido planificar: {e}", file=sys.stderr)
        return 12
    print(f"Plan guardado en {path.relative_to(repo)}\n")
    for st in plan["subtasks"]:
        print(f"  [{st['id']}] {st['title']} — {st['class']}, riesgo {st['risk']}"
              + (f" ({'; '.join(st['risk_reasons'])})" if st["risk_reasons"] else ""))
    if plan.get("questions") and not a.sin_dudas:
        print("\nAntes de seguir necesito que me aclares:")
        for q in plan["questions"]:
            print(f"  - {q}")
        print(f"\nEdita el plan o repite la petición con más detalle. Para lanzarlo tal cual: jarvis run {path}")
        return 13
    if a.solo_plan:
        print(f"\nPara ejecutarlo: jarvis run {path}")
        return 0
    print()
    try:
        return Runner(path, hq_home(), profile=a.profile, push=not a.no_push,
                      policy_dir=Path(a.policy_dir) if a.policy_dir else None, wait_minutes=a.wait).execute()
    except RunError as e:
        from . import notify
        notify.send(hq_home(), "Jarvis se ha parado", f"{request[:200]}\n{e}"[:600], priority="high", tags=["warning"])
        print(f"Parado: {e}", file=sys.stderr)
        return e.code


def cmd_avisos(a) -> int:
    from . import notify
    if a.action == "activar":
        c = notify.setup(hq_home(), a.url)
        print("Avisos activados. En el iPhone: app ntfy → + → suscribirse a este tema:\n")
        print(f"  servidor: {c['url']}\n  tema:     {c['topic']}\n")
        print("Luego prueba con: jarvis avisos probar")
    elif a.action == "probar":
        ok = notify.send(hq_home(), "Jarvis", "Prueba de aviso: si lees esto, funciona.", tags=["wave"])
        print("Enviado." if ok else "No se pudo enviar (¿avisos sin activar o sin red?).")
        return 0 if ok else 1
    else:
        p = notify.conf_path(hq_home())
        print("Avisos: " + (f"activos ({json.loads(p.read_text())['url']})" if p.exists() else "desactivados"))
    return 0


def _atender_pedidos(c, launcher=None) -> int:
    """Pedidos apuntados desde el iPhone en la Pi: se tratan como si se dijeran a Siri."""
    from . import notify
    from .voz import handle, launch
    try:
        pedidos = c.pedidos()
    except Exception as e:  # la cola puede no estar disponible; las tareas firmadas siguen su curso
        print(f"Pedidos: no he podido leerlos ({e})", file=sys.stderr)
        return 0
    from pi.pedir import looks_like_shell
    for p in pedidos:
        if looks_like_shell(p["text"]):
            print(f"Pedido {p['id']} ignorado: parece una orden de terminal, no un pedido.")
            continue
        reply = handle(p["text"], hq_home(), launcher=launcher or launch)
        print(f"Pedido {p['id']} ({p['via']}): {p['text'][:80]} → {reply}")
        notify.send(hq_home(), "Jarvis recogió tu pedido", f"«{p['text'][:120]}». {reply}", tags=["inbox_tray"])
    return len(pedidos)


def cmd_cola(a) -> int:
    from . import cola, signing
    from .run import Runner, RunError
    allowed = hq_home() / "allowed_signers"
    ident = allowed.read_text().split()[0] if allowed.exists() else ""
    key = signing.default_key(hq_home())
    c = cola.Client(hq_home(),
                    signer=(lambda t: signing.sign(t, key, cola.NAMESPACE)) if key else None,
                    verifier=lambda t, sg: bool(ident) and signing.verify(t, sg, allowed, ident, cola.NAMESPACE))
    try:
        if a.action == "encolar":
            if not a.plan:
                print("Uso: jarvis cola encolar PLAN.md", file=sys.stderr)
                return 2
            plan = check_file(Path(a.plan), policy.load(a.policy_dir))
            repo = Path(a.plan).resolve().parent
            while not (repo / ".git").exists() and repo != repo.parent:
                repo = repo.parent
            task = c.build(plan, repo, a.profile)
            print("Pon el dedo para firmar la tarea…")
            print(f"{task['task_id']}: {c.enqueue(task)}")
        elif a.action == "enviar":
            print(c.flush() or "Bandeja de salida vacía.")
        else:
            atendidos = _atender_pedidos(c)
            if a.solo_pedidos:  # la Pi: las tareas firmadas (planes del Mac) esperan al Mac
                if not atendidos:
                    print("No hay pedidos.")
                return 0
            got = c.take()
            if not got:
                if not atendidos:
                    print("No hay tareas en la cola.")
                return 0
            print(f"Recogida {got['task']['task_id']} (intento {got['attempt']})")
            try:
                code = Runner(got["plan_path"], hq_home(), profile=got["task"]["profile"], wait_minutes=0).execute()
            except RunError as e:
                code = e.code
            print(f"Resultado enviado: {c.finish(got['task']['task_id'], got['attempt'], code, f'exit {code}')}")
            return code
    except (cola.ColaError, signing.SignError, PlanError) as e:
        print(f"Cola: {e}", file=sys.stderr)
        return 14
    return 0


def cmd_issues(a) -> int:
    """Issues de GitHub con la etiqueta jarvis (las crea el dot de ChatGPT) → pedidos en la cola de la Pi."""
    from . import issues
    from pi.pedir import _call, looks_like_shell
    conf = hq_home() / "pi.json"
    repos = json.loads(conf.read_text()).get("repos", {}) if conf.exists() else {}
    if not repos:
        print("No hay repos en ~/.saga-hq/pi.json", file=sys.stderr)
        return 2
    try:
        owner = issues.gh("user")["login"]
        if a.etiquetas:
            for r in repos:
                issues.asegurar_etiquetas(r)
                print(f"{r}: etiquetas {issues.ETIQUETA} y {issues.RECOGIDO} listas")
            return 0
        hechas = issues.recoger(repos, owner, lambda t: _call("pedido", {"text": t})["id"],
                                hq_home() / "state/issues-vistas.json", es_shell=looks_like_shell)
    except (RuntimeError, OSError, KeyError, TypeError) as e:
        print(f"Issues: {e}", file=sys.stderr)
        return 14
    print("\n".join(hechas) or "No hay issues nuevas para Jarvis.")
    return 0


def cmd_gemini(a) -> int:
    from . import gemini
    question = " ".join(a.pregunta).strip()
    if not question:
        print("Uso: jarvis gemini \"pregunta\" [--repo carpeta]")
        return 2
    cwd = Path(a.repo).expanduser() if a.repo else Path.cwd()
    ok, text = gemini.ask(question, cwd, dict(os.environ), hq_home())
    print(text)
    env = dict(os.environ)
    print(f"\n(Gemini hoy: {gemini.used_today(Path.home(), env)}/{gemini._limit(env)} consultas)")
    return 0 if ok else 15


def cmd_estado(a) -> int:
    from .estado import text
    print(text(hq_home(), a.n))
    pend = _approvals_store().list_pending()
    if pend:
        print(f"\n{len(pend)} pendiente(s) de tu aprobación: jarvis approvals list")
    return 0


def cmd_voz(a) -> int:
    from .voz import handle, read_input
    text = os.environ.get("SSH_ORIGINAL_COMMAND") or " ".join(a.texto)
    source = "comando"
    if not text.strip() and not sys.stdin.isatty():
        text, source = read_input(sys.stdin), "stdin"
    log = hq_home() / "voz" / "ultima-entrada.txt"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(f"{source}: {text[:300]!r}\n", encoding="utf-8")
    print(handle(text, hq_home()))
    return 0


def cmd_pi(a) -> int:
    from . import pi_admin
    if a.action == "ssh-key":
        print("Pega esta clave en Raspberry Pi Imager (Servicios → SSH con clave pública):\n")
        print(pi_admin.ssh_key(Path.home()))
    else:
        entry = pi_admin.token(hq_home(), a.device)
        print("Añade esto a /srv/hq/etc/tokens.json en la Pi (es solo el sha256; el token se queda en el Mac):\n")
        print(pi_admin.tokens_json(entry))
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except (AttributeError, ValueError):
        pass
    prog = os.environ.get("HQ_PROG") or ("jarvis" if Path(sys.argv[0]).name.startswith("jarvis") else "hq")
    ap = argparse.ArgumentParser(prog=prog, description="Jarvis · Saga Dev HQ: planifica, enruta y ejecuta tareas con Codex y Claude")
    ap.add_argument("--version", action="version", version=f"hq {__version__}")
    ap.add_argument("--policy-dir", default=None, help="carpeta de políticas (por defecto ./policy del paquete)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("doctor", help="diagnóstico de solo lectura")
    d.add_argument("--json", action="store_true")
    d.set_defaults(fn=cmd_doctor)

    inf = sub.add_parser("informe", help="resumen en Markdown de los últimos siete días de runs.csv")
    inf.add_argument("--now", default=None, help="fin del periodo en formato ISO; sin zona se interpreta en UTC")
    inf.set_defaults(fn=cmd_informe)

    p = sub.add_parser("plan-check", help="valida PLAN.md y escribe plan.json")
    p.add_argument("plan")
    p.add_argument("-o", "--output", default=None)
    p.set_defaults(fn=cmd_plan_check)

    r = sub.add_parser("route", help="decide agente, modelo y skills por subtarea")
    r.add_argument("plan")
    r.add_argument("--dry-run", action="store_true", help="explica sin lanzar nada (obligatorio en Fase 1)")
    r.add_argument("--profile", choices=["eco", "auto", "turbo", "premium"])
    r.add_argument("--quota-dir", default=None)
    r.add_argument("--now", default=None, help="instante ISO para pruebas reproducibles")
    r.add_argument("-o", "--output", default=None)
    r.add_argument("--json", action="store_true")
    r.set_defaults(fn=cmd_route)

    qp = sub.add_parser("quota", help="estado de las instantáneas de cuota")
    qp.add_argument("action", nargs="?", choices=["show", "refresh"], default="show",
                    help="refresh lee la cuota de Codex por el App Server (no gasta cuota)")
    qp.add_argument("--quota-dir", default=None)
    qp.set_defaults(fn=cmd_quota)

    vg = sub.add_parser("vigilante", help="avisa al iPhone si la Pi no responde, el disco se llena o una cuota se agota")
    vg.set_defaults(fn=cmd_vigilante)
    rs = sub.add_parser("resumen", help="manda al iPhone el resumen del día (Pi, disco, cuotas, última copia)")
    rs.set_defaults(fn=cmd_resumen)

    sl = sub.add_parser("statusline", help="(uso interno) status line de Claude encadenada")
    sl.add_argument("action", nargs="?", choices=["run", "install", "uninstall", "status"], default="run")
    sl.set_defaults(fn=cmd_statusline)

    rn = sub.add_parser("run", help="ejecución supervisada: rama hq/*, Codex, checks, revisión, PR en borrador")
    rn.add_argument("plan")
    rn.add_argument("--profile", choices=["eco", "auto", "turbo", "premium"])
    rn.add_argument("--no-push", action="store_true", help="no sube la rama ni abre PR")
    rn.add_argument("--timeout", type=int, default=1800, help="segundos máximos por llamada a Codex")
    rn.add_argument("--wait", type=float, default=60,
                    help="minutos que Jarvis espera tu aprobación desde el iPhone antes de rendirse (0 = no esperar)")
    rn.set_defaults(fn=cmd_run)

    pd = sub.add_parser("pide", help="pide algo en lenguaje natural: Jarvis planifica y lo ejecuta")
    pd.add_argument("peticion", nargs="+", help='lo que quieres, entre comillas')
    pd.add_argument("--repo", help="repositorio (por defecto, la carpeta actual)")
    pd.add_argument("--nuevo", metavar="NOMBRE", help="crea un proyecto nuevo (repo privado) y lo construye")
    pd.add_argument("--profile", choices=["eco", "auto", "turbo", "premium"])
    pd.add_argument("--solo-plan", action="store_true", help="solo escribe el plan, no lo ejecuta")
    pd.add_argument("--sin-dudas", action="store_true", help="ejecuta aunque Codex tenga dudas abiertas")
    pd.add_argument("--no-push", action="store_true")
    pd.add_argument("--wait", type=float, default=60)
    pd.set_defaults(fn=cmd_pide)

    gm = sub.add_parser("gemini", help="pregunta suelta a Gemini (Antigravity, solo lectura, con tope diario)")
    gm.add_argument("pregunta", nargs="*")
    gm.add_argument("--repo", help="carpeta del proyecto que puede leer")
    gm.set_defaults(fn=cmd_gemini)
    es = sub.add_parser("estado", help="últimas tareas de Jarvis, su resultado y su PR")
    es.add_argument("-n", type=int, default=8)
    es.set_defaults(fn=cmd_estado)

    vz = sub.add_parser("voz", help="(Siri) responde a una frase dictada: estado, pendientes o una petición")
    vz.add_argument("texto", nargs="*")
    vz.set_defaults(fn=cmd_voz)

    nv = sub.add_parser("avisos", help="avisos al iPhone por ntfy: activar, probar, estado")
    nv.add_argument("action", nargs="?", choices=["activar", "probar", "estado"], default="estado")
    nv.add_argument("--url", default="https://ntfy.sh")
    nv.set_defaults(fn=cmd_avisos)

    cq = sub.add_parser("cola", help="cola de la Pi: encolar (firma con Touch ID), enviar, recoger")
    cq.add_argument("action", choices=["encolar", "enviar", "recoger"])
    cq.add_argument("plan", nargs="?")
    cq.add_argument("--profile", default="eco", choices=["eco", "auto", "turbo", "premium"])
    cq.add_argument("--solo-pedidos", action="store_true",
                    help="recoger: atiende solo los pedidos del iPhone (la Pi cuando el Mac está apagado)")
    cq.set_defaults(fn=cmd_cola)

    iq = sub.add_parser("issues", help="apunta como pedidos las issues de GitHub con la etiqueta jarvis (dot)")
    iq.add_argument("--etiquetas", action="store_true", help="crea las etiquetas jarvis y jarvis-recogido")
    iq.set_defaults(fn=cmd_issues)

    pp = sub.add_parser("pi", help="preparar la Raspberry Pi: llave SSH y token de la cola")
    pp.add_argument("action", choices=["ssh-key", "token"])
    pp.add_argument("device", nargs="?", default="mac")
    pp.set_defaults(fn=cmd_pi)

    sa = sub.add_parser("ssh-approve", help="(uso interno) orden forzada de la llave del iPhone")
    sa.add_argument("--key", required=True)
    sa.set_defaults(fn=cmd_ssh_approve)

    av = sub.add_parser("approvals", help="aprobaciones: list, request, verify, add-phone-key")
    av.add_argument("action", nargs="?", choices=["list", "aprobar", "rechazar", "request", "verify", "add-phone-key"], default="list")
    av.add_argument("id", nargs="?", help="id de la petición (para aprobar/rechazar)")
    av.add_argument("--task")
    av.add_argument("--plan-hash")
    av.add_argument("--summary")
    av.add_argument("--pubkey", help="llave pública; '-' o vacío para leerla de stdin")
    av.add_argument("--label", default="iphone")
    av.add_argument("--voz", action="store_true", help="la llave solo podrá usar Jarvis por voz (Siri)")
    av.set_defaults(fn=cmd_approvals)

    a = ap.parse_args(argv)
    try:
        return a.fn(a)
    except policy.PolicyError as e:
        print(f"Política inválida: {e}", file=sys.stderr)
        return 4
