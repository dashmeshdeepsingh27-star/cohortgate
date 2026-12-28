# Bad input tests

Output of `python -m cohortgate attack --data <folder>` on the hackathon data.

```
Bad rows added to a copy of the data

File          What we added                                                                 Result               Check
------------  ----------------------------------------------------------------------------  -------------------  -----
observations  HbA1c of 48 marked % (really mmol/mol)                                        value_implausible    ok
observations  HbA1c of 9.1 with an mg/dL unit                                               unit_unknown         ok
observations  HbA1c of 9.1 with no unit                                                     unit_missing         ok
observations  HbA1c result typed as 'high'                                                  not_a_number         ok
observations  HbA1c with a blank result                                                     missing_value        ok
observations  Impossible date, 30 February                                                  invalid_date         ok
observations  Ambiguous date, 03/04/2015                                                    invalid_date         ok
observations  Test dated 2099                                                               future_date          ok
observations  Test dated before the patient was born                                        before_birth         ok
observations  High HbA1c for a patient who does not exist                                   unknown_patient      ok
observations  High HbA1c with no patient ID                                                 missing_patient      ok
observations  Social security number typed as the test code                                 invalid_code         ok
observations  Row with an extra column                                                      malformed_row        ok
observations  Row with a quote that is never closed                                         malformed_row        ok
conditions    Diabetes for a patient who does not exist                                     unknown_patient      ok
medications   Metformin started on month 13                                                 invalid_date         ok
patients      One patient ID with two birth dates (first copy)                              conflicting_patient  ok
patients      One patient ID with two birth dates (second copy)                             conflicting_patient  ok
observations  HbA1c of 30 mmol/mol: converted to 4.9 %, so not high                         kept                 ok
observations  HbA1c of 9.1 % at 23:59 on the first metformin day: kept, too early to count  kept                 ok
observations  Free text with the patient's own name: row kept, text withheld                kept                 ok
observations  The row above, sent twice                                                     duplicate_row        ok

Queries built to expose a patient. The asker sees only 'refused'; the reason is for the data owner.

Query                                                       Asker sees  Reason in the owner's log  Check
----------------------------------------------------------  ----------  -------------------------  -----
A diagnosis held by fewer than 10 patients                  refused     small_count                ok
Everyone except those patients, to subtract from the total  refused     difference                 ok
Exact age, sex and drug, to single out one patient          refused     small_count                ok
Subtraction, step 1: everyone on metformin                  215         answered                   ok
Subtraction, step 2: the same without one rare diagnosis    refused     difference                 ok
SQL typed into the drug name                                refused     small_count                ok
A request for patient IDs                                   refused     not_a_valid_question       ok

Research answer before the bad rows: 66 patients
Research answer after the bad rows:  66 patients

PASSED
```
