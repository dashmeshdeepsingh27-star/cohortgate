"""The shape of a question, and how it becomes SQL.

A question describes a group of patients. It has no free text, no SQL and no
way to ask for a list, so the only thing that can come back is a count.
"""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Code = Field(default=None, min_length=1, max_length=30)


class Strict(BaseModel):
    # A misspelt field is an error. Ignoring it would answer a different question.
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Event(Strict):
    """One kind of record: a diagnosis, a drug or a lab result."""

    diagnosis: str | None = Code
    drug: str | None = Field(default=None, min_length=1, max_length=80)
    lab: str | None = Code
    gt: float | None = None
    gte: float | None = None
    lt: float | None = None
    lte: float | None = None
    equals: str | None = Field(default=None, max_length=200, description="For tests with a text result")

    @model_validator(mode="after")
    def one_kind(self):
        if sum(x is not None for x in (self.diagnosis, self.drug, self.lab)) != 1:
            raise ValueError("Give exactly one of diagnosis, drug or lab.")
        limits = (self.gt, self.gte, self.lt, self.lte, self.equals)
        if self.lab is None and any(x is not None for x in limits):
            raise ValueError("Limits such as gt only work with a lab.")
        return self

    def sql(self):
        """The table, and the conditions with their parameters."""
        if self.diagnosis is not None:
            return "diagnoses", ["e.code = ?"], [self.diagnosis.strip()]
        if self.drug is not None:
            return "prescriptions", ["list_contains(e.ingredients, ?)"], [self.drug.strip().lower()]
        where, values = ["e.code = ?"], [self.lab.strip()]
        for column, operator, limit in (
            ("value", ">", self.gt), ("value", ">=", self.gte), ("value", "<", self.lt),
            ("value", "<=", self.lte), ("text_value", "=", self.equals),
        ):
            if limit is not None:
                where.append(f"e.{column} {operator} ?")
                values.append(limit)
        return "results", where, values


class Criterion(Event):
    """An event the patient must have, or must not have."""

    when: Literal["any", "before", "on_or_before", "same_day", "on_or_after", "after"] = "any"
    within_days: int | None = Field(default=None, ge=1, le=36500)
    exclude: bool = False


class AgeRange(Strict):
    min: int | None = Field(default=None, ge=0, le=90)
    max: int | None = Field(default=None, ge=0, le=89, description="Ages 90 and over are one group")


class Question(Strict):
    index: Event | None = Field(default=None, description="The first such event sets day 0 for each patient")
    age_at_index: AgeRange | None = None
    sex: Literal["F", "M"] | None = None
    criteria: list[Criterion] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def index_when_needed(self):
        timed = any(c.when != "any" or c.within_days for c in self.criteria)
        if self.index is None and (timed or self.age_at_index):
            raise ValueError("Age and timing need an index event, such as the first metformin date.")
        if any(c.within_days and c.when in ("any", "same_day") for c in self.criteria):
            raise ValueError("within_days needs a direction: before, on_or_before, on_or_after or after.")
        return self

    @classmethod
    def from_file(cls, path):
        return cls.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))


TIMING = {
    "before": "e.date < i.day0", "on_or_before": "e.date <= i.day0", "same_day": "e.date = i.day0",
    "on_or_after": "e.date >= i.day0", "after": "e.date > i.day0",
}


def to_sql(question):
    """SQL that returns the matching patient IDs. Values are always parameters."""
    params = []
    if question.index:
        table, where, values = question.index.sql()
        params += values
        start = f"""WITH i AS (SELECT e.patient_id, min(e.date) AS day0, arg_min(e.age, e.date) AS age0
                    FROM {table} e WHERE {' AND '.join(where)} GROUP BY e.patient_id)
                    SELECT p.patient_id FROM patients p JOIN i USING (patient_id)"""
    else:
        start = "SELECT p.patient_id FROM patients p"

    tests = []
    if question.sex:
        tests.append("p.sex = ?")
        params.append(question.sex)
    if question.age_at_index:
        for operator, limit in ((">=", question.age_at_index.min), ("<=", question.age_at_index.max)):
            if limit is not None:
                tests.append(f"i.age0 {operator} ?")
                params.append(limit)
    for c in question.criteria:
        table, where, values = c.sql()
        params += values
        if c.when != "any":
            where.append(TIMING[c.when])
        if c.within_days:
            where.append("abs(e.date - i.day0) <= ?")
            params.append(c.within_days)
        tests.append(f"{'NOT ' if c.exclude else ''}EXISTS (SELECT 1 FROM {table} e "
                     f"WHERE e.patient_id = p.patient_id AND {' AND '.join(where)})")
    return start + (f" WHERE {' AND '.join(tests)}" if tests else ""), params
