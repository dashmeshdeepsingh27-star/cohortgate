"""Small made-up datasets. No test needs the real download."""

import csv
import sys
from pathlib import Path

import duckdb
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from cohortgate import pipeline  # noqa: E402
from cohortgate.gate import Gate  # noqa: E402
from cohortgate.questions import Question  # noqa: E402

COLUMNS = {
    "patients": "Id,BIRTHDATE,DEATHDATE,SSN,DRIVERS,PASSPORT,PREFIX,FIRST,LAST,SUFFIX,MAIDEN,MARITAL,RACE,ETHNICITY,GENDER,"
                "BIRTHPLACE,ADDRESS,CITY,STATE,COUNTY,ZIP,LAT,LON,HEALTHCARE_EXPENSES,HEALTHCARE_COVERAGE",
    "conditions": "START,STOP,PATIENT,ENCOUNTER,CODE,DESCRIPTION",
    "medications": "START,STOP,PATIENT,PAYER,ENCOUNTER,CODE,DESCRIPTION,BASE_COST,PAYER_COVERAGE,DISPENSES,TOTALCOST,"
                   "REASONCODE,REASONDESCRIPTION",
    "observations": "DATE,PATIENT,ENCOUNTER,CODE,DESCRIPTION,VALUE,UNITS,TYPE",
}


class World:
    """A folder of made-up patients that a test can add to and then run."""

    def __init__(self, folder):
        self.data = folder / "data"
        self.output = folder / "output"
        self.key = folder / "key"
        self.data.mkdir()
        self.rows = {name: [] for name in COLUMNS}

    def add(self, file, **values):
        self.rows[file].append(values)
        return self

    def patient(self, name, born="1960-01-01", **extra):
        n = len(self.rows["patients"])
        return self.add("patients", **{
            "Id": name, "BIRTHDATE": born, "SSN": f"999-10-{n:04}", "DRIVERS": f"S999{n:05}", "PASSPORT": f"X{n:08}X",
            "FIRST": f"Zed{n}", "LAST": f"Quux{n}", "RACE": "white", "ETHNICITY": "nonhispanic", "GENDER": "F",
            "ADDRESS": f"{n} Hidden Lane", "CITY": "Secretville", "STATE": "Nowhere", "ZIP": "00001", **extra})

    def diabetes(self, patient, start="2009-01-01"):
        return self.add("conditions", START=start, PATIENT=patient, CODE="44054006", DESCRIPTION="Diabetes")

    def metformin(self, patient, start="2010-01-01T10:00:00Z", **extra):
        return self.add("medications", **{"START": start, "PATIENT": patient, "CODE": "860975", "DISPENSES": "1",
                        "DESCRIPTION": "24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet", **extra})

    def lab(self, patient, value="7.0", date="2011-01-01T10:00:00Z", **extra):
        return self.add("observations", **{"DATE": date, "PATIENT": patient, "CODE": "4548-4", "VALUE": value, "UNITS": "%",
                        "DESCRIPTION": "Hemoglobin A1c/Hemoglobin.total in Blood", "TYPE": "numeric", **extra})

    def matching(self, count, prefix="match"):
        """Patients who all meet the research question."""
        for n in range(count):
            who = f"{prefix}-{n:04}"
            self.patient(who).diabetes(who).metformin(who).lab(who)
        return self

    def write(self):
        for name, columns in COLUMNS.items():
            with open(self.data / f"{name}.csv", "w", newline="") as f:
                writer = csv.DictWriter(f, columns.split(","))
                writer.writeheader()
                writer.writerows(self.rows[name])

    def run(self, write=True, **options):
        if write:
            self.write()
        self.summary = pipeline.run(self.data, self.output, self.key, **options)
        return self

    def sql(self, query):
        with duckdb.connect(str(self.output / pipeline.DATASET), read_only=True) as con:
            return con.execute(query).fetchall()

    def stopped(self):
        """{(file, row number): rule} for every rejected or removed row."""
        with open(self.output / pipeline.REMOVED_ROWS, newline="") as f:
            return {(r["file"], int(r["data_row"])): r["rule"] for r in csv.DictReader(f)}

    def rule_rows(self, rule):
        return sum(r["rows"] for r in self.summary["rules"] if r["rule"] == rule)

    def ask(self, question):
        gate = Gate(self.output, ledger=":memory:")
        try:
            return gate.count(Question.model_validate(question))
        finally:
            gate.close()


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


@pytest.fixture
def research_question():
    return {"index": {"drug": "metformin"}, "age_at_index": {"min": 18},
            "criteria": [{"diagnosis": "44054006"}, {"lab": "4548-4", "gt": 5.7, "when": "after"}]}
