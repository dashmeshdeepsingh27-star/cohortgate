"""Step 3. Build the research dataset: made-up IDs, shifted dates, no free identifiers.

The output is built column by column from a fixed list. Names, addresses,
places, coordinates and costs are never selected, so they cannot leak by being
forgotten.
"""

import csv
import hashlib
import hmac
import os
import re
import secrets
from pathlib import Path

from .config import MAX_AGE, MAX_SHIFT_DAYS, MAX_TEXT_RESULT, MIN_COUNT

RARE = "[withheld: seen in too few patients]"


class PrivacyError(Exception):
    """The finished dataset failed the leak check and was not published."""


# --- Secret key and what is derived from it ---------------------------------

def load_key(path):
    """Read the secret key, creating it on first use. Same key, same made-up IDs."""
    path = Path(path)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_hex(32))
    key = bytes.fromhex(path.read_text().strip())
    if len(key) < 32:
        raise PrivacyError("The key file is too short to be safe.")
    return key


def made_up_id(key, kind, value):
    """HMAC rather than a plain hash: without the key, nobody can hash every
    possible SSN and look for a match."""
    digest = hmac.new(key, f"{kind}\x1f{value}".encode(), hashlib.sha256).hexdigest()
    return f"{kind}_{digest[:20]}"


def shift_days(key, patient):
    """This patient's secret date shift: 1 to MAX_SHIFT_DAYS, forward or back."""
    number = int.from_bytes(hmac.new(key, f"shift\x1f{patient}".encode(), hashlib.sha256).digest()[:8], "big")
    days = number % (2 * MAX_SHIFT_DAYS) - MAX_SHIFT_DAYS
    return days if days < 0 else days + 1


def _map_ids(con, key, table, kind, sql, scratch):
    """Create table(raw, id) for every distinct value the query returns."""
    path = Path(scratch) / f"{table}.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        for (value,) in con.execute(sql).fetchall():
            writer.writerow([value, made_up_id(key, kind, value)])
    con.execute(
        f"""CREATE TABLE {table} AS SELECT * FROM read_csv(?, columns = {{'raw': 'VARCHAR', 'id': 'VARCHAR'}},
            auto_detect = false, header = false, delim = ',', quote = '"', escape = '"')""",
        [str(path)],
    )
    path.unlink()


# --- Building the dataset ----------------------------------------------------

def _patients(con, key, shift, scratch):
    rows = [
        (patient, made_up_id(key, "PT", patient), shift_days(key, patient) if shift else 0)
        for (patient,) in con.execute("SELECT patient FROM known").fetchall()
    ]
    con.execute("CREATE TABLE people (patient VARCHAR, patient_id VARCHAR, days INTEGER)")
    if rows:
        con.executemany("INSERT INTO people VALUES (?, ?, ?)", rows)

    # Small groups are merged into 'other'. If 'other' is still small, it is blank.
    for column in ("race", "ethnicity"):
        con.execute(
            f"""
            CREATE TABLE group_{column} AS
            WITH sizes AS (SELECT {column} AS raw, count(*) AS n FROM known WHERE {column} IS NOT NULL GROUP BY 1),
            merged AS (SELECT raw, n, CASE WHEN n < {MIN_COUNT} THEN 'other' ELSE raw END AS shown FROM sizes)
            SELECT raw, CASE WHEN sum(n) OVER (PARTITION BY shown) >= {MIN_COUNT} THEN shown END AS shown FROM merged
            """
        )
    con.execute(
        """
        CREATE TABLE out.patients AS
        SELECT m.patient_id, k.sex, r.shown AS race, e.shown AS ethnicity, k.death + m.days AS death_date
        FROM known k JOIN people m USING (patient)
        LEFT JOIN group_race r ON r.raw = k.race LEFT JOIN group_ethnicity e ON e.raw = k.ethnicity
        ORDER BY m.patient_id
        """
    )

    # The brief asks for names, addresses and ID numbers to be replaced, not
    # just dropped. They live in their own table that the query API never opens.
    fields = {
        "name_id": ("NM", "concat_ws('|', tidy(FIRST), tidy(LAST), tidy(MAIDEN))"),
        "address_id": ("AD", "concat_ws('|', tidy(ADDRESS), tidy(CITY), tidy(STATE), tidy(ZIP))"),
        "ssn_id": ("SS", "tidy(SSN)"),
        "licence_id": ("DL", "tidy(DRIVERS)"),
        "passport_id": ("PP", "tidy(PASSPORT)"),
    }
    columns, joins = [], []
    for name, (kind, expression) in fields.items():
        _map_ids(con, key, f"map_{name}", kind,
                 f"SELECT DISTINCT {expression} AS v FROM raw_patients WHERE coalesce(v, '') <> ''", scratch)
        columns.append(f"{name}.id AS {name}")
        joins.append(f"LEFT JOIN map_{name} {name} ON {name}.raw = {expression}")
    con.execute(
        f"""
        CREATE TABLE out.made_up_identities AS
        SELECT m.patient_id, {', '.join(columns)}
        FROM raw_patients raw JOIN clean_patients c ON c.row_no = raw.row_no AND c.rule IS NULL
        JOIN people m ON m.patient = c.patient {' '.join(joins)}
        ORDER BY m.patient_id
        """
    )


