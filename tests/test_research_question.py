"""Each edge of the research question, tested one patient at a time.

Twelve patients always match. One extra patient sits on an edge, so the answer
is 13 if that patient counts and 12 if not.
"""

import pytest

from cohortgate import verify


def _count(world, question):
    for n in range(20):  # so that the answer is not "everyone but one", which would be refused
        world.patient(f"bystander-{n}")
    world.run()
    answer = world.ask(question)
    assert answer["patients"] == verify.metformin_question(world.data)  # the separate check agrees
    return answer["patients"]


@pytest.mark.parametrize("name, expected, details", [
    ("plain match", 13, {}),
    ("18th birthday on the first metformin day", 13, {"born": "1992-01-01"}),
    ("one day before the 18th birthday", 12, {"born": "1992-01-02"}),
    ("born 29 February, on 28 February 18 years later", 12, {"born": "1992-02-29", "start": "2010-02-28T10:00:00Z"}),
    ("born 29 February, on 1 March 18 years later", 13, {"born": "1992-02-29", "start": "2010-03-01T10:00:00Z"}),
    ("HbA1c exactly 5.7", 12, {"value": "5.7"}),
    ("HbA1c just above 5.7", 13, {"value": "5.8"}),
    ("test later on the first metformin day", 12, {"date": "2010-01-01T23:59:59Z"}),
    ("test one minute into the next day", 13, {"date": "2010-01-02T00:01:00Z"}),
    ("test before metformin", 12, {"date": "2009-06-01T10:00:00Z"}),
    ("diabetes diagnosed years after metformin", 13, {"diagnosed": "2018-01-01"}),
])
def test_edges(world, research_question, name, expected, details):
    world.matching(12).patient("edge", born=details.get("born", "1960-01-01"))
    world.diabetes("edge", details.get("diagnosed", "2009-01-01"))
    world.metformin("edge", details.get("start", "2010-01-01T10:00:00Z"))
    world.lab("edge", details.get("value", "7.0"), details.get("date", "2011-01-01T10:00:00Z"))
    assert _count(world, research_question) == expected


def test_first_metformin_is_the_earliest_not_the_first_listed(world, research_question):
    world.matching(12).patient("edge").diabetes("edge").lab("edge", date="2012-01-01T10:00:00Z")
    world.metformin("edge", "2015-01-01T10:00:00Z").metformin("edge", "2010-01-01T10:00:00Z")
    assert _count(world, research_question) == 13


def test_metformin_in_a_combination_counts(world, research_question):
    world.matching(12).patient("edge").diabetes("edge").lab("edge")
    world.metformin("edge", CODE="861770", DESCRIPTION="Metformin hydrochloride 500 MG / sitagliptin 50 MG Oral Tablet")
    assert _count(world, research_question) == 13


def test_prediabetes_is_not_diabetes(world, research_question):
    world.matching(12).patient("edge").metformin("edge").lab("edge")
    world.add("conditions", START="2009-01-01", PATIENT="edge", CODE="15777000", DESCRIPTION="Prediabetes")
    assert _count(world, research_question) == 12


def test_unknown_age_is_not_counted_as_adult(world, research_question):
    world.matching(12).patient("edge", born="1960-13-01").diabetes("edge").metformin("edge").lab("edge")
    assert _count(world, research_question) == 12


def test_date_shifting_does_not_change_the_answer(world, research_question):
    # Birthdays all around the 18-year line, where a careless shift would show.
    for n in range(60):
        who = f"teen-{n}"
        world.patient(who, born=f"1992-{n % 3 + 1:02}-{n % 28 + 1:02}").diabetes(who)
        world.metformin(who, "2010-02-14T10:00:00Z").lab(who, date="2010-02-15T00:00:00Z")
    shifted = world.run().ask(research_question)
    dates = world.sql("SELECT patient_id, min(date) FROM results GROUP BY 1 ORDER BY 1")
    plain = world.run(shift=False).ask(research_question)
    assert shifted == plain and shifted["status"] == "answered"
    assert dates != world.sql("SELECT patient_id, min(date) FROM results GROUP BY 1 ORDER BY 1")
