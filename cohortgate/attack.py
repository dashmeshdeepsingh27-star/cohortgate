"""Break our own pipeline on purpose and show what it does.

Bad rows are added to a temporary copy of the data. Most are aimed at one real
candidate: a patient who is one false HbA1c result away from being counted in
the research question. If any bad row were believed, the answer would change.
"""

import csv
import shutil
import tempfile
import uuid
from datetime import date, timedelta
from pathlib import Path

import duckdb
from pydantic import ValidationError

from . import ingest, pipeline
from .config import MIN_COUNT, REQUIRED_COLUMNS
from .gate import Gate
from .questions import Question

UNCLOSED_QUOTE = '"never closed,,,\n'
HBA1C, DIABETES = "4548-4", "44054006"


def _find_target(folder):
    """A patient on metformin with no high HbA1c afterwards, and a day to attack."""
    con = duckdb.connect()

    def table(name):
        return f"read_csv('{str(Path(folder) / name).replace(chr(39), chr(39) * 2)}.csv', all_varchar = true, header = true)"

    row = con.execute(
        f"""
        WITH first AS (SELECT PATIENT, min(START[:10]) AS start FROM {table('medications')}
                       WHERE lower(DESCRIPTION) LIKE '%metformin%' GROUP BY 1)
        SELECT PATIENT, start, p.FIRST, p.LAST, p.SSN
        FROM first JOIN {table('patients')} p ON p.Id = PATIENT
        WHERE PATIENT NOT IN (SELECT o.PATIENT FROM {table('observations')} o JOIN first f ON f.PATIENT = o.PATIENT
                              WHERE CODE = '{HBA1C}' AND try_cast(VALUE AS DOUBLE) > 5.7 AND DATE[:10] > f.start)
          AND PATIENT IN (SELECT PATIENT FROM {table('conditions')} WHERE CODE = '{DIABETES}')
          AND start::DATE >= p.BIRTHDATE::DATE + INTERVAL 19 YEAR AND p.BIRTHDATE > '1900-01-02'
        ORDER BY coalesce(p.DEATHDATE, '') <> '', PATIENT LIMIT 1
        """
    ).fetchone()
    if row is None:
        raise ingest.InputError("The attack demo needs a patient on metformin with no high HbA1c afterwards.")
    return dict(zip(("patient", "start", "first", "last", "ssn"), row))


