"""Answer the hackathon question a second way, straight from the source CSVs.

This shares no code with the pipeline: no database, no reference tables, no
shifted dates. If both ways agree, a mistake would have to be made twice.
"""

import csv
from collections import defaultdict
from datetime import date
from pathlib import Path


def _rows(folder, name):
    with open(Path(folder) / f"{name}.csv", newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            if None not in row and None not in row.values():
                yield row


def _day(text):
    try:
        return date.fromisoformat(text.strip()[:10])
    except ValueError:
        return None


def metformin_question(folder):
    today = date.today()
    born = {r["Id"].strip().lower(): _day(r["BIRTHDATE"]) for r in _rows(folder, "patients")}
    diabetes = {r["PATIENT"].strip().lower() for r in _rows(folder, "conditions")
                if r["CODE"].strip() == "44054006" and _day(r["START"])}

    first = {}
    for r in _rows(folder, "medications"):
        if "metformin" in r["DESCRIPTION"].lower():
            who, day = r["PATIENT"].strip().lower(), _day(r["START"])
            if day and born.get(who) and born[who] <= day <= today and day < first.get(who, date.max):
                first[who] = day

    high = defaultdict(set)
    for r in _rows(folder, "observations"):
        if r["CODE"].strip() == "4548-4" and r["UNITS"].strip() == "%":
            day = _day(r["DATE"])
            try:
                value = float(r["VALUE"])
            except ValueError:
                continue
            if day and day <= today and 5.7 < value <= 25:
                high[r["PATIENT"].strip().lower()].add(day)

    total = 0
    for who, start in first.items():
        birthday = born[who]
        adult = (start.year - birthday.year, start.month, start.day) >= (18, birthday.month, birthday.day)
        if who in diabetes and adult and any(day > start for day in high[who]):
            total += 1
    return total
