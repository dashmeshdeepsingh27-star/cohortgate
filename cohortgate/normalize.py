"""Step 2. Clean each file and give every bad row one reason.

Each clean_<file> table keeps all rows and has a `rule` column. NULL means the
row is good. Anything else is the id of the rule (see rules.py) that stopped
it. Rules are tried from top to bottom, and the first match wins, so rows in
always equals rows kept + rows rejected + rows removed.
"""

import csv

from . import drugs
from .config import MAX_DAYS_AFTER_DEATH, POSTHUMOUS_CODES, REFERENCE_DIR

BLANKS = "('', 'null', 'none', 'na', 'n/a', 'nan')"
POSTHUMOUS = "(" + ", ".join(f"'{c}'" for c in POSTHUMOUS_CODES) + ")"

MACROS = f"""
-- Trim, squeeze spaces, and treat every way of writing "blank" as NULL.
CREATE MACRO tidy(x) AS
    CASE WHEN lower(trim(x)) IN {BLANKS} THEN NULL ELSE regexp_replace(trim(x), '\\s+', ' ', 'g') END;

-- The calendar date as written, or NULL if it is not a real ISO date. A time
-- and zone may follow; they must be valid too, but they never move the date.
CREATE MACRO iso_date(x) AS
    CASE WHEN regexp_full_match(x,
        '\\d{{4}}-\\d{{2}}-\\d{{2}}([T ]([01]\\d|2[0-3]):[0-5]\\d(:[0-5]\\d(\\.\\d+)?)?(Z|[+-]\\d{{2}}:?\\d{{2}})?)?')
    THEN try_cast(left(x, 10) AS DATE) END;

-- Completed years. Someone born on 29 February has their birthday on 1 March
-- in other years.
CREATE MACRO age_on(birth, day) AS
    CAST(year(day) - year(birth) - CASE WHEN strftime(day, '%m%d') < strftime(birth, '%m%d') THEN 1 ELSE 0 END AS INTEGER);
"""

# Checks shared by the three clinical files. They need the columns: patient,
# code, date_text, date, and the joined patient p.
EVENT_CHECKS = f"""
    WHEN e.patient IS NULL THEN 'missing_patient'
    WHEN p.patient IS NULL THEN 'unknown_patient'
    WHEN e.code IS NULL THEN 'missing_code'
    WHEN NOT regexp_full_match(e.code, '{{code_pattern}}') THEN 'invalid_code'
    WHEN e.date_text IS NULL THEN 'missing_date'
    WHEN e.date IS NULL THEN 'invalid_date'
    WHEN e.date > current_date THEN 'future_date'
    WHEN e.date < p.birth THEN 'before_birth'
    WHEN e.date > p.death + {MAX_DAYS_AFTER_DEATH} AND e.code NOT IN {POSTHUMOUS} THEN 'long_after_death'
"""
SNOMED = r"\d{6,18}"
RXNORM = r"\d{1,8}"
# LOINC, a SNOMED code used for a test, or one of the life-year scores.
LOINC = r"\d{1,7}-\d|\d{6,18}|QALY|DALY|QOLS"


class RuleLog:
    """Counts how many rows each rule touched."""

    def __init__(self, con):
        self.con = con
        con.execute("CREATE TABLE rule_log (file VARCHAR, rule VARCHAR, rows BIGINT)")

    def add(self, file, rule, count_sql):
        rows = self.con.execute(count_sql).fetchone()[0] or 0
        if rows:
            self.con.execute("INSERT INTO rule_log VALUES (?, ?, ?)", [file, rule, rows])

    def add_stopped(self, file):
        """Log every rejected or removed row of a finished clean_<file> table."""
        self.con.execute(
            f"INSERT INTO rule_log SELECT '{file}', rule, count(*) FROM clean_{file} WHERE rule IS NOT NULL GROUP BY rule"
        )


def _load_reference(con):
    for name in ("labs", "unit_rules", "ingredients"):
        with open(REFERENCE_DIR / f"{name}.csv", newline="", encoding="utf-8") as f:
            header, *rows = csv.reader(f)
        con.execute(f"CREATE TABLE ref_{name} ({', '.join(f'{c} VARCHAR' for c in header)})")
        con.executemany(f"INSERT INTO ref_{name} VALUES ({', '.join('?' * len(header))})", rows)