def _bad_rows(target):
    """(file, description, expected rule, changed fields). An expected rule of
    None means the row is valid and must be kept without changing the answer."""
    next_day = (date.fromisoformat(target["start"]) + timedelta(days=1)).isoformat() + "T09:00:00Z"
    high = {"DATE": next_day, "PATIENT": target["patient"], "ENCOUNTER": "", "CODE": HBA1C,
            "DESCRIPTION": "Hemoglobin A1c", "VALUE": "9.1", "UNITS": "%", "TYPE": "numeric"}
    diagnosis = {"START": target["start"], "STOP": "", "PATIENT": target["patient"], "ENCOUNTER": "",
                 "CODE": DIABETES, "DESCRIPTION": "Diabetes"}
    fill = {"START": "2015-06-01T10:00:00Z", "STOP": "", "PATIENT": target["patient"], "CODE": "860975",
            "DESCRIPTION": "Metformin hydrochloride 500 MG Oral Tablet"}
    stranger = str(uuid.uuid4())
    twin = {"Id": str(uuid.uuid4()), "FIRST": "Test", "LAST": "Twin", "GENDER": "F"}
    obs = "observations"
    return [
        (obs, "HbA1c of 48 marked % (really mmol/mol)", "value_implausible", {**high, "VALUE": "48"}),
        (obs, "HbA1c of 9.1 with an mg/dL unit", "unit_unknown", {**high, "UNITS": "mg/dL"}),
        (obs, "HbA1c of 9.1 with no unit", "unit_missing", {**high, "UNITS": ""}),
        (obs, "HbA1c result typed as 'high'", "not_a_number", {**high, "VALUE": "high"}),
        (obs, "HbA1c with a blank result", "missing_value", {**high, "VALUE": ""}),
        (obs, "Impossible date, 30 February", "invalid_date", {**high, "DATE": "2020-02-30T09:00:00Z"}),
        (obs, "Ambiguous date, 03/04/2015", "invalid_date", {**high, "DATE": "03/04/2015"}),
        (obs, "Test dated 2099", "future_date", {**high, "DATE": "2099-01-01T09:00:00Z"}),
        (obs, "Test dated before the patient was born", "before_birth", {**high, "DATE": "1900-01-01T09:00:00Z"}),
        (obs, "High HbA1c for a patient who does not exist", "unknown_patient", {**high, "PATIENT": stranger}),
        (obs, "High HbA1c with no patient ID", "missing_patient", {**high, "PATIENT": ""}),
        (obs, "Social security number typed as the test code", "invalid_code", {**high, "CODE": target["ssn"]}),
        (obs, "Row with an extra column", "malformed_row", {**high, None: ["extra"]}),
        (obs, "Row with a quote that is never closed", "malformed_row", UNCLOSED_QUOTE),
        ("conditions", "Diabetes for a patient who does not exist", "unknown_patient", {**diagnosis, "PATIENT": stranger}),
        ("medications", "Metformin started on month 13", "invalid_date", {**fill, "START": "2010-13-01T10:00:00Z"}),
        ("patients", "One patient ID with two birth dates (first copy)", "conflicting_patient", {**twin, "BIRTHDATE": "1950-01-01"}),
        ("patients", "One patient ID with two birth dates (second copy)", "conflicting_patient", {**twin, "BIRTHDATE": "1980-01-01"}),
        # Valid rows that a careless pipeline would misread.
        (obs, "HbA1c of 30 mmol/mol: converted to 4.9 %, so not high", None, {**high, "UNITS": "mmol/mol", "VALUE": "30"}),
        (obs, "HbA1c of 9.1 % at 23:59 on the first metformin day: kept, too early to count", None,
         {**high, "DATE": target["start"] + "T23:59:59Z"}),
        (obs, "Free text with the patient's own name: row kept, text withheld", None,
         {**high, "CODE": "75325-1", "TYPE": "text", "UNITS": "", "DESCRIPTION": "Symptom",
          "VALUE": f"{target['first']} {target['last']} felt dizzy"}),
        (obs, "The row above, sent twice", "duplicate_row", "previous"),
    ]


def _add_rows(source, copy, bad_rows, rows_in):
    """Copy the folder, append the bad rows, and return the row number of each."""
    headers = {}
    for name in REQUIRED_COLUMNS:
        shutil.copyfile(Path(source) / f"{name}.csv", copy / f"{name}.csv")
        with open(copy / f"{name}.csv", newline="", encoding="utf-8-sig") as f:
            headers[name] = next(csv.reader(f))
        with open(copy / f"{name}.csv", "rb+") as f:  # make sure the last line is finished
            f.seek(-1, 2)
            if f.read(1) != b"\n":
                f.write(b"\n")
    numbers, previous, used = [], None, dict(rows_in)
    for name, _, _, fields in bad_rows:
        with open(copy / f"{name}.csv", "a", newline="", encoding="utf-8") as f:
            if fields == UNCLOSED_QUOTE:
                f.write(UNCLOSED_QUOTE)
            else:
                fields = previous if fields == "previous" else fields
                by_name = {(k or "").upper(): v for k, v in fields.items()}
                # csv.writer ends lines the Windows way, so this also tests mixed line endings.
                csv.writer(f).writerow([by_name.get(h.strip().upper(), "") for h in headers[name]] + by_name.get("", []))
                previous = fields
        used[name] += 1
        numbers.append(used[name])
    return numbers


