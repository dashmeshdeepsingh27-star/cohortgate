"""Every data rule in one table: what we do, and why.

The pipeline refers to rules by id. The quality report prints this table with
the number of rows each rule touched, so the explanation cannot drift from
the behaviour.

Actions:
  rejected  the row is wrong or unusable and is left out
  removed   the row is a repeat of one we kept
  changed   the row is kept and one field is corrected or blanked
  noted     the row is kept as it is, and we count it so nobody is surprised
"""

from typing import NamedTuple


class Rule(NamedTuple):
    action: str
    what: str
    why: str


RULES = {
    # Reading the files
    "malformed_row": Rule("rejected", "Row cannot be read as CSV or has the wrong number of columns",
                          "A shifted column would put values under the wrong heading."),
    # Links to patients
    "missing_patient": Rule("rejected", "No patient ID", "The row cannot belong to anyone."),
    "unknown_patient": Rule("rejected", "Patient ID is not in patients.csv",
                            "Without a known patient there is no age or history to check against."),
    "conflicting_patient": Rule("rejected", "Same patient ID with different birth date, death date or sex",
                                "We cannot tell which is true, so we trust neither."),
    "duplicate_patient": Rule("removed", "Repeated patient ID with the same birth date, death date and sex",
                              "Keep the first; the clinical facts agree."),
    # Dates
    "missing_date": Rule("rejected", "No start or test date", "Every question depends on the order of events."),
    "invalid_date": Rule("rejected", "Date does not exist or is not YYYY-MM-DD, with or without a time",
                         "03/04/2015 could be March or April, so we do not guess."),
    "before_birth": Rule("rejected", "Dated before the patient was born", "Impossible."),
    "future_date": Rule("rejected", "Dated after today", "It cannot have happened yet."),
    "long_after_death": Rule("rejected", "Clinical record more than 30 days after death",
                             "Filing delays explain a few days, not months."),
    "soon_after_death": Rule("noted", "Dated after death but within the allowed delay, or a score worked out after death",
                             "Late filing is normal, so the row is kept."),
    "invalid_birth_date": Rule("changed", "Birth date is blank, impossible or after death; age is left unknown",
                               "The patient still counts in questions that do not use age."),
    "invalid_death_date": Rule("changed", "Death date cannot be read; it is blanked",
                               "The rest of the patient's record is still good."),
    "invalid_stop_date": Rule("changed", "Stop date cannot be read or is before the start; it is blanked",
                              "The start is still useful. A blank stop means unknown or ongoing."),
    "timestamp_to_date": Rule("changed", "Full timestamp cut to its calendar date as written",
                              "The brief asks for dates as written, so there is no time zone shift."),
    # Codes and values
    "missing_code": Rule("rejected", "No diagnosis, drug or test code", "We cannot tell what the row records."),
    "invalid_code": Rule("rejected", "Code does not look like SNOMED, RxNorm or LOINC",
                         "Stops junk, or an ID number typed in the wrong column, from being kept as a code."),
    "missing_value": Rule("rejected", "Test has no result", "A test without a result answers nothing."),
    "not_a_number": Rule("rejected", "Numeric test with a result that is not a number", "We do not guess what was meant."),
    # Units
    "unit_missing": Rule("rejected", "Numeric test with no unit", "6.5 % and 6.5 mmol/mol are very different results."),
    "unit_unknown": Rule("rejected", "Unit cannot be turned into the standard unit for this test",
                         "No safe conversion is known."),
    "value_implausible": Rule("rejected", "Result is outside what a body can produce, in the unit given",
                              "Usually a wrong unit or a typing error."),
    "unit_renamed": Rule("changed", "Same unit under another name, such as K/uL and 10*3/uL", "One name per unit."),
    "unit_converted": Rule("changed", "Result converted to the standard unit for the test", "One unit per test."),
    "unit_label_corrected": Rule("changed", "Known labelling error: the number is right for another unit",
                                 "Blood protein of 70 g/dL is impossible and 70 g/L is normal. Only listed cases are corrected."),
    # Repeats
    "duplicate_row": Rule("removed", "Every field matches a row we kept", "The same event was exported twice."),
    "same_time_conflict": Rule("noted", "Same patient, test and time with different results",
                               "Two panels in one visit can do this. We keep both as we cannot tell which is right."),
    # Drugs
    "drug_name_filled": Rule("changed", "Blank drug name filled from other rows with the same RxNorm code",
                             "The code identifies the drug."),
    "drug_name_unknown": Rule("noted", "Drug name is blank and the code appears nowhere else",
                              "The row is kept under its code."),
    # Blank values that carry meaning
    "blank_stop": Rule("noted", "Blank stop or death date", "Means ongoing or alive, so it stays blank."),
    "blank_encounter": Rule("noted", "Blank encounter ID", "Yearly scores are not tied to a visit."),
    # Privacy
    "payload_withheld": Rule("changed", "Long text result (ECG trace or image) withheld",
                             "A heartbeat trace can identify a person and cannot be counted."),
    "own_details_withheld": Rule("changed", "Text result contains the patient's own name, address or ID; withheld",
                                 "People type names into free text."),
    "rare_text_withheld": Rule("changed", "Text result, drug name or group seen in fewer than 10 patients; withheld",
                               "It could single someone out, and a count of it would be refused anyway."),
}