def _text_results(con, log):
    """Decide which text results may be shown. Everything else becomes NULL."""
    con.execute(
        f"""
        CREATE TABLE shown_text AS
        WITH texts AS (
            SELECT o.row_no, o.patient, o.code, o.value,
                   length(o.value) > {MAX_TEXT_RESULT} AS payload,
                   length(o.value) <= {MAX_TEXT_RESULT} AND EXISTS (
                       SELECT 1 FROM own_details d WHERE d.patient = o.patient AND contains(lower(o.value), d.detail)
                   ) AS own
            FROM clean_observations o WHERE o.rule IS NULL AND NOT o.numeric
        )
        SELECT *, NOT payload AND NOT own AND count(DISTINCT CASE WHEN NOT payload AND NOT own THEN patient END)
                      OVER (PARTITION BY code, value) < {MIN_COUNT} AS rare
        FROM texts
        """
    )
    for flag, rule in (("payload", "payload_withheld"), ("own", "own_details_withheld"), ("rare", "rare_text_withheld")):
        log.add("observations", rule, f"SELECT count(*) FROM shown_text WHERE {flag}")


def _drug_names(con, log):
    """Known ingredients are always fine to show. Anything else needs 10 patients."""
    con.execute(
        f"""
        CREATE TABLE shown_drugs AS
        WITH pieces AS (
            SELECT label, unnest(ingredients) AS ingredient FROM drug_names
        ), support AS (
            SELECT ingredient, count(DISTINCT m.patient) AS n
            FROM pieces p JOIN clean_medications m ON m.label = p.label AND m.rule IS NULL GROUP BY 1
        )
        SELECT label, list(ingredient ORDER BY ingredient) AS ingredients
        FROM pieces JOIN support USING (ingredient)
        WHERE n >= {MIN_COUNT} OR ingredient IN (SELECT ingredient FROM ref_ingredients)
        GROUP BY label
        """
    )
    log.add("medications", "rare_text_withheld",
            """SELECT count(*) FROM clean_medications m LEFT JOIN shown_drugs s USING (label)
               WHERE rule IS NULL AND label IS NOT NULL AND s.label IS NULL""")


def _clinical_tables(con, key, scratch):
    _map_ids(con, key, "map_encounter", "EN",
             " UNION ".join(f"SELECT encounter FROM clean_{f} WHERE rule IS NULL AND encounter IS NOT NULL"
                            for f in ("conditions", "medications", "observations")), scratch)
    _map_ids(con, key, "map_payer", "PY",
             "SELECT DISTINCT payer FROM clean_medications WHERE rule IS NULL AND payer IS NOT NULL", scratch)

    # Age is worked out from the true dates before they move, because leap
    # years mean a shifted birthday can fall on the other side of an 18th.
    # Rows are sorted by made-up ID so their order says nothing about the source.
    # An unknown birth date must give an unknown age: least(NULL, 90) is 90 in
    # DuckDB, which would quietly turn such patients into adults.
    age = f"CASE WHEN k.birth IS NOT NULL THEN least(age_on(k.birth, c.date), {MAX_AGE}) END"
    common = f"m.patient_id, enc.id AS encounter_id, c.code, c.date + m.days AS date, {age} AS age"
    joins = """JOIN people m ON m.patient = c.patient JOIN known k ON k.patient = c.patient
               LEFT JOIN map_encounter enc ON enc.raw = c.encounter"""
    order = "WHERE c.rule IS NULL ORDER BY m.patient_id, c.date, c.code"
    con.execute(f"CREATE TABLE out.diagnoses AS SELECT {common}, c.stop + m.days AS stop_date FROM clean_conditions c {joins} {order}")
    con.execute(
        f"""
        CREATE TABLE out.prescriptions AS
        SELECT {common}, c.stop + m.days AS stop_date, coalesce(d.ingredients, []) AS ingredients,
               array_to_string(d.ingredients, ' / ') AS drug, c.dispenses, pay.id AS payer_id
        FROM clean_medications c {joins}
        LEFT JOIN shown_drugs d ON d.label = c.label LEFT JOIN map_payer pay ON pay.raw = c.payer {order}
        """
    )
    con.execute(
        f"""
        CREATE TABLE out.results AS
        SELECT {common}, c.result AS value, CASE WHEN c.numeric THEN c.unit END AS unit,
               CASE WHEN NOT (t.payload OR t.own OR t.rare) THEN t.value END AS text_value
        FROM clean_observations c {joins} LEFT JOIN shown_text t ON t.row_no = c.row_no {order}
        """
    )