def _mark_repeats(con, file, columns):
    """Among good rows that match on every column, keep the first."""
    con.execute(
        f"""
        UPDATE clean_{file} SET rule = 'duplicate_row' WHERE row_no IN (
            SELECT row_no FROM clean_{file} WHERE rule IS NULL
            QUALIFY row_number() OVER (PARTITION BY {columns} ORDER BY row_no) > 1)
        """
    )


def patients(con, log):
    con.execute(
        """
        CREATE TABLE clean_patients AS
        WITH typed AS (
            SELECT row_no, lower(tidy("ID")) AS patient,
                   tidy(BIRTHDATE) AS birth_text, iso_date(birth_text) AS birth,
                   tidy(DEATHDATE) AS death_text, iso_date(death_text) AS death,
                   CASE upper(tidy(GENDER)) WHEN 'M' THEN 'M' WHEN 'F' THEN 'F' END AS sex,
                   lower(tidy(RACE)) AS race, lower(tidy(ETHNICITY)) AS ethnicity,
                   hash(*COLUMNS(raw.* EXCLUDE (row_no))) AS whole_row
            FROM raw_patients raw
        ), compared AS (
            SELECT *, count(DISTINCT (birth_text, death_text, sex)) OVER (PARTITION BY patient) AS versions
            FROM typed
        )
        SELECT * EXCLUDE (versions), CASE
            WHEN patient IS NULL THEN 'missing_patient'
            WHEN versions > 1 THEN 'conflicting_patient'
            WHEN row_number() OVER (PARTITION BY patient, whole_row ORDER BY row_no) > 1 THEN 'duplicate_row'
            WHEN row_number() OVER (PARTITION BY patient ORDER BY row_no) > 1 THEN 'duplicate_patient'
        END AS rule
        FROM compared
        """
    )
    bad_death = "rule IS NULL AND death_text IS NOT NULL AND (death IS NULL OR death > current_date)"
    log.add("patients", "invalid_death_date", f"SELECT count(*) FROM clean_patients WHERE {bad_death}")
    con.execute(f"UPDATE clean_patients SET death = NULL WHERE {bad_death}")
    bad_birth = "rule IS NULL AND (birth IS NULL OR birth > current_date OR birth < DATE '1880-01-01' OR birth > death)"
    log.add("patients", "invalid_birth_date", f"SELECT count(*) FROM clean_patients WHERE {bad_birth}")
    con.execute(f"UPDATE clean_patients SET birth = NULL WHERE {bad_birth}")
    log.add("patients", "blank_stop", "SELECT count(*) FROM clean_patients WHERE rule IS NULL AND death_text IS NULL")
    log.add_stopped("patients")
    con.execute("CREATE TABLE known AS SELECT patient, birth, death, sex, race, ethnicity FROM clean_patients WHERE rule IS NULL")


def _log_dates(log, file, date_text, stop=False):
    log.add(file, "timestamp_to_date", f"SELECT count(*) FROM clean_{file} WHERE rule IS NULL AND length({date_text}) > 10")
    log.add(
        file, "soon_after_death",
        f"SELECT count(*) FROM clean_{file} c JOIN known p USING (patient) WHERE rule IS NULL AND c.date > p.death",
    )
    if stop:
        log.add(file, "blank_stop", f"SELECT count(*) FROM clean_{file} WHERE rule IS NULL AND stop_text IS NULL")
        log.add(file, "invalid_stop_date",
                f"SELECT count(*) FROM clean_{file} WHERE rule IS NULL AND stop_text IS NOT NULL AND stop IS NULL")
    log.add(file, "blank_encounter", f"SELECT count(*) FROM clean_{file} WHERE rule IS NULL AND encounter IS NULL")


# A stop date that is unreadable, before the start or in the future is blanked.
STOP = "CASE WHEN iso_date(stop_text) BETWEEN date AND current_date THEN iso_date(stop_text) END AS stop"


