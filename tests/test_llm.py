import json
from pathlib import Path

import pytest

import app.llm
from app.llm import _parse, classify_lead, emergency_signal


def test_parse_valid_response():
    raw = json.dumps({"urgency": "emergency", "summary": "Burst pipe", "reply": "On our way."})
    triage = _parse(raw)
    assert triage.urgency == "emergency"
    assert triage.reply == "On our way."


def test_parse_unknown_urgency_is_not_routine():
    raw = json.dumps({"urgency": "whenever", "summary": "", "reply": None})
    assert _parse(raw).urgency == "soon"


def test_parse_capitalized_urgency():
    raw = json.dumps({"urgency": "Emergency", "summary": "", "reply": None})
    assert _parse(raw).urgency == "emergency"


def test_parse_json_in_markdown_fence():
    raw = 'Here is the classification:\n```json\n{"urgency": "emergency", "summary": "x", "reply": "y"}\n```'
    assert _parse(raw).urgency == "emergency"


def test_parse_garbage_is_not_routine():
    assert _parse("sorry, I can't help with that").urgency == "soon"


def test_model_sees_whole_message(monkeypatch):
    seen = {}

    def fake_llm(text):
        seen["text"] = text
        return json.dumps({"urgency": "soon", "summary": "", "reply": None})

    monkeypatch.setattr(app.llm, "_mock_llm", fake_llm)
    message = "x" * 300 + " water coming through the ceiling"
    classify_lead(message)
    assert seen["text"].endswith("water coming through the ceiling")


def test_model_error_does_not_lose_the_emergency(monkeypatch):
    def broken(text):
        raise TimeoutError("model down")

    monkeypatch.setattr(app.llm, "_mock_llm", broken)
    assert classify_lead("Pipe burst in the attic, water everywhere").urgency == "emergency"
    assert classify_lead("Dripping faucet").urgency == "soon"


def test_long_message_from_sample_leads_is_emergency():
    leads = json.loads((Path(__file__).resolve().parent.parent / "data" / "sample_leads.json").read_text())
    linda = leads[0]["message"]
    assert len(linda) > 160 and "ceiling" in linda[160:]
    assert classify_lead(linda).urgency == "emergency"


@pytest.mark.parametrize(
    "message",
    [
        "Pipe burst in the attic, water coming through the light fixture!",
        "There is water coming through the ceiling in the kitchen.",
        "Gas smell near the water heater.",
        "Kind of a rotten egg smell by the furnace.",
        "Our basement floor drain backed up and it smells like sewage. Sewage is backing up into the tub.",
        "Se reventó una tubería en el garaje y hay agua por todas partes.",
        "The laundry room is flooded.",
        "Water is pouring out from under the dishwasher and won't stop.",
        "Sump pump not turning on and it's raining hard.",
        "Main line is backed up, every drain in the house is gurgling.",
    ],
)
def test_safety_net_catches_emergencies(message):
    assert emergency_signal(message)


@pytest.mark.parametrize(
    "message",
    [
        "Kitchen faucet has a slow drip. No rush.",
        "Leaky hose bib on the side of the house, it won't stop dripping.",  # the one that woke Danny
        "My toilet won't stop running.",
        "Kitchen faucet drips. It's been pouring rain so no rush.",
        "We live in a flood zone, want a quote for a backflow valve.",
        "We had a burst pipe last year. Want a quote to repipe the house.",
        "Small leak under the bathroom sink.",
        "Want to replace our sump pump, it's 15 years old but still works.",
        "Kitchen sink is clogged.",
    ],
)
def test_safety_net_ignores_non_emergencies(message):
    assert emergency_signal(message) is None