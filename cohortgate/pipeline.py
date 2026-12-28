"""Run the whole pipeline: CSV folder in, private dataset and reports out."""

import json
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import duckdb

from . import ingest, normalize, privacy
from .config import MIN_COUNT
from .rules import RULES

DATASET = "research.duckdb"
REMOVED_ROWS = "removed_rows.csv"
REPORT = "quality_report.md"
REPORT_JSON = "quality_report.json"


def run(data, output, key_file, shift=True):
    """Build everything in a scratch folder and publish only if the leak check passes.

    The scratch folder holds raw patient data, so it is always deleted.
    """
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    key = privacy.load_key(key_file)
    with tempfile.TemporaryDirectory(prefix="cohortgate-") as scratch:
        built = Path(scratch) / "publish"
        built.mkdir()
        con = duckdb.connect(str(Path(scratch) / "staging.duckdb"))
        try:
            rows_in = ingest.load(con, data, scratch)
            log = normalize.run(con)
            con.execute(f"ATTACH '{built / DATASET}' AS out")
            privacy.build(con, log, key, shift, scratch)
            # Tells the query ledger whether a rebuild used the same input.
            dataset_id = privacy.made_up_id(key, "DATA", ingest.fingerprint(data))
            con.execute("CREATE TABLE out.about AS SELECT ? AS dataset_id, ? AS dates_shifted", [dataset_id, shift])

            _write_removed_rows(con, built / REMOVED_ROWS)
            summary = _summary(con, rows_in, shift)
            columns, identifiers = privacy.check_for_leaks(con, [built / REMOVED_ROWS])
            summary["leak_check"] = {"text_columns_scanned": columns, "source_identifiers_looked_for": identifiers, "found": 0}
            con.execute("DETACH out")
        finally:
            con.close()
        (built / REPORT_JSON).write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        (built / REPORT).write_text(_markdown(summary), encoding="utf-8")
        for path in built.iterdir():
            shutil.move(str(path), str(output / path.name))
    return summary


def _write_removed_rows(con, path):
    """One line per rejected or removed row.

    It names the row and the reason but never the content, because the content
    is patient data. Anyone allowed to see the source can look the row up.
    """
    parts = ["SELECT file, row_no, 'malformed_row' AS rule FROM bad_csv"]
    parts += [f"SELECT '{f}', row_no, rule FROM clean_{f} WHERE rule IS NOT NULL" for f in ingest.REQUIRED_COLUMNS]
    con.execute("CREATE TABLE rule_text (rule VARCHAR, action VARCHAR, what VARCHAR)")
    con.executemany("INSERT INTO rule_text VALUES (?, ?, ?)", [(k, r.action, r.what) for k, r in RULES.items()])
    con.execute(f"CREATE TABLE stopped_rows AS {' UNION ALL '.join(parts)}")
    con.execute(
        f"""COPY (SELECT file, row_no AS data_row, action, rule, what AS reason
                  FROM stopped_rows JOIN rule_text USING (rule) ORDER BY file, row_no)
            TO '{path}' (HEADER, DELIMITER ',')"""
    )


def _summary(con, rows_in, shift):
    files = {}
    tables = {"patients": "patients", "conditions": "diagnoses", "medications": "prescriptions", "observations": "results"}
    for name, table in tables.items():
        kept = con.execute(f"SELECT count(*) FROM out.{table}").fetchone()[0]
        by_action = dict(con.execute(
            "SELECT action, count(*) FROM stopped_rows JOIN rule_text USING (rule) WHERE file = ? GROUP BY action", [name]).fetchall())
        counts = {"read": rows_in[name], "kept": kept,
                  "rejected": by_action.get("rejected", 0), "removed": by_action.get("removed", 0)}
        if counts["read"] != counts["kept"] + counts["rejected"] + counts["removed"]:
            raise RuntimeError(f"Row counts for {name} do not add up: {counts}")
        files[name] = counts
    rules = [
        {"file": f, "rule": r, "rows": _safe_rows(f, r, n), "action": RULES[r].action, "what": RULES[r].what, "why": RULES[r].why}
        for f, r, n in con.execute("SELECT file, rule, rows FROM rule_log ORDER BY file, rule").fetchall()
    ]
    return {"built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "dates_shifted": shift,
            "files": files, "rules": rules}


def _safe_rows(file, rule, rows):
    """In patients.csv one row is one person, so the size of a small ethnic
    group is held back here just as it is in the API."""
    if file == "patients" and rule == "rare_text_withheld" and rows < MIN_COUNT:
        return f"under {MIN_COUNT}"
    return rows


def show_number(value):
    return f"{value:,}" if isinstance(value, int) else value


def _markdown(summary):
    lines = ["# Data quality report", "", "## Every row is accounted for", "",
             "| File | Read | Kept | Rejected | Removed as repeats |", "|---|--:|--:|--:|--:|"]
    for name, c in summary["files"].items():
        lines.append(f"| {name}.csv | {c['read']:,} | {c['kept']:,} | {c['rejected']:,} | {c['removed']:,} |")
    lines += ["", f"`{REMOVED_ROWS}` lists each rejected or removed row by number, with the reason.", "",
              "## Rows affected by each rule", "", "| File | Rule | Action | Rows | What | Why |", "|---|---|---|--:|---|---|"]
    fired = {r["rule"] for r in summary["rules"]}
    for r in summary["rules"]:
        lines.append(f"| {r['file']} | `{r['rule']}` | {r['action']} | {show_number(r['rows'])} | {r['what']} | {r['why']} |")
    lines += ["", "## Rules that found nothing in this data", ""]
    lines += [f"- `{k}` ({r.action}): {r.what}. {r.why}" for k, r in RULES.items() if k not in fired]
    leak = summary["leak_check"]
    lines += ["", "## Leak check", "",
              f"Looked for {leak['source_identifiers_looked_for']:,} source identifiers in {leak['text_columns_scanned']} "
              f"text columns and the removed-row list. Found {leak['found']}.", ""]
    return "\n".join(lines)
