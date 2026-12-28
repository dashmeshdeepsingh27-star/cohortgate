"""The query gate and API: counts only, never under 10, no subtraction."""

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from cohortgate.api import create_app
from cohortgate.gate import REFUSAL, Gate
from cohortgate.questions import Question

METFORMIN = {"criteria": [{"drug": "metformin"}]}


@pytest.mark.parametrize("size, status", [(0, "refused"), (1, "refused"), (9, "refused"), (10, "answered")])
def test_counts_under_ten_are_refused(world, size, status):
    world.matching(size)
    for n in range(20):
        world.patient(f"other{n}")
    answer = world.run().ask(METFORMIN)
    assert answer == ({"status": "answered", "patients": size} if status == "answered" else {"status": "refused", "message": REFUSAL})


@pytest.fixture
def gate(world):
    """40 on metformin; 3 of them also have anemia; 20 others have nothing."""
    world.matching(40)
    for n in range(20):
        world.patient(f"other{n}")
    for n in range(3):
        world.add("conditions", START="2011-01-01", PATIENT=f"match-{n:04}", CODE="271737000", DESCRIPTION="Anemia")
    world.run()
    gate = Gate(world.output)
    yield gate
    gate.close()


def ask(gate, *criteria, **rest):
    return gate.count(Question(criteria=list(criteria), **rest))


def test_subtraction_is_refused_in_either_order(gate):
    all_metformin, without_anemia = {"drug": "metformin"}, {"diagnosis": "271737000", "exclude": True}
    assert ask(gate, all_metformin)["patients"] == 40
    refused = ask(gate, all_metformin, without_anemia)
    gate.reset()
    assert ask(gate, all_metformin, without_anemia)["patients"] == 37
    # A difference refusal reads exactly like a small-count refusal.
    assert ask(gate, all_metformin) == refused == ask(gate, {"diagnosis": "271737000"})


def test_everyone_but_a_few_is_refused(gate):
    assert ask(gate, {"diagnosis": "271737000", "exclude": True})["status"] == "refused"


def test_the_same_question_can_be_asked_again(gate):
    assert ask(gate, {"drug": "metformin"}) == ask(gate, {"drug": "Metformin "})


def test_earlier_answers_survive_a_restart(world, gate):
    assert ask(gate, {"drug": "metformin"})["status"] == "answered"
    again = Gate(world.output)
    assert ask(again, {"drug": "metformin"}, {"diagnosis": "271737000", "exclude": True})["status"] == "refused"
    again.close()


def test_timing_and_text_options(world):
    world.matching(12)
    for n in range(12):
        world.lab(f"match-{n:04}", "Never smoker", "2010-01-20T10:00:00Z", CODE="72166-2", UNITS="", TYPE="text")
    world.run()
    smoker = {"lab": "72166-2", "equals": "Never smoker"}
    first = {"drug": "metformin"}
    assert world.ask({"index": first, "criteria": [{**smoker, "when": "after", "within_days": 19}]})["patients"] == 12
    assert world.ask({"index": first, "criteria": [{**smoker, "when": "after", "within_days": 18}]})["status"] == "refused"
    assert world.ask({"index": first, "criteria": [{**smoker, "when": "before"}]})["status"] == "refused"
    assert world.ask({"index": {"lab": "4548-4", "gt": 6.5}, "sex": "F"})["patients"] == 12


@pytest.mark.parametrize("bad", [
    {"criteria": [{"drug": "metformin", "diagnosis": "44054006"}]},
    {"criteria": [{}]},
    {"criteria": [{"drug": ""}]},
    {"criteria": [{"drug": "metformin", "gt": 5}]},
    {"criteria": [{"lab": "4548-4", "when": "after"}]},
    {"age_at_index": {"min": 18}},
    {"criteria": [{"lab": "4548-4", "above": 5.7}]},
    {"select": "patient_id"},
])
def test_unclear_questions_are_errors(bad):
    with pytest.raises(ValidationError):
        Question.model_validate(bad)


def test_api(world, research_question):
    for n in range(20):
        world.patient(f"other{n}")
    world.matching(12).patient("solo").metformin("solo", DESCRIPTION="Warfarin Sodium 5 MG Oral Tablet", CODE="855332").run()
    client = TestClient(create_app(world.output))
    assert client.post("/count", json=research_question).json() == {"status": "answered", "patients": 12}
    refused = client.post("/count", json={"criteria": [{"drug": "warfarin"}]})
    assert refused.status_code == 403 and refused.json()["message"] == REFUSAL
    assert client.post("/count", json={"criteria": [{"drug": "x') OR 1=1 --"}]}).status_code == 403
    assert client.post("/count", json={"rows": True}).status_code == 422
    listed = {c["code"]: c["about_patients"] for c in client.get("/catalogue").json()}
    assert listed["metformin"] == 10 and "warfarin" not in listed  # rounded, and small groups are not named
    assert client.get("/quality").json()["files"]["patients"]["read"] == 33
    assert "CohortGate" in client.get("/").text
