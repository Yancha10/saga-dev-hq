"""Resumen semanal de metrics/runs.csv, sin modificar el registro ni publicar nada."""
from __future__ import annotations

import csv
import html
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .quota import now_utc, parse_ts


_COLUMNS = {
    "run_id", "fecha", "perfil", "subtarea", "intentos", "checks_ok",
    "hallazgos_revision", "minutos", "resultado",
}
_RESULTS = {
    "listo": "Listo", "checks_fallan": "Fallos en comprobaciones",
    "revision_changes": "Revisión: cambios pedidos", "revision_block": "Revisión: bloqueada",
    "revision_error": "Revisión: error",
}


def _cell(value: str) -> str:
    # Los campos del CSV son texto, nunca marcado ni HTML ejecutable.
    value = html.escape(" ".join(value.split()), quote=False)
    for char in "\\`*_{}[]()#!|":
        value = value.replace(char, "\\" + char)
    return value


def generate(path: Path | str, now: datetime | None = None) -> str:
    """Devuelve Markdown en español para [now - 7 días, now], ambos incluidos.

    `path` apunta al CSV, no al directorio de HQ. Las fechas sin zona se
    interpretan en UTC. Un archivo ausente o vacío produce un informe sin datos;
    los errores de lectura y los registros inválidos generan excepciones.
    Cada fila cuenta como una subtarea registrada, incluso si se repite su ID.
    No se suman minutos ni aprobaciones: Runner los repite por subtarea.
    """
    end = now if now is not None else now_utc()
    end = end.replace(tzinfo=timezone.utc) if end.tzinfo is None else end.astimezone(timezone.utc)
    start = end - timedelta(days=7)
    rows = []
    try:
        source = Path(path).open(encoding="utf-8-sig", newline="")
    except FileNotFoundError:
        source = None
    if source is not None:
        with source:
            reader = csv.DictReader(source, strict=True)
            if reader.fieldnames and not _COLUMNS.issubset(reader.fieldnames):
                raise ValueError("runs.csv: faltan columnas: " + ", ".join(sorted(_COLUMNS - set(reader.fieldnames))))
            for row in reader:
                line = reader.line_num
                if None in row or any(value is None for value in row.values()):
                    raise ValueError(f"runs.csv: fila incompleta o con columnas extra en la línea {line}")
                timestamp = parse_ts(row["fecha"])
                if timestamp is None:
                    raise ValueError(f"runs.csv: fecha inválida en la línea {line}")
                if not start <= timestamp <= end:
                    continue
                try:
                    attempts = int(row["intentos"])
                    findings = int(row["hallazgos_revision"])
                    minutes = Decimal(row["minutos"])
                    valid = (attempts >= 0 and findings >= 0 and minutes.is_finite()
                             and minutes >= 0 and row["checks_ok"] in ("True", "False")
                             and all(row[key].strip() for key in ("run_id", "subtarea", "perfil", "resultado")))
                except (ValueError, InvalidOperation):
                    valid = False
                if not valid:
                    raise ValueError(f"runs.csv: métricas inválidas en la línea {line}")
                rows.append((timestamp, row, attempts, findings, minutes))

    lines = ["# Informe semanal de Jarvis", "",
             f"Periodo UTC: {start.isoformat()} → {end.isoformat()} (extremos incluidos).", ""]
    if not rows:
        lines.append("No hay subtareas registradas en los últimos siete días.")
        return "\n".join(lines) + "\n"

    lines += [f"- Subtareas registradas: {len(rows)}.",
              f"- Intentos: {sum(item[2] for item in rows)}.",
              f"- Comprobaciones sin fallos registrados: {sum(item[1]['checks_ok'] == 'True' for item in rows)} de {len(rows)}.",
              f"- Hallazgos de revisión: {sum(item[3] for item in rows)}.", ""]
    for title, column, labels in (("Resultados", "resultado", _RESULTS), ("Perfiles", "perfil", {})):
        lines += [f"## {title}", "", "| Valor | Subtareas |", "| --- | ---: |"]
        counts = Counter(item[1][column] for item in rows)
        lines += [f"| {_cell(labels.get(value, value))} | {count} |" for value, count in sorted(counts.items())]
        lines.append("")

    lines += ["## Detalle", "",
              "Los minutos corresponden a la ejecución completa y se repiten por subtarea; no se suman.",
              "Un resultado listo no confirma que se haya fusionado la rama.", "",
              "| Fecha UTC | Ejecución | Subtarea | Resultado | Minutos de ejecución |",
              "| --- | --- | --- | --- | ---: |"]
    for timestamp, row, _, _, minutes in sorted(rows, key=lambda item: (item[0], item[1]["run_id"], item[1]["subtarea"])):
        result = _RESULTS.get(row["resultado"], row["resultado"])
        lines.append(f"| {timestamp.astimezone(timezone.utc).isoformat()} | {_cell(row['run_id'])} "
                     f"| {_cell(row['subtarea'])} | {_cell(result)} | {minutes:f} |")
    return "\n".join(lines) + "\n"
