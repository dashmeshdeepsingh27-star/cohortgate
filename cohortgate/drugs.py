"""Turn a prescription description into generic ingredient names.

'24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet'
becomes ['metformin'].
"""

import csv
import re

from .config import REFERENCE_DIR

STRENGTH = re.compile(
    r"\b\d[\d.,]*\s*(?:mg|mcg|ug|g|ml|unt|meq|actuat|hr|day|%)(?:/(?:\d*\s*)(?:ml|mg|actuat|hr))?(?![a-z])"
)
FORM = re.compile(
    r"\b(?:extended release|delayed release|abuse-deterrent|metered dose inhaler|dry powder inhaler|"
    r"intrauterine system|transdermal system|transdermal patch|drug implant|vaginal ring|prefilled syringe|"
    r"pen injector|auto-injector|injectable solution|injectable suspension|mucosal spray|topical cream|"
    r"inhalant solution|inhalation solution|(?:oral|chewable) (?:tablet|capsule|solution|suspension)|"
    r"injection|tablet|capsule|pack)\b"
)
# Salts and source words that do not change which drug it is.
QUALIFIER = re.compile(
    r"\s+(?:hydrochloride|hydrocholoride|hydrobromide|bromide|sodium|potassium|calcium|maleate|propionate|"
    r"sulfate|acetate|bitartrate|succinate|valerate|monohydrate|macrocrystals|modified|porcine|isophane)$"
)
# Here the "salt" is the drug.
WHOLE_NAMES = {"sodium chloride", "calcium carbonate", "ferrous sulfate", "potassium chloride", "magnesium sulfate"}
SAME_DRUG = {"regular insulin human": "insulin human"}


def _read(name):
    with open(REFERENCE_DIR / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# Longest first, so 'ortho tri-cyclen' is tried before any shorter brand.
BRANDS = sorted(((r["brand"], r["generic"].split(" / ")) for r in _read("brands.csv")), key=lambda b: -len(b[0]))


def ingredients(description):
    """Sorted generic ingredients, or an empty list if nothing is left."""
    text = " ".join((description or "").lower().split())
    for brand, generic in BRANDS:
        if re.match(rf"{re.escape(brand)}\b", text):
            return sorted(generic)
    text = re.sub(r"\[.*?\]|\(.*?\)", " ", text)  # '[Humulin]' repeats what the ingredients already say
    text = re.sub(r"\bnda\d+\b", " ", text)
    text = FORM.sub(" ", STRENGTH.sub(" ", text))

    found = set()
    for part in text.split("/"):
        name = " ".join(part.split()).strip(" -,")
        while name not in WHOLE_NAMES and QUALIFIER.search(name):
            name = QUALIFIER.sub("", name)
        if name:
            found.add(SAME_DRUG.get(name, name))
    return sorted(found)