def conditions(con, log):
    con.execute(
        f"""
        CREATE TABLE clean_conditions AS
        WITH e AS (
            SELECT row_no, lower(tidy(PATIENT)) AS patient, lower(tidy(ENCOUNTER)) AS encounter,
                   tidy(CODE) AS code, tidy(DESCRIPTION) AS label,
                   tidy("START") AS date_text, iso_date(date_text) AS date, tidy("STOP") AS stop_text, {STOP}
            FROM raw_conditions
        )
        SELECT e.*, CASE {EVENT_CHECKS.replace('{code_pattern}', SNOMED)} END AS rule
        FROM e LEFT JOIN known p ON p.patient = e.patient
        """
    )
    _mark_repeats(con, "conditions", "patient, encounter, code, label, date_text, stop_text")
    _log_dates(log, "conditions", "date_text", stop=True)
    log.add_stopped("conditions")


def medications(con, log):
    con.execute(
        f"""
        CREATE TABLE clean_medications AS
        WITH e AS (
            SELECT row_no, lower(tidy(PATIENT)) AS patient, lower(tidy(ENCOUNTER)) AS encounter,
                   lower(tidy(PAYER)) AS payer, tidy(CODE) AS code, tidy(DESCRIPTION) AS label,
                   tidy("START") AS date_text, iso_date(date_text) AS date, tidy("STOP") AS stop_text, {STOP},
                   try_cast(tidy(DISPENSES) AS INTEGER) AS dispenses,
                   hash(tidy(BASE_COST), tidy(PAYER_COVERAGE), tidy(TOTALCOST), tidy(DISPENSES), tidy(REASONCODE)) AS billing
            FROM raw_medications
        )
        SELECT e.*, CASE {EVENT_CHECKS.replace('{code_pattern}', RXNORM)} END AS rule
        FROM e LEFT JOIN known p ON p.patient = e.patient
        """
    )
    # Two fills on one day with different costs are two prescriptions, so the
    # billing fields are part of the comparison.
    _mark_repeats(con, "medications", "patient, encounter, payer, code, label, date_text, stop_text, billing")
    _log_dates(log, "medications", "date_text", stop=True)

    log.add(
        "medications", "drug_name_filled",
        """SELECT count(*) FROM clean_medications WHERE rule IS NULL AND label IS NULL
           AND code IN (SELECT code FROM clean_medications WHERE label IS NOT NULL)""",
    )
    con.execute(
        """
        UPDATE clean_medications m SET label = known_name.label
        FROM (SELECT code, mode(label) AS label FROM clean_medications WHERE rule IS NULL GROUP BY code) known_name
        WHERE m.label IS NULL AND m.code = known_name.code
        """
    )
    names = [label for (label,) in con.execute("SELECT DISTINCT label FROM clean_medications WHERE label IS NOT NULL").fetchall()]
    con.execute("CREATE TABLE drug_names (label VARCHAR, ingredients VARCHAR[])")
    if names:
        con.executemany("INSERT INTO drug_names VALUES (?, ?)", [(n, drugs.ingredients(n)) for n in names])
    log.add("medications", "drug_name_unknown", "SELECT count(*) FROM clean_medications WHERE rule IS NULL AND label IS NULL")
    log.add_stopped("medications")


