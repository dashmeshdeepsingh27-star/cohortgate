"""The only way to get a number out of the research dataset.

Two checks run before any count is released:

1. Small count. Fewer than 10 patients is refused.
2. Difference. Someone can ask for a group, then for the same group minus one
   condition, and subtract. If a new group sits inside an earlier one (or the
   other way round) and they differ by 1 to 9 patients, the new count is
   refused.

Both refusals read the same. A different message for each would itself tell
the asker something about the people in the gap.
"""

import json
import sqlite3
import threading
from pathlib import Path

import duckdb

from .config import MIN_COUNT
from .pipeline import DATASET
from .questions import to_sql

LEDGER = "query_ledger.sqlite"
REFUSAL = (
    f"Refused. This count, by itself or subtracted from an earlier answer, could describe fewer than {MIN_COUNT} "
    "patients. Try a broader question, and check codes and drug names against the catalogue."
)


class Gate:
    def __init__(self, output, ledger=None):
        path = Path(output) / DATASET
        if not path.is_file():
            raise FileNotFoundError(f"No dataset in {output}. Run the pipeline first.")
        self.db = duckdb.connect(str(path), read_only=True)
        self.lock = threading.Lock()  # two questions at once must not both miss each other
        # Each group of patients is stored as one big integer, one bit per
        # patient, which makes "is A inside B" a single operation.
        self.bit = {pid: 1 << n for n, (pid,) in enumerate(
            self.db.execute("SELECT patient_id FROM patients ORDER BY patient_id").fetchall())}
        self.everyone = (1 << len(self.bit)) - 1
        self.ledger = sqlite3.connect(ledger or str(Path(output) / LEDGER), check_same_thread=False)
        self._open_ledger()

    def _open_ledger(self):
        """Keep earlier answers across restarts, unless the dataset has changed."""
        dataset = self.db.execute("SELECT dataset_id FROM about").fetchone()[0]
        with self.ledger as db:
            db.execute("CREATE TABLE IF NOT EXISTS answers (dataset TEXT, question TEXT, outcome TEXT, members TEXT)")
            db.execute("DELETE FROM answers WHERE dataset <> ?", [dataset])
        self.dataset = dataset
        self.answered = {int(m, 16) for (m,) in self.ledger.execute("SELECT members FROM answers WHERE outcome = 'answered'")}

    def close(self):
        self.db.close()
        self.ledger.close()

    def reset(self):
        """For the data owner only: forget earlier answers."""
        with self.lock, self.ledger as db:
            db.execute("DELETE FROM answers")
            self.answered.clear()

    def _reveals_few(self, group):
        """Would subtracting this count from an earlier one isolate 1 to 9 patients?"""
        for earlier in self.answered | {self.everyone}:
            nested = group & earlier in (group, earlier)
            if nested and 0 < (group ^ earlier).bit_count() < MIN_COUNT:
                return True
        return False

    def count(self, question):
        sql, params = to_sql(question)
        with self.lock:
            group = sum(self.bit[pid] for (pid,) in self.db.execute(sql, params).fetchall())
            size = group.bit_count()
            if size < MIN_COUNT:
                outcome = "small_count"
            elif self._reveals_few(group):
                outcome = "difference"
            else:
                outcome = "answered"
                self.answered.add(group)
            # The reason goes to the data owner's ledger, never to the asker.
            with self.ledger as db:
                db.execute("INSERT INTO answers VALUES (?, ?, ?, ?)",
                           [self.dataset, question.model_dump_json(exclude_none=True), outcome,
                            f"{group:x}" if outcome == "answered" else ""])
        if outcome == "answered":
            return {"status": "answered", "patients": size}
        return {"status": "refused", "message": REFUSAL}

    def history(self):
        """For the data owner: what was asked and what happened."""
        return [{"question": json.loads(q), "outcome": o}
                for q, o in self.ledger.execute("SELECT question, outcome FROM answers ORDER BY rowid")]

    def catalogue(self):
        with self.lock:
            rows = self.db.execute("SELECT kind, code, label, unit, about_patients FROM catalogue").fetchall()
        return [dict(zip(("kind", "code", "label", "unit", "about_patients"), r)) for r in rows]
