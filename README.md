# CohortGate

CohortGate turns four raw patient CSV files into one private dataset, and lets researchers count patients without ever seeing one.

It answers the Dumroo Hackathon 2026 question (Problem 3):

> How many patients aged 18 or over when they started metformin, with type 2 diabetes, had at least one HbA1c above 5.7% after their first metformin date?

**Answer: 66 patients.** A second program that shares no code with the pipeline gets the same number.

![The question page, with the research question answered and a follow-up refused](docs/ask.png)

[Watch the short demo](docs/demo.mp4) · [One-page write-up and AI log](docs/WRITEUP.md) · [Bad input results](docs/bad_input_results.md) · [Data quality report](docs/quality_report.md)

## Set up

You need Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Download the data from the link in the problem statement and unzip it anywhere outside this folder.

## Run

One command builds the dataset, reports on it and answers the question. It takes about 20 seconds:

```bash
python -m cohortgate run --data path/to/coherent-clinical-data-csv
```

It works on any folder with the same four files. Results go to `output/`:

| File | What it holds |
|---|---|
| `research.duckdb` | The private dataset |
| `quality_report.md`, `.json` | Every rule, why it exists and how many rows it touched |
| `removed_rows.csv` | Every rejected or removed row, by row number, with the reason |

Then try:

```bash
python -m cohortgate attack --data path/to/coherent-clinical-data-csv   # bad input tests, about 40 seconds
python -m cohortgate verify --data path/to/coherent-clinical-data-csv   # the separate check
python -m cohortgate serve                                              # web page and API on http://127.0.0.1:8000
python -m cohortgate catalogue diabetes                                 # find a code
python -m pytest                                                        # tests, on made-up patients
```

## Ask a new question

A question is a small JSON file. `questions/metformin_hba1c.json` is the research question:

```json
{
  "index": {"drug": "metformin"},
  "age_at_index": {"min": 18},
  "criteria": [
    {"diagnosis": "44054006"},
    {"lab": "4548-4", "gt": 5.7, "when": "after"}
  ]
}
```

`index` sets day 0: the first such event for each patient. Each entry in `criteria` must be true.

| Field | Meaning |
|---|---|
| `diagnosis`, `drug`, `lab` | SNOMED code, generic name or LOINC code. Exactly one per entry |
| `gt`, `gte`, `lt`, `lte`, `equals` | Limits on a lab result. `equals` is for text results |
| `when` | `any`, `before`, `on_or_before`, `same_day`, `on_or_after` or `after` day 0 |
| `within_days` | At most this many days from day 0 |
| `exclude` | `true` means the patient must not have it |

Run it with `python -m cohortgate ask --question my_question.json`, build it on the web page, or send it to the API:

```bash
curl -X POST http://127.0.0.1:8000/count -H "Content-Type: application/json" -d @questions/metformin_hba1c.json
```

The API has three endpoints: `POST /count`, `GET /catalogue` and `GET /quality`. Its own documentation is at `/docs`.

**If a reasonable question is refused**, an earlier answer may be the reason. For example, after "above 5.7", the question "5.7 or above" is refused, because subtracting the two would describe a handful of people. The data owner can see why with `python -m cohortgate history`, and start afresh with `history --reset`.

## How it works

```
CSV folder ─► ingest ─► normalize ─► privacy ─► leak check ─► research.duckdb ─► gate ─► counts
                 │           │                      │                             │
                 └─ unreadable rows                 └─ any hit: publish nothing   └─ under 10: refuse
                             └─ rejected and repeated rows
```

| File | Job |
|---|---|
| `ingest.py` | Loads each line or records it as unreadable |
| `rules.py` | Every data rule, with its reason, in one table |
| `normalize.py` | Dates, units, repeats, blanks and links between files |
| `drugs.py` | Generic names from prescription text |
| `privacy.py` | Made-up IDs, date shifting, withheld values, leak check |
| `questions.py` | What a question may contain, and how it becomes SQL |
| `gate.py` | The only way to get a count; holds both refusal rules |
| `api.py`, `page.html` | Query API and web page |
| `attack.py`, `verify.py` | Bad input tests and the separate check |
| `reference/` | Standard units, unit conversions, brand names and known ingredients |

To add a unit conversion or a brand name, add a line to a file in `reference/`. To add a data rule, describe it in `rules.py` and add one `WHEN` line in `normalize.py`.

## The secret key

Made-up IDs and date shifts come from a key in `secrets/pseudonym.key`, created on the first run. The same key gives the same IDs every time. Anyone who has both the key and the source data can undo the made-up IDs, so keep it private. Git ignores it, along with all data and output.

## Data

Coherent Data Set, MITRE, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). All patients are synthetic. No data is stored in this repository.
