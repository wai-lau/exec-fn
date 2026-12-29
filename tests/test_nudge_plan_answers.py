"""A breakdown the model returned cut off or in another shape never replaces a card's plan.

`_parse_json` gives back the first JSON it can read. An answer that stops halfway therefore
parses as its first step alone, which used to be saved as a plan with no steps.
"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))

import chat_tools  # noqa: E402
import helpers  # noqa: E402
import nudge  # noqa: E402
import nudge_llm  # noqa: E402

PLAN = {
    "nodes": [{"id": "n1", "label": "Find the drill", "done": False, "est_min": 5},
              {"id": "n2", "label": "Measure the wall", "done": False, "est_min": 10}],
    "edges": [{"from": "n1", "to": "n2"}], "active_node": "n1", "nudge_text": "Drill. Done?"}
WHOLE = json.dumps(PLAN)
CUT = [WHOLE[:WHOLE.index('"n2"')], WHOLE[:WHOLE.index('"edges"')], WHOLE[:12]]
ODD = [json.dumps({**PLAN, "nodes": ["Find the drill"]}), json.dumps({**PLAN, "nodes": []}),
       json.dumps({**PLAN, "nodes": {"n1": "Find"}}), json.dumps({**PLAN, "nodes": [{"id": "n1"}]}),
       json.dumps({"active_node": "n1"}), "I cannot do that."]
CARD = {"id": "c", "title": "Shelf", "column": "hq", "estimated_time": 60, "prep_time": 15}


@pytest.fixture
def model(monkeypatch, tmp_path):
    """The model gives these answers in turn; each request made is kept."""
    asked, answers = [], []

    def create(**kw):
        asked.append(kw)
        text = answers.pop(0)
        return SimpleNamespace(content=[SimpleNamespace(text=text)] if text is not None else [])
    monkeypatch.setattr(nudge_llm.anthropic, "Anthropic",
                        lambda: SimpleNamespace(messages=SimpleNamespace(create=create)))
    monkeypatch.setattr(nudge_llm, "_profile_text", lambda: "None.")
    monkeypatch.setattr(helpers, "DATA_DIR", tmp_path)
    return SimpleNamespace(asked=asked, answers=answers)


def _labels(graph):
    return [n["label"] for n in graph["nodes"]]


def test_a_whole_answer_is_asked_for_once(model):
    model.answers += [f"Here it is:\n```json\n{WHOLE}\n```"]
    plan = nudge_llm.decompose_sync(dict(CARD))
    assert _labels(plan) == ["Find the drill", "Measure the wall"]
    assert (plan["active_node"], plan["nudge_text"], len(model.asked)) == ("n1", "Drill. Done?", 1)


@pytest.mark.parametrize("bad", [*CUT, *ODD, None])
def test_a_broken_answer_is_asked_for_again(model, bad):
    model.answers += [bad, WHOLE]
    assert _labels(nudge_llm.decompose_sync(dict(CARD))) == ["Find the drill", "Measure the wall"]


@pytest.mark.parametrize("bad", [CUT[0], ODD[0], None])
def test_two_broken_answers_leave_the_plan_as_it_was(model, monkeypatch, bad):
    kept = {**CARD, "nudge": {"graph": {"nodes": PLAN["nodes"], "edges": PLAN["edges"]},
                              "active_node": "n1"}}
    saved = []
    monkeypatch.setattr(chat_tools, "_load_rd", lambda: {"cards": [json.loads(json.dumps(kept))]})
    monkeypatch.setattr(chat_tools, "_save_rd", saved.append)
    model.answers += [bad, bad, WHOLE]
    with pytest.raises(ValueError, match="nothing was changed"):
        chat_tools._tool_decompose_task({"id": "c"})
    assert (saved, len(model.asked)) == ([], 2)


def test_a_changed_card_gets_its_new_steps_or_an_error(model):
    model.answers += [CUT[0], json.dumps({**PLAN, "needs_update": True})]
    assert _labels(nudge_llm.triage_sync(dict(CARD))) == ["Find the drill", "Measure the wall"]
    model.answers += ['{"needs_update": false}']
    assert nudge_llm.triage_sync(dict(CARD)) == {"needs_update": False}
    model.answers += [CUT[0], CUT[1]]
    with pytest.raises(ValueError):
        nudge_llm.triage_sync(dict(CARD))


@pytest.mark.parametrize("edges", [["n1", "n2"], [["n1", "n2"]], None, "n1"])
def test_links_in_another_shape_keep_the_order_of_the_steps(edges):
    plan = nudge._normalize_graph({**PLAN, "edges": edges})
    assert _labels(plan) == ["Find the drill", "Measure the wall"]
    assert plan["edges"] == [{"from": "n1", "to": "n2"}]
