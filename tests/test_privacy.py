"""No raw identifier in any output, and made-up IDs that stay the same."""

import pytest

from cohortgate import pipeline, privacy


def _everything_published(world):
    """Every value of every table, plus the report files, as one string."""
    tables = [t for (t,) in world.sql("SELECT table_name FROM duckdb_tables()")]
    text = " ".join(str(row) for t in tables for row in world.sql(f'SELECT * FROM "{t}"'))
    return text + " ".join((world.output / f).read_text() for f in (pipeline.REMOVED_ROWS, pipeline.REPORT, pipeline.REPORT_JSON))


def test_no_source_identifier_in_any_output(world):
    world.matching(12).lab("match-0000", ENCOUNTER="visit-77777", date="2013-01-01T00:00:00Z").lab("nobody").run()
    published = _everything_published(world).lower()
    for row in world.rows["patients"]:
        for column in ("Id", "SSN", "DRIVERS", "PASSPORT", "FIRST", "LAST", "ADDRESS", "CITY", "BIRTHDATE"):
            assert row[column].lower() not in published, column
    assert "visit-77777" not in published


def test_ids_are_stable_with_a_key_and_different_with_another(world, tmp_path):
    ids = "SELECT * FROM made_up_identities ORDER BY ALL"
    first = world.matching(12).run().sql(ids)
    assert world.run().sql(ids) == first
    world.key = tmp_path / "another-key"
    assert not {r[0] for r in world.run().sql(ids)} & {r[0] for r in first}


def test_one_patient_has_one_shift_across_all_files(world):
    world.patient("a", DEATHDATE="2015-05-05").diabetes("a", "2015-05-05").metformin("a", "2015-05-05T10:00:00Z")
    world.lab("a", date="2015-05-05T23:59:59Z").run()
    [(shifted,)] = world.sql("SELECT date FROM diagnoses")
    assert str(shifted) != "2015-05-05"
    assert world.sql("SELECT p.date, r.date, d.death_date FROM prescriptions p, results r, patients d") == [(shifted,) * 3]


def test_shift_is_never_zero():
    shifts = {privacy.shift_days(b"k" * 32, str(n)) for n in range(20000)}
    assert 0 not in shifts and min(shifts) == -365 and max(shifts) == 365


def test_personal_text_images_and_rare_values_are_withheld(world):
    for n in range(12):
        world.patient(f"p{n}").lab(f"p{n}", "Never smoker", CODE="72166-2", UNITS="", TYPE="text")
    note = {"CODE": "75325-1", "UNITS": "", "TYPE": "text"}
    world.lab("p0", "Zed0 called about results", **note).lab("p1", "iVBOR" * 100, **note).lab("p2", "one of a kind", **note).run()
    assert world.sql("SELECT DISTINCT text_value FROM results WHERE text_value IS NOT NULL") == [("Never smoker",)]
    assert [world.rule_rows(r) for r in ("own_details_withheld", "payload_withheld", "rare_text_withheld")] == [1, 1, 1]


def test_a_name_in_the_drug_or_diagnosis_column_is_not_published(world):
    world.patient("a").metformin("a", DESCRIPTION="Zed0 Quux0 tablets")
    world.add("conditions", START="2011-01-01", PATIENT="a", CODE="44054006", DESCRIPTION="Quux0 has diabetes").run()
    assert "quux0" not in _everything_published(world).lower()


def test_small_groups_and_great_ages_are_merged(world):
    world.matching(12)
    for n in range(10):
        world.patient(f"r{n}", RACE="black" if n < 5 else "asian")
    world.patient("old", born="1901-01-01").lab("old", date="2005-01-01T10:00:00Z").run()
    assert dict(world.sql("SELECT race, count(*) FROM patients GROUP BY 1")) == {"white": 13, "other": 10}
    assert world.sql("SELECT max(age) FROM results") == [(90,)]


def test_the_report_does_not_state_the_size_of_a_small_group(world):
    world.matching(12).patient("x", RACE="native").run()
    [rule] = [r for r in world.summary["rules"] if r["rule"] == "rare_text_withheld"]
    assert rule["rows"] == "under 10"


def test_a_failed_leak_check_publishes_nothing(world, monkeypatch):
    monkeypatch.setattr(privacy, "made_up_id", lambda key, kind, value: value)  # someone breaks the ID step
    world.matching(12)
    with pytest.raises(privacy.PrivacyError):
        world.run()
    assert list(world.output.iterdir()) == []
