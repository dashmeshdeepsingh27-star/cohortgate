"""Command line. `python -m cohortgate run --data FOLDER` does everything."""

import argparse
import sys
from pathlib import Path

from pydantic import ValidationError

from . import attack, pipeline, verify
from .gate import Gate
from .ingest import InputError
from .privacy import PrivacyError
from .questions import Question

ROOT = Path(__file__).parent.parent
QUESTION = ROOT / "questions" / "metformin_hba1c.json"


def _show(answer):
    return f"{answer['patients']:,} patients" if answer["status"] == "answered" else answer["message"]


def _table(rows, headings):
    rows = [[str(c) for c in row] for row in rows]
    widths = [max(len(r[i]) for r in [headings, *rows]) for i in range(len(headings))]
    lines = ["  ".join(c.ljust(w) for c, w in zip(row, widths)).rstrip() for row in [headings, ["-" * w for w in widths], *rows]]
    return "\n".join(lines)


def cmd_run(args):
    summary = pipeline.run(args.data, args.output, args.key_file, shift=not args.no_date_shift)
    print(_table([[f"{n}.csv", *(f"{c[k]:,}" for k in ("read", "kept", "rejected", "removed"))]
                  for n, c in summary["files"].items()], ["File", "Read", "Kept", "Rejected", "Removed"]))
    print()
    print(_table([[r["file"], r["action"], pipeline.show_number(r["rows"]), r["what"]] for r in summary["rules"]], ["File", "Action", "Rows", "Rule"]))
    leak = summary["leak_check"]
    print(f"\nLeak check: {leak['source_identifiers_looked_for']:,} source identifiers looked for, {leak['found']} found.")
    print(f"Dataset and reports are in {Path(args.output).resolve()}")
    return cmd_ask(args)


def cmd_ask(args):
    question = Question.from_file(args.question)
    gate = Gate(args.output)
    print(f"\nQuestion: {Path(args.question).stem}\nAnswer:   {_show(gate.count(question))}")
    gate.close()
    return 0


def cmd_catalogue(args):
    gate = Gate(args.output)
    words = args.search.lower()
    rows = [c for c in gate.catalogue() if words in f"{c['kind']} {c['code']} {c['label']}".lower()]
    print(_table([[c["kind"], c["code"], c["label"], c["unit"] or "", f"about {c['about_patients']:,}"] for c in rows],
                 ["Kind", "Code", "Name", "Unit", "Patients"]))
    gate.close()
    return 0


def cmd_history(args):
    gate = Gate(args.output)
    if args.reset:
        gate.reset()
        print("Earlier answers forgotten. Subtraction against them is no longer checked.")
    for item in gate.history():
        print(f"{item['outcome']:<12} {item['question']}")
    gate.close()
    return 0


def cmd_attack(args):
    result = attack.run(args.data, Question.from_file(args.question))
    print("Bad rows added to a copy of the data\n")
    print(_table([[r["file"], r["what"], r["result"], "ok" if r["as_expected"] else "UNEXPECTED"] for r in result["rows"]],
                 ["File", "What we added", "Result", "Check"]))
    print("\nQueries built to expose a patient. The asker sees only 'refused'; the reason is for the data owner.\n")
    print(_table([[q["what"], q["result"], q["reason"], "ok" if q["as_expected"] else "UNEXPECTED"] for q in result["queries"]],
                 ["Query", "Asker sees", "Reason in the owner's log", "Check"]))
    print(f"\nResearch answer before the bad rows: {_show(result['answer_before'])}")
    print(f"Research answer after the bad rows:  {_show(result['answer_after'])}")
    print("\nPASSED" if result["passed"] else "\nFAILED")
    return 0 if result["passed"] else 1


def cmd_verify(args):
    second = verify.metformin_question(args.data)
    gate = Gate(args.output)
    first = gate.count(Question.from_file(QUESTION))
    gate.close()
    print(f"Pipeline:          {_show(first)}")
    if first["status"] != "answered":
        print("Separate check:    not shown, because the pipeline's count is refused")
        return 0
    same = first["patients"] == second
    print(f"Separate check:    {'same answer' if same else 'DIFFERENT answer'}, worked out from the CSV files without the pipeline")
    return 0 if same else 1


def cmd_serve(args):
    import uvicorn

    from .api import create_app

    print(f"Open http://127.0.0.1:{args.port}  (API docs at /docs)")
    # Only this computer can connect. There is no sign-in, so do not expose it.
    uvicorn.run(create_app(args.output), host="127.0.0.1", port=args.port, log_level="warning")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="cohortgate", description="Raw patient CSVs in, one private dataset and safe counts out.")
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name, function, help_text, data=False):
        p = commands.add_parser(name, help=help_text)
        p.set_defaults(function=function)
        if data:
            p.add_argument("--data", required=True, help="folder with patients, conditions, medications and observations .csv")
        p.add_argument("--output", default="output", help="where the dataset and reports go (default: output)")
        p.add_argument("--question", default=QUESTION, help="a question file (default: the metformin question)")
        return p

    run = add("run", cmd_run, "build the dataset, report on it and answer the question", data=True)
    run.add_argument("--key-file", default="secrets/pseudonym.key", help="secret key; created on first use")
    run.add_argument("--no-date-shift", action="store_true", help="keep true dates, to compare answers")
    add("ask", cmd_ask, "answer a question file")
    add("catalogue", cmd_catalogue, "list the codes and drugs you can ask about").add_argument("search", nargs="?", default="")
    add("history", cmd_history, "data owner: questions asked so far").add_argument("--reset", action="store_true")
    add("attack", cmd_attack, "feed the pipeline bad input and show what happens", data=True)
    add("verify", cmd_verify, "check the answer a second way, straight from the CSV files", data=True)
    add("serve", cmd_serve, "start the query API and web page").add_argument("--port", type=int, default=8000)

    args = parser.parse_args(argv)
    try:
        return args.function(args)
    except (InputError, PrivacyError, FileNotFoundError) as error:
        print(f"Error: {error}", file=sys.stderr)
    except ValidationError as error:
        problems = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'question'}: {e['msg']}" for e in error.errors())
        print(f"Error in the question. {problems}", file=sys.stderr)
    return 2
