# Data quality report

## Every row is accounted for

| File | Read | Kept | Rejected | Removed as repeats |
|---|--:|--:|--:|--:|
| patients.csv | 3,539 | 3,539 | 0 | 0 |
| conditions.csv | 35,874 | 35,874 | 0 | 0 |
| medications.csv | 371,210 | 371,210 | 0 | 0 |
| observations.csv | 1,480,409 | 1,479,160 | 0 | 1,249 |

`removed_rows.csv` lists each rejected or removed row by number, with the reason.

## Rows affected by each rule

| File | Rule | Action | Rows | What | Why |
|---|---|---|--:|---|---|
| conditions | `blank_stop` | noted | 22,007 | Blank stop or death date | Means ongoing or alive, so it stays blank. |
| medications | `blank_stop` | noted | 11,819 | Blank stop or death date | Means ongoing or alive, so it stays blank. |
| medications | `invalid_stop_date` | changed | 70 | Stop date cannot be read or is before the start; it is blanked | The start is still useful. A blank stop means unknown or ongoing. |
| medications | `soon_after_death` | noted | 141 | Dated after death but within the allowed delay, or a score worked out after death | Late filing is normal, so the row is kept. |
| medications | `timestamp_to_date` | changed | 371,210 | Full timestamp cut to its calendar date as written | The brief asks for dates as written, so there is no time zone shift. |
| observations | `blank_encounter` | noted | 69,531 | Blank encounter ID | Yearly scores are not tied to a visit. |
| observations | `duplicate_row` | removed | 1,249 | Every field matches a row we kept | The same event was exported twice. |
| observations | `payload_withheld` | changed | 2,144 | Long text result (ECG trace or image) withheld | A heartbeat trace can identify a person and cannot be counted. |
| observations | `rare_text_withheld` | changed | 89 | Text result, drug name or group seen in fewer than 10 patients; withheld | It could single someone out, and a count of it would be refused anyway. |
| observations | `same_time_conflict` | noted | 2,146 | Same patient, test and time with different results | Two panels in one visit can do this. We keep both as we cannot tell which is right. |
| observations | `soon_after_death` | noted | 2,081 | Dated after death but within the allowed delay, or a score worked out after death | Late filing is normal, so the row is kept. |
| observations | `timestamp_to_date` | changed | 1,479,160 | Full timestamp cut to its calendar date as written | The brief asks for dates as written, so there is no time zone shift. |
| observations | `unit_label_corrected` | changed | 25,546 | Known labelling error: the number is right for another unit | Blood protein of 70 g/dL is impossible and 70 g/L is normal. Only listed cases are corrected. |
| observations | `unit_renamed` | changed | 14,690 | Same unit under another name, such as K/uL and 10*3/uL | One name per unit. |
| patients | `blank_stop` | noted | 2,000 | Blank stop or death date | Means ongoing or alive, so it stays blank. |
| patients | `rare_text_withheld` | changed | under 10 | Text result, drug name or group seen in fewer than 10 patients; withheld | It could single someone out, and a count of it would be refused anyway. |

## Rules that found nothing in this data

- `malformed_row` (rejected): Row cannot be read as CSV or has the wrong number of columns. A shifted column would put values under the wrong heading.
- `missing_patient` (rejected): No patient ID. The row cannot belong to anyone.
- `unknown_patient` (rejected): Patient ID is not in patients.csv. Without a known patient there is no age or history to check against.
- `conflicting_patient` (rejected): Same patient ID with different birth date, death date or sex. We cannot tell which is true, so we trust neither.
- `duplicate_patient` (removed): Repeated patient ID with the same birth date, death date and sex. Keep the first; the clinical facts agree.
- `missing_date` (rejected): No start or test date. Every question depends on the order of events.
- `invalid_date` (rejected): Date does not exist or is not YYYY-MM-DD, with or without a time. 03/04/2015 could be March or April, so we do not guess.
- `before_birth` (rejected): Dated before the patient was born. Impossible.
- `future_date` (rejected): Dated after today. It cannot have happened yet.
- `long_after_death` (rejected): Clinical record more than 30 days after death. Filing delays explain a few days, not months.
- `invalid_birth_date` (changed): Birth date is blank, impossible or after death; age is left unknown. The patient still counts in questions that do not use age.
- `invalid_death_date` (changed): Death date cannot be read; it is blanked. The rest of the patient's record is still good.
- `missing_code` (rejected): No diagnosis, drug or test code. We cannot tell what the row records.
- `invalid_code` (rejected): Code does not look like SNOMED, RxNorm or LOINC. Stops junk, or an ID number typed in the wrong column, from being kept as a code.
- `missing_value` (rejected): Test has no result. A test without a result answers nothing.
- `not_a_number` (rejected): Numeric test with a result that is not a number. We do not guess what was meant.
- `unit_missing` (rejected): Numeric test with no unit. 6.5 % and 6.5 mmol/mol are very different results.
- `unit_unknown` (rejected): Unit cannot be turned into the standard unit for this test. No safe conversion is known.
- `value_implausible` (rejected): Result is outside what a body can produce, in the unit given. Usually a wrong unit or a typing error.
- `unit_converted` (changed): Result converted to the standard unit for the test. One unit per test.
- `drug_name_filled` (changed): Blank drug name filled from other rows with the same RxNorm code. The code identifies the drug.
- `drug_name_unknown` (noted): Drug name is blank and the code appears nowhere else. The row is kept under its code.
- `own_details_withheld` (changed): Text result contains the patient's own name, address or ID; withheld. People type names into free text.

## Leak check

Looked for 244,976 source identifiers in 28 text columns and the removed-row list. Found 0.
