"""Ingestion and normalization: every row is kept, or listed with a reason."""

import pytest

from cohortgate import drugs, ingest


@pytest.mark.parametrize("rule, change", [
    ("missing_patient", {"PATIENT": ""}),
    ("unknown_patient", {"PATIENT": "nobody"}),
    ("missing_date", {"date": ""}),
    ("invalid_date", {"date": "2011-02-30T10:00:00Z"}),
    ("invalid_date", {"date": "03/04/2011"}),
    ("invalid_date", {"date": "2011-03-04T25:00:00Z"}),
    ("before_birth", {"date": "1959-12-31T10:00:00Z"}),
    ("future_date", {"date": "2199-01-01T10:00:00Z"}),
    ("missing_code", {"CODE": " "}),
    ("invalid_code", {"CODE": "999-10-0001"}),
    ("missing_value", {"value": "NULL"}),
    ("not_a_number", {"value": "high"}),
    ("not_a_number", {"value": "inf"}),
    ("unit_missing", {"UNITS": ""}),
    ("unit_unknown", {"UNITS": "bananas"}),
    ("value_implausible", {"value": "70"}),
])
def test_bad_lab_rows_are_rejected_with_a_reason(world, rule, change):
    world.patient("a").lab("a").lab("a", **change).run()
    assert world.stopped() == {("observations", 2): rule}
    assert world.summary["files"]["observations"] == {"read": 2, "kept": 1, "rejected": 1, "removed": 0}


@pytest.mark.parametrize("code, value, unit, expected, expected_unit", [
    ("4548-4", "48", "mmol/mol", 6.543, "%"),
    ("2339-0", "5.5", "mmol/L", 99.088, "mg/dL"),
    ("2339-0", "90", "MG/DL", 90, "mg/dL"),
    ("6690-2", "5.1", "K/uL", 5.1, "10*3/uL"),
    ("10834-0", "2.7", "g/L", 2.7, "g/dL"),    # known label error, not a conversion
    ("10834-0", "27", "g/L", 2.7, "g/dL"),     # a real g/L value converts
    ("2885-2", "68.6", "g/dL", 6.86, "g/dL"),  # known label error
    ("2885-2", "7.1", "g/dL", 7.1, "g/dL"),
])
def test_one_unit_per_test(world, code, value, unit, expected, expected_unit):
    world.patient("a").lab("a", value, CODE=code, UNITS=unit).run()
    [(got, got_unit)] = world.sql("SELECT value, unit FROM results")
    assert got == pytest.approx(expected, abs=0.001) and got_unit == expected_unit


def test_repeats_are_removed_but_a_second_fill_is_not(world):
    world.patient("a").lab("a").lab("a").metformin("a", TOTALCOST="10").metformin("a", TOTALCOST="25").run()
    assert world.stopped() == {("observations", 2): "duplicate_row"}
    assert world.sql("SELECT count(*) FROM prescriptions") == [(2,)]


def test_two_results_at_the_same_time_are_kept_and_noted(world):
    world.patient("a").lab("a", "6.0").lab("a", "8.0").run()
    assert world.stopped() == {} and world.rule_rows("same_time_conflict") == 2


def test_patient_repeats(world):
    world.patient("same").patient("same", CITY="Elsewhere")
    world.patient("clash", born="1950-01-01").patient("clash", born="1980-01-01").lab("clash").run()
    assert world.stopped() == {("patients", 2): "duplicate_patient", ("patients", 3): "conflicting_patient",
                               ("patients", 4): "conflicting_patient", ("observations", 1): "unknown_patient"}


def test_bad_birth_date_keeps_the_patient_without_an_age(world):
    world.patient("a", born="1960-13-01").lab("a").run()
    assert world.sql("SELECT age FROM results") == [(None,)] and world.rule_rows("invalid_birth_date") == 1


def test_stop_before_start_is_blanked_and_the_row_is_kept(world):
    world.patient("a").metformin("a", STOP="2009-01-01T10:00:00Z").run()
    assert world.sql("SELECT stop_date FROM prescriptions") == [(None,)] and world.rule_rows("invalid_stop_date") == 1


def test_records_long_after_death(world):
    world.patient("a", DEATHDATE="2011-01-01").lab("a", date="2011-01-02T10:00:00Z").lab("a", date="2012-01-01T10:00:00Z").run()
    assert world.stopped() == {("observations", 2): "long_after_death"} and world.rule_rows("soon_after_death") == 1


def test_blank_drug_name_is_filled_from_its_code(world):
    world.patient("a").metformin("a").metformin("a", "2012-01-01T10:00:00Z", DESCRIPTION="").run()
    assert world.sql("SELECT DISTINCT drug FROM prescriptions") == [("metformin",)]


@pytest.mark.parametrize("bad_line", [b"1,2\n", b'"never closed\n', b"\xff\xfe,,,,,,,\n", b",,,,,,,,,,,\n", b"\n", b'"a"b,,,,,,,\n'])
def test_a_damaged_line_never_takes_good_rows_with_it(world, bad_line):
    world.patient("a").lab("a", "6.0").lab("a", "7.0").write()
    path = world.data / "observations.csv"
    header, first, second = path.read_bytes().splitlines(keepends=True)
    path.write_bytes(header + first + bad_line + second.replace(b"\r\n", b"\n"))  # line endings mixed too
    world.run(write=False)
    assert world.stopped() == {("observations", 2): "malformed_row"}
    assert world.sql("SELECT value FROM results ORDER BY 1") == [(6.0,), (7.0,)]


def test_reordered_and_extra_columns_are_fine(world):
    world.patient("a").lab("a").write()
    (world.data / "observations.csv").write_text(
        'units,note,VALUE,Type,description,CODE,encounter,PATIENT,DATE\n%,"x, y",7.0,numeric,A1c,4548-4,,A,2011-01-01T10:00:00Z\n')
    world.run(write=False)
    assert world.sql("SELECT value, unit FROM results") == [(7.0, "%")]


def test_missing_file_or_column_stops_the_run_with_a_clear_message(world):
    world.patient("a").write()
    (world.data / "conditions.csv").write_text("START,STOP\n")
    with pytest.raises(ingest.InputError, match="conditions.csv is missing the column.*PATIENT"):
        world.run(write=False)
    (world.data / "conditions.csv").unlink()
    with pytest.raises(ingest.InputError, match="conditions.csv was not found"):
        world.run(write=False)


@pytest.mark.parametrize("description, expected", [
    ("24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet", ["metformin"]),
    ("Glucophage 500 MG Oral Tablet", ["metformin"]),
    ("amLODIPine 2.5 MG Oral Tablet", ["amlodipine"]),
    ("Acetaminophen/Hydrocodone", ["acetaminophen", "hydrocodone"]),
    ("Vitamin B 12 5 MG/ML Injectable Solution", ["vitamin b 12"]),
    ("Sodium Chloride 9 MG/ML Injectable Solution", ["sodium chloride"]),
    ("insulin human  isophane 70 UNT/ML / Regular Insulin  Human 30 UNT/ML Injectable Suspension [Humulin]", ["insulin human"]),
    ("Ortho Tri-Cyclen 28 Day Pack", ["ethinyl estradiol", "norgestimate"]),
    ("", []),
])
def test_generic_names(description, expected):
    assert drugs.ingredients(description) == expected
