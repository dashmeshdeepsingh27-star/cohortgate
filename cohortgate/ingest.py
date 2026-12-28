"""Step 1. Load the four CSV files, as text, into one temporary database.

Nothing is interpreted here. Every line of the source is either loaded with
its row number or recorded as unreadable.

Each line is checked on its own before the database sees it. CSV readers treat
an unclosed quote as "keep reading", so one bad quote can swallow the good rows
after it without a word. Checking line by line limits the damage to that line.
The cost is that a quoted value may not contain a line break.
"""

import csv
import hashlib
from pathlib import Path

from .config import REQUIRED_COLUMNS


class InputError(Exception):
    """The folder cannot be processed at all. The message is safe to show."""


def _header(path):
    # Only the first line is decoded here, so a damaged row further down is
    # rejected as a row and does not stop the whole run.
    try:
        with open(path, "rb") as f:
            header = next(csv.reader([f.readline().decode("utf-8-sig").rstrip("\r\n")]), None)
    except UnicodeDecodeError:
        raise InputError(f"{path.name} is not UTF-8 text.") from None
    if not header:
        raise InputError(f"{path.name} is empty.")
    names = [h.strip().upper() for h in header]
    if len(set(names)) != len(names):
        raise InputError(f"{path.name} has two columns with the same name.")
    return names


def check_folder(folder):
    """Fail early, before any work, if a file or a needed column is missing."""
    headers = {}
    for name, needed in REQUIRED_COLUMNS.items():
        path = Path(folder) / f"{name}.csv"
        if not path.is_file():
            raise InputError(f"{path.name} was not found in {folder}.")
        headers[name] = _header(path)
        missing = [c for c in needed if c.upper() not in headers[name]]
        if missing:
            raise InputError(f"{path.name} is missing the column(s): {', '.join(missing)}.")
    return headers


def _parse(line, width):
    """The line as clean CSV text, or None if it is not a valid row."""
    try:
        text = line.decode("utf-8").rstrip("\r\n")
    except UnicodeDecodeError:
        return None
    if "\x00" in text or "\r" in text:
        return None
    if '"' not in text:  # nearly every line, so keep it quick
        return text if text.count(",") == width - 1 else None
    try:
        rows = list(csv.reader([text], strict=True))
    except csv.Error:
        return None
    if len(rows) != 1 or len(rows[0]) != width:
        return None
    # Write it back with every quote in its place.
    return ",".join('"' + value.replace('"', '""') + '"' for value in rows[0])


def _split_good_and_bad(source, target, width):
    """Copy good lines to target with their row number in front. Returns
    (number of rows, row numbers of bad lines). The header is row 0."""
    bad, number = [], 0
    with open(source, "rb") as lines, open(target, "w", encoding="utf-8", newline="") as out:
        next(lines)
        for number, line in enumerate(lines, start=1):
            row = _parse(line, width)
            if row is None:
                bad.append(number)
            else:
                out.write(f"{number},{row}\n")
    return number, bad


def load(con, folder, scratch):
    """Create raw_<file> tables and bad_csv(file, row_no). Returns rows read per file."""
    headers = check_folder(folder)
    con.execute("CREATE TABLE bad_csv (file VARCHAR, row_no BIGINT)")
    rows_in = {}
    for name, columns in headers.items():
        checked = Path(scratch) / f"{name}.checked.csv"
        rows_in[name], bad = _split_good_and_bad(Path(folder) / f"{name}.csv", checked, len(columns))
        if bad:
            con.execute("INSERT INTO bad_csv SELECT ?, unnest(?::BIGINT[])", [name, bad])
        types = ", ".join(["'row_no': 'BIGINT'"] + ["'{}': 'VARCHAR'".format(c.replace("'", "''")) for c in columns])
        wanted = ", ".join(f'"{c.upper()}"' for c in REQUIRED_COLUMNS[name])
        # The format is stated, not guessed, so a small or odd file is read
        # the same way as a big one.
        con.execute(
            f"""CREATE TABLE raw_{name} AS SELECT row_no, {wanted}
                FROM read_csv(?, columns = {{{types}}}, auto_detect = false, header = false,
                              delim = ',', quote = '"', escape = '"')""",
            [str(checked)],
        )
        checked.unlink()
        loaded = con.execute(f"SELECT count(*) FROM raw_{name}").fetchone()[0]
        if loaded + len(bad) != rows_in[name]:
            raise RuntimeError(f"{name}.csv has {rows_in[name]} rows but {loaded} were loaded and {len(bad)} rejected")
    return rows_in


def fingerprint(folder):
    """A hash of the input files, used to tell whether a rebuild used the same data."""
    digest = hashlib.sha256()
    for name in REQUIRED_COLUMNS:
        with open(Path(folder) / f"{name}.csv", "rb") as f:
            digest.update(hashlib.file_digest(f, "sha256").digest())
    return digest.hexdigest()