def _catalogue(con):
    """What can be asked about. Codes held by fewer than 10 patients are not
    listed, and counts are rounded so the list cannot be used for subtraction."""
    con.execute(
        f"""
        CREATE TABLE out.catalogue AS
        WITH uses AS (
            SELECT 'diagnosis' AS kind, code, label, NULL AS unit, patient FROM clean_conditions WHERE rule IS NULL
            UNION ALL SELECT 'lab', code, label, CASE WHEN numeric THEN unit END, patient FROM clean_observations WHERE rule IS NULL
            UNION ALL SELECT 'drug', i, i, NULL, patient FROM (
                SELECT unnest(s.ingredients) AS i, patient FROM clean_medications JOIN shown_drugs s USING (label) WHERE rule IS NULL)
        ), labels AS (
            SELECT kind, code, label, row_number() OVER (PARTITION BY kind, code ORDER BY count(*) DESC, label) AS place
            FROM uses GROUP BY kind, code, label HAVING count(DISTINCT patient) >= {MIN_COUNT}
        )
        SELECT kind, code, coalesce(l.label, code) AS label, max(unit) AS unit,
               CAST(round(count(DISTINCT patient), -1) AS INTEGER) AS about_patients
        FROM uses u LEFT JOIN (SELECT * FROM labels WHERE place = 1) l USING (kind, code)
        GROUP BY kind, code, l.label HAVING count(DISTINCT patient) >= {MIN_COUNT}
        ORDER BY kind, about_patients DESC, code
        """
    )


def build(con, log, key, shift, scratch):
    """Fill the attached database `out`."""
    con.execute(
        """
        CREATE TABLE own_details AS
        SELECT DISTINCT patient, lower(detail) AS detail FROM (
            SELECT lower(tidy("ID")) AS patient,
                   unnest([tidy("ID"), tidy(FIRST), tidy(LAST), tidy(MAIDEN), tidy(SSN), tidy(DRIVERS), tidy(PASSPORT), tidy(ADDRESS)]) AS detail
            FROM raw_patients)
        WHERE length(detail) >= 3
        """
    )
    _patients(con, key, shift, scratch)
    _text_results(con, log)
    _drug_names(con, log)
    _clinical_tables(con, key, scratch)
    _catalogue(con)
    log.add("patients", "rare_text_withheld",
            """SELECT count(*) FROM known k LEFT JOIN group_race r ON r.raw = k.race LEFT JOIN group_ethnicity e ON e.raw = k.ethnicity
               WHERE k.race IS DISTINCT FROM r.shown OR k.ethnicity IS DISTINCT FROM e.shown""")


# --- Checking the finished work -----------------------------------------------

def _words(text):
    return re.findall(r"[\w-]+", text.lower())


def check_for_leaks(con, report_files):
    """Look for every raw identifier in everything we are about to publish.

    This does not trust the code above. It reads the finished tables and files
    and compares them with the source identifiers.
    """
    # IDs and addresses may not appear anywhere.
    secrets_found = {
        str(v).lower()
        for (v,) in con.execute(
            """
            SELECT DISTINCT unnest([tidy("ID"), tidy(SSN), tidy(DRIVERS), tidy(PASSPORT), tidy(ADDRESS)]) FROM raw_patients
            UNION SELECT DISTINCT encounter FROM clean_conditions UNION SELECT DISTINCT encounter FROM clean_medications
            UNION SELECT DISTINCT encounter FROM clean_observations UNION SELECT DISTINCT payer FROM clean_medications
            """
        ).fetchall()
        if v and len(str(v)) >= 5
    }
    names = {
        str(v).lower()
        for (v,) in con.execute("SELECT DISTINCT unnest([tidy(FIRST), tidy(LAST), tidy(MAIDEN)]) FROM raw_patients").fetchall()
        if v and len(str(v)) >= 3
    }
    # Clinical words shared by 10 or more patients are not personal, even if
    # someone's surname happens to be 'Graves' or 'Rose'.
    shared = {w for (label,) in con.execute("SELECT label FROM out.catalogue").fetchall() for w in _words(label)}
    shared |= {w for (text,) in con.execute("SELECT DISTINCT text_value FROM out.results WHERE text_value IS NOT NULL").fetchall()
               for w in _words(text)}
    shared |= {w for (name,) in con.execute("SELECT ingredient FROM ref_ingredients").fetchall() for w in _words(name)}
    names -= shared

    looked_for = secrets_found | names
    places = []
    columns = con.execute(
        "SELECT table_name, column_name FROM duckdb_columns() WHERE database_name = 'out' AND data_type = 'VARCHAR'"
    ).fetchall()
    for table, column in columns:
        for (value,) in con.execute(f'SELECT DISTINCT "{column}" FROM out."{table}" WHERE "{column}" IS NOT NULL').fetchall():
            if value.lower() in secrets_found or not looked_for.isdisjoint(_words(value)):
                places.append(f"{table}.{column}")
                break
    for path in report_files:
        # Reports are fixed wording and numbers, so names are not looked up in
        # their prose: 'Young' or 'Day' would be a false alarm.
        words = set(_words(Path(path).read_text(encoding="utf-8")))
        if not secrets_found.isdisjoint(words):
            places.append(Path(path).name)
    if places:
        raise PrivacyError("Leak check failed. Nothing was published. Found source identifiers in: " + ", ".join(places))
    return len(columns), len(looked_for)