def observations(con, log):
    # The standard unit comes from reference/labs.csv. A test that is not
    # listed there uses its most common unit in this data.
    con.execute(
        """
        CREATE TABLE standard_units AS
        SELECT code, unit, try_cast(low AS DOUBLE) AS low, try_cast(high AS DOUBLE) AS high FROM ref_labs
        UNION ALL
        SELECT tidy(CODE) AS code, mode(tidy(UNITS)) AS unit, NULL, NULL FROM raw_observations
        WHERE lower(tidy("TYPE")) = 'numeric' AND tidy(CODE) NOT IN (SELECT code FROM ref_labs) GROUP BY 1
        """
    )
    con.execute(
        f"""
        CREATE TABLE clean_observations AS
        WITH e AS (
            SELECT row_no, lower(tidy(PATIENT)) AS patient, lower(tidy(ENCOUNTER)) AS encounter,
                   tidy(CODE) AS code, tidy(DESCRIPTION) AS label, tidy(DATE) AS date_text, iso_date(date_text) AS date,
                   tidy(VALUE) AS value, tidy(UNITS) AS unit_text,
                   -- A listed lab is numeric whatever the TYPE column claims.
                   lower(tidy("TYPE")) IS NOT DISTINCT FROM 'numeric' OR tidy(CODE) IN (SELECT code FROM ref_labs) AS numeric,
                   CASE WHEN isfinite(try_cast(tidy(VALUE) AS DOUBLE)) THEN try_cast(tidy(VALUE) AS DOUBLE) END AS number
            FROM raw_observations
        ), converted AS (
            SELECT e.*, s.unit, s.low, s.high, r.kind,
                   CASE WHEN lower(e.unit_text) = lower(s.unit) THEN e.number
                        ELSE round(e.number * r.factor::DOUBLE + r.plus::DOUBLE, 4) END AS standard,
                   round(e.number * fix.factor::DOUBLE, 4) AS relabelled
            FROM e
            LEFT JOIN standard_units s ON e.numeric AND s.code = e.code
            LEFT JOIN ref_unit_rules r ON r.kind IN ('alias', 'convert') AND r.code IN ('*', e.code)
                  AND lower(r.from_unit) = lower(e.unit_text) AND lower(r.to_unit) = lower(s.unit)
                  AND lower(e.unit_text) <> lower(s.unit)
            LEFT JOIN ref_unit_rules fix ON fix.kind = 'mislabel' AND fix.code = e.code
                  AND lower(fix.from_unit) = lower(e.unit_text)
        ), checked AS (
            SELECT *, standard BETWEEN coalesce(low, -1e300) AND coalesce(high, 1e300) AS plausible,
                   relabelled BETWEEN low AND high AS label_error
            FROM converted
        )
        SELECT e.* EXCLUDE (number, standard, relabelled, low, high, kind, plausible, label_error),
            CASE WHEN plausible THEN standard WHEN label_error THEN relabelled END AS result,
            CASE WHEN plausible THEN CASE kind WHEN 'alias' THEN 'unit_renamed' WHEN 'convert' THEN 'unit_converted' END
                 WHEN label_error THEN 'unit_label_corrected' END AS unit_change,
            CASE {EVENT_CHECKS.replace('{code_pattern}', LOINC)}
                WHEN value IS NULL THEN 'missing_value'
                WHEN numeric AND number IS NULL THEN 'not_a_number'
                WHEN numeric AND unit_text IS NULL AND unit IS NOT NULL THEN 'unit_missing'
                WHEN numeric AND unit IS NOT NULL AND standard IS NULL THEN 'unit_unknown'
                WHEN numeric AND unit IS NOT NULL AND NOT plausible AND NOT coalesce(label_error, false) THEN 'value_implausible'
            END AS rule
        FROM checked e LEFT JOIN known p ON p.patient = e.patient
        """
    )
    _mark_repeats(con, "observations", "patient, encounter, code, label, date_text, value, unit_text, numeric")
    _log_dates(log, "observations", "date_text")
    for change in ("unit_renamed", "unit_converted", "unit_label_corrected"):
        log.add("observations", change,
                f"SELECT count(*) FROM clean_observations WHERE rule IS NULL AND unit_change = '{change}'")
    log.add(
        "observations", "same_time_conflict",
        """SELECT sum(n) FROM (SELECT count(*) AS n FROM clean_observations WHERE rule IS NULL AND numeric
           GROUP BY patient, code, date_text HAVING count(DISTINCT result) > 1)""",
    )
    log.add_stopped("observations")


def run(con):
    con.execute(MACROS)
    _load_reference(con)
    log = RuleLog(con)
    con.execute("INSERT INTO rule_log SELECT file, 'malformed_row', count(*) FROM bad_csv GROUP BY file")
    patients(con, log)
    conditions(con, log)
    medications(con, log)
    observations(con, log)
    return log
