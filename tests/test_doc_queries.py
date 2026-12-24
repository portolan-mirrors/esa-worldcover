#!/usr/bin/env python3
"""Run every SQL and Python fence in the published docs; fail on an error or
an empty result.

The docs under catalog/ are the only copy of the queries: this reads them
from the Markdown. SQL runs in DuckDB (with httpfs and spatial), Python in a
subprocess with this interpreter. A fence preceded by ``<!-- no-rows -->``
may return no rows. The macrotile guides share one query shape, so only the
first macrotile of each collection runs.

    python tests/test_doc_queries.py              # against the published URLs
    DOCS_BASE=catalog python tests/test_doc_queries.py   # before publishing
"""
import os
import re
import subprocess
import sys
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "catalog"
PUBLIC = "https://data.source.coop/portolan-mirrors/esa-worldcover"
LOCAL = os.environ.get("DOCS_BASE")
FENCE = re.compile(r"(<!-- no-rows -->\s*)?```(sql|python)\n(.*?)```", re.S)


def docs() -> list[Path]:
    out = [CATALOG / "README.md", CATALOG / "AGENTS.md"]
    for coll in sorted(CATALOG.glob("*/collection.json")):
        cdir = coll.parent
        out += [cdir / "README.md", cdir / "AGENTS.md"]
        macros = sorted(cdir.glob("*/AGENTS.md"))
        out += macros[:1]
    return [p for p in out if p.exists()]


def localize(code: str, lang: str) -> str:
    """Point the published URLs at the local tree. DuckDB reads a path,
    urllib a file:// URL."""
    if not LOCAL:
        return code
    local = str((ROOT / LOCAL).resolve())
    return code.replace(PUBLIC, local if lang == "sql" else f"file://{local}")


def run_sql(code: str) -> int:
    con = duckdb.connect()
    con.sql("INSTALL httpfs; LOAD httpfs; INSTALL spatial; LOAD spatial;")
    statements = [s.strip() for s in code.split(";") if s.strip()
                  and not all(line.strip().startswith("--") for line in s.strip().splitlines())]
    rows = 0
    for stmt in statements:
        rel = con.sql(stmt)
        if rel is not None:
            result = rel.fetchall()
            rows = len(result)
            print("    " + repr(result[:3])[:300])
    return rows


def run_python(code: str) -> int:
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                          timeout=600)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip().splitlines()[-1] if proc.stderr else "failed")
    print("    " + proc.stdout.strip()[:300])
    return len(proc.stdout.strip().splitlines())


failures, ran = [], 0
for path in docs():
    for m in FENCE.finditer(path.read_text()):
        allow_empty, lang, code = bool(m.group(1)), m.group(2), localize(m.group(3), m.group(2))
        where = f"{path.relative_to(ROOT)} ({lang}, line {path.read_text()[:m.start()].count(chr(10)) + 1})"
        print(f"run {where}")
        ran += 1
        try:
            rows = run_sql(code) if lang == "sql" else run_python(code)
        except Exception as exc:  # noqa: BLE001 - report every failing fence
            failures.append(f"{where}: {exc}")
            continue
        if rows == 0 and not allow_empty:
            failures.append(f"{where}: returned no rows")

print(f"\n{ran} fence(s) run")
if failures:
    print("\n".join(f"FAIL {f}" for f in failures))
    sys.exit(1)
print("every documented query ran")