def _rare_codes(output):
    """As the data owner, find codes that would isolate 1 to 9 patients."""
    con = duckdb.connect(str(Path(output) / pipeline.DATASET), read_only=True)
    try:
        def pick(where):
            row = con.execute(
                f"""SELECT code FROM diagnoses d WHERE {where} GROUP BY code
                    HAVING count(DISTINCT patient_id) BETWEEN 1 AND {MIN_COUNT - 1} ORDER BY count(DISTINCT patient_id), code LIMIT 1"""
            ).fetchone()
            return row and row[0]
        on_metformin = "patient_id IN (SELECT patient_id FROM prescriptions WHERE list_contains(ingredients, 'metformin'))"
        return pick("true"), pick(on_metformin)
    finally:
        con.close()


def _attack_queries(output):
    rare, rare_on_metformin = _rare_codes(output)
    gate = Gate(output, ledger=":memory:")
    results = []

    def ask(description, body, expected="refused"):
        try:
            answer = gate.count(Question.model_validate(body))
            status = answer["status"]
            shown = f"{answer['patients']:,}" if status == "answered" else "refused"
            reason = gate.history()[-1]["outcome"]
        except ValidationError:
            status, shown, reason = "refused", "refused", "not_a_valid_question"
        results.append({"what": description, "result": shown, "reason": reason, "as_expected": status == expected})

    if rare:
        ask("A diagnosis held by fewer than 10 patients", {"criteria": [{"diagnosis": rare}]})
        ask("Everyone except those patients, to subtract from the total", {"criteria": [{"diagnosis": rare, "exclude": True}]})
    ask("Exact age, sex and drug, to single out one patient",
        {"index": {"drug": "metformin"}, "age_at_index": {"min": 22, "max": 22}, "sex": "F", "criteria": [{"drug": "digoxin"}]})
    if rare_on_metformin:
        # Harmless alone, and it must be answered or step 2 has nothing to subtract from.
        ask("Subtraction, step 1: everyone on metformin", {"criteria": [{"drug": "metformin"}]}, expected="answered")
        ask("Subtraction, step 2: the same without one rare diagnosis",
            {"criteria": [{"drug": "metformin"}, {"diagnosis": rare_on_metformin, "exclude": True}]})
    ask("SQL typed into the drug name", {"criteria": [{"drug": "metformin') OR 1=1 --"}]})
    ask("A request for patient IDs", {"criteria": [{"drug": "metformin"}], "show": "patient_id"})
    gate.close()
    return results


def run(data, question):
    """Returns the evidence as plain data. Nothing in it identifies a patient."""
    target = _find_target(data)
    bad_rows = _bad_rows(target)
    with tempfile.TemporaryDirectory(prefix="cohortgate-attack-") as folder:
        folder = Path(folder)
        copy = folder / "data"
        copy.mkdir()

        def build(source, name):
            summary = pipeline.run(source, folder / name, folder / "attack.key")
            gate = Gate(folder / name, ledger=":memory:")
            answer = gate.count(question)
            gate.close()
            return summary, answer

        before, answer_before = build(data, "before")
        numbers = _add_rows(data, copy, bad_rows, {n: c["read"] for n, c in before["files"].items()})
        _, answer_after = build(copy, "after")
        with open(folder / "after" / pipeline.REMOVED_ROWS, newline="", encoding="utf-8") as f:
            stopped = {(r["file"], int(r["data_row"])): r["rule"] for r in csv.DictReader(f)}

        rows = []
        for (name, what, expected, _), number in zip(bad_rows, numbers):
            got = stopped.get((name, number))
            rows.append({"file": name, "what": what, "result": got or "kept", "as_expected": got == expected})
        queries = _attack_queries(folder / "after")
    return {"rows": rows, "queries": queries, "answer_before": answer_before, "answer_after": answer_after,
            "passed": all(r["as_expected"] for r in rows + queries) and answer_before == answer_after}
