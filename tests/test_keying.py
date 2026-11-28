import json

import pytest

from botanical_mcp.core.exceptions import ValidationError
from botanical_mcp.server import build_server
from botanical_mcp.services.keying import load_traits


def test_trait_catalogue_languages():
    de, en = load_traits("de"), load_traits("en")
    assert "kriechend" in de["habit"]["traits"]["growth_form"]["question"].lower()
    assert en["leaves"]["label"] == "Leaves"
    assert de["fruits"]["traits"]["type"]["safety"] is True


async def test_full_determination_flow(app, mock_apis):
    k = app.keying
    brief = await k.start(["Bellis perennis"], latitude=48.1, longitude=11.5)
    names = [c["name"] for c in brief["remaining_candidates"]]
    assert names[0] == "Bellis perennis" and "Leucanthemum vulgare" in names  # lookalikes added
    assert brief["differential_sheets"] and brief["field_trait_catalogue"]
    sid = brief["session_id"]

    with pytest.raises(ValidationError):
        await k.answer(sid, question="q", answer="a", eliminated=["Not a candidate"])

    out = await k.answer(
        sid,
        question="Sind die Blätter nur in einer Grundrosette?",
        answer="ja",
        trait="arrangement",
        eliminated=["Leucanthemum vulgare"],
        reasoning="Margerite hat Stängelblätter",
    )
    assert "Leucanthemum vulgare" not in [c["name"] for c in out["remaining_candidates"]]
    assert out["observations_so_far"] == {"arrangement": "ja"}
    remaining = [c["name"] for c in out["remaining_candidates"] if c["name"] != "Bellis perennis"]
    out = await k.answer(sid, question="Blütenköpfchen < 3 cm?", answer="ja", eliminated=remaining)
    assert [c["name"] for c in out["remaining_candidates"]] == ["Bellis perennis"]
    assert out["field_trait_catalogue"] is None

    with pytest.raises(ValidationError):  # cannot eliminate the last one
        await k.answer(sid, question="x", answer="y", eliminated=["Bellis perennis"])
    closed = k.close(sid, result="Bellis perennis")
    assert closed["status"] == "resolved" and "Grundrosette" in closed["summary"]
    assert k.list_open() == []


async def test_keying_tools_registered(app, mock_apis):
    mcp, _ = build_server(app)
    names = {t.name for t in await mcp.list_tools()}
    assert {
        "start_determination",
        "answer_determination_question",
        "close_determination",
        "get_determination",
        "add_determination_candidate",
        "field_trait_catalogue",
    } <= names
    r = await mcp.call_tool(
        "start_determination",
        {"candidates": [{"scientific_name": "Bellis perennis", "evidence_score": 0.6}], "add_lookalikes": False},
    )
    data = json.loads(r.content[0].text)
    assert data["remaining_candidates"][0]["evidence_score"] == 0.6
    listing = json.loads((await mcp.call_tool("get_determination", {})).content[0].text)
    assert listing["open_sessions"][0]["id"] == data["session_id"]


def test_invalid_session_id(app):
    with pytest.raises(ValidationError):
        app.keying.load("../x")
