"""The query API and its small web page. Every number comes from gate.py."""

import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse

from .gate import Gate
from .pipeline import REPORT_JSON
from .questions import Question

PAGE = Path(__file__).parent / "page.html"


def create_app(output, ledger=None):
    app = FastAPI(title="CohortGate", description="Safe patient counts. Groups under 10 are never released.")
    gate = Gate(output, ledger)

    @app.get("/", include_in_schema=False)
    def page():
        return FileResponse(PAGE, media_type="text/html")

    @app.post("/count", summary="Count patients in a group", responses={403: {"description": "Refused to protect patients"}})
    def count(question: Question):
        answer = gate.count(question)
        return JSONResponse(answer, status_code=200 if answer["status"] == "answered" else 403)

    @app.get("/catalogue", summary="Diagnoses, drugs and labs you can ask about, with rounded counts")
    def catalogue():
        return gate.catalogue()

    @app.get("/quality", summary="What the pipeline did to the data")
    def quality():
        return json.loads((Path(output) / REPORT_JSON).read_text(encoding="utf-8"))

    return app
