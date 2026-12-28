# CohortGate: design, limits and AI log

By Dashmesh · Dumroo Hackathon 2026, Problem 3 · [github.com/dashmeshdeepsingh27-star/cohortgate](https://github.com/dashmeshdeepsingh27-star/cohortgate)

**Answer: 66 patients.** A separate program with no shared code reads the CSV files directly and agrees.

## Design

**Every line is accounted for.** Each source line is loaded or listed with a reason, and the run stops if the totals do not add up. Of 1,891,032 rows, 1,889,783 are kept and 1,249 are removed as exact repeats.

**Units are corrected from evidence.** Globulin is marked g/L, but the values (2 to 3.5) are normal only in g/dL. Most protein results are marked g/dL, but the values (60 to 80) are possible only in g/L. Converting by the label would make 12,773 globulin results ten times too small. Two listed corrections fix 25,546 rows. Any other impossible value is rejected, not guessed.

**Dates are used as written,** cut to the calendar day. Ages are worked out before dates are shifted, because leap years can move an 18th birthday across the line. Shifting (the optional bonus) moves each patient by a secret 1 to 365 days, and the answer stays 66.

**Privacy is an allow-list.** Output columns are chosen one by one, so a new source column cannot leak. IDs are keyed hashes (HMAC). Costs, places and ECG images are left out, as they can identify people. Free text seen in under 10 patients is withheld. Before publishing, a leak check looks for 244,976 source identifiers in the output. One hit stops the release.

**My own feature: a subtraction guard.** The idea came from testing the research question: "above 5.7" and "5.7 or above" are both safe counts, but their difference is only a few people. The gate remembers which patients each answer covered. It refuses a new count if one group sits inside the other and they differ by 1 to 9. Every refusal reads the same, so the wording gives nothing away.

## Several queries that together reveal one person

The guard stops pairs of nested queries, and "everyone except" queries. It does not stop three or more answers combined, such as a total minus several age bands, or people who pool answers from two datasets. For real use, the plan is to add, in order: named accounts with a query budget; fixed age bands and lab cut-offs, so groups cannot be trimmed one person at a time; a small random error on each count, tracked with a differential privacy budget; and a human review of the query log.

## Limits, and what I left out

- 9,908 HbA1c results are under 4%, lower than expected in living patients. I kept them, as they cannot affect a count above 5.7.
- A refusal still hints that a group is small. The API has no sign-in, so it accepts connections only from the same computer.
- Someone with the dataset file can read single (made-up) patients. Researchers should get the API, not the file.
- Two different results for the same test at the same minute are both kept (2,146 rows). The data does not say which is right.
- A quoted value may not contain a line break. Such rows are rejected and listed.
- Calendar-year questions are not offered, because dates are shifted.

## AI log

**Used for:** Claude (Opus 5.6, in Claude Code) profiled the data and wrote the code, tests and documents from the brief.

**What I checked myself:** I ran the pipeline on my own Windows computer with the official data. The row counts matched the problem statement, and the answer was 66 patients.

| What the AI got wrong or proposed | How it was found | What changed |
|---|---|---|
| Its first CSV loader crashed on mixed line endings, and one unclosed quote silently swallowed the good rows after it | Bad input tests | Rejected the database's error handling; each line is now checked alone |
| An unreadable birth date became age 90, because `least(NULL, 90)` is 90 in DuckDB, so the patient counted as an adult | A unit test | Unknown birth date now gives unknown age. The answer was not affected |
| One damaged byte near the top of a file stopped the whole run | A unit test | Only the header line is decoded up front |
| The quality report gave the size of an ethnic group with under 10 people | Reading the report | Such sizes now show as "under 10" |
| The leak check rebuilt a large set for every value and did not finish in two minutes | Timing the run | Built once; the full run takes about 20 seconds |
