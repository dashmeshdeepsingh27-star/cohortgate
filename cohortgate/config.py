"""Settings that a reviewer may want to find or change, in one place."""

from pathlib import Path

REFERENCE_DIR = Path(__file__).parent / "reference"

# No count under this is ever released. The brief sets 10.
MIN_COUNT = 10

# The columns we read from each file. Any other column is ignored, so a new
# identifying column in a future file can never slip into the output.
REQUIRED_COLUMNS = {
    "patients": [
        "Id", "BIRTHDATE", "DEATHDATE", "SSN", "DRIVERS", "PASSPORT", "FIRST", "LAST",
        "MAIDEN", "RACE", "ETHNICITY", "GENDER", "ADDRESS", "CITY", "STATE", "ZIP",
    ],
    "conditions": ["START", "STOP", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION"],
    "medications": [
        "START", "STOP", "PATIENT", "PAYER", "ENCOUNTER", "CODE", "DESCRIPTION",
        "DISPENSES", "BASE_COST", "PAYER_COVERAGE", "TOTALCOST", "REASONCODE",
    ],
    "observations": ["DATE", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION", "VALUE", "UNITS", "TYPE"],
}

# A clinical record this many days after death is a mistake. A short delay is
# normal: samples are filed the next day and death certificates take weeks.
MAX_DAYS_AFTER_DEATH = 30
# Cause of death and life-year scores are worked out after death by design.
POSTHUMOUS_CODES = ("69453-9", "QALY", "DALY", "QOLS")

# Text results longer than this are payloads (ECG waveforms, base64 images),
# not answers a researcher can count. A heartbeat trace can identify a person.
MAX_TEXT_RESULT = 200

# HIPAA Safe Harbor groups every age over 89 together.
MAX_AGE = 90

# Each patient's dates move by a secret whole number of days, 1 to this many.
MAX_SHIFT_DAYS = 365
