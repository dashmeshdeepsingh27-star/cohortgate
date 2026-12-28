"""The attack run must fail if bad rows or exposing queries get through."""

import pytest

from cohortgate import attack
from cohortgate.gate import Gate
from cohortgate.questions import Question


@pytest.fixture
def attacked(world, research_question):
    """Everything the attack needs: a target one result away from counting, and a rare diagnosis on metformin."""
    world.matching(40).patient("target").diabetes("target").metformin("target")
    for n in range(20):
        world.patient(f"other{n}")
    for n in range(3):
        world.add("conditions", START="2011-01-01", PATIENT=f"match-{n:04}", CODE="271737000", DESCRIPTION="Anemia")
    world.write()
    return lambda: attack.run(world.data, Question.model_validate(research_question))


def test_attack_passes_when_everything_holds(attacked):
    result = attacked()
    assert len(result["queries"]) == 7
    assert all(item["as_expected"] for item in result["rows"] + result["queries"])
    assert result["passed"]


def test_attack_fails_when_the_subtraction_guard_is_broken(attacked, monkeypatch):
    monkeypatch.setattr(Gate, "_reveals_few", lambda self, group: False)
    result = attacked()
    assert all(row["as_expected"] for row in result["rows"]) and result["answer_before"] == result["answer_after"]
    assert not result["passed"]
