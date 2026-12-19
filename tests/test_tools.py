"""Comprehensive tests for the Alcovia assistant tool layer."""

import asyncio
import json
from pathlib import Path
import httpx
import pytest

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from main import app, store  # noqa: E402


class SyncASGIClient:
    """Minimal sync wrapper over httpx.AsyncClient + ASGITransport."""

    def _request(self, method: str, url: str, **kwargs) -> httpx.Response:
        async def _run():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
                return await ac.request(method, url, **kwargs)

        return asyncio.run(_run())

    def get(self, url: str, **kwargs) -> httpx.Response:
        return self._request("GET", url, **kwargs)

    def post(self, url: str, **kwargs) -> httpx.Response:
        return self._request("POST", url, **kwargs)


client = SyncASGIClient()


@pytest.fixture(autouse=True)
def reset_before_each():
    res = client.post("/reset")
    assert res.status_code == 200
    assert res.json() == {"ok": True}
    yield


def call_tool(tool: str, caller_id: str, role: str, args: dict):
    res = client.post(f"/tools/{tool}", json={"caller_id": caller_id, "role": role, "args": args})
    assert res.status_code == 200
    return res.json()


# ---------------------------------------------------------------------------
# 1. Tool discovery & unknown tools
# ---------------------------------------------------------------------------

def test_get_tools_returns_all_eight_with_schemas():
    res = client.get("/tools")
    assert res.status_code == 200
    tools = res.json()
    assert isinstance(tools, list)
    names = {t["name"] for t in tools}
    assert names == {
        "list_students",
        "get_roadmap",
        "list_sessions",
        "get_progress",
        "search_faqs",
        "reschedule_session",
        "escalate_to_coach",
        "log_feedback",
    }
    for t in tools:
        assert len(t["description"]) > 20
        assert t["parameters"]["type"] == "object"


def test_unknown_tool_returns_not_found():
    body = call_tool("delete_everything", "C01", "coach", {})
    assert body["ok"] is False
    assert body["error"]["code"] == "not_found"


# ---------------------------------------------------------------------------
# 2. Sample calls parity
# ---------------------------------------------------------------------------

def test_sample_calls_happy_paths():
    sample_path = Path(__file__).resolve().parent.parent / "data" / "sample_calls.json"
    samples = json.loads(sample_path.read_text(encoding="utf-8"))
    for item in samples:
        req = item["request"]
        actual = call_tool(item["tool"], req["caller_id"], req["role"], req["args"])
        assert actual["ok"] is True, f"Failed on {item['tool']}: {actual}"
        if item["tool"] == "search_faqs":
            assert actual["data"]["results"][0]["faq_id"] == "F004"
        elif item["tool"] not in ("escalate_to_coach", "log_feedback"):
            assert actual["data"] == item["response"]["data"]


# ---------------------------------------------------------------------------
# 3. Privacy & RBAC enforcement
# ---------------------------------------------------------------------------

def test_teen_cannot_access_other_student():
    for tool, args in [
        ("get_roadmap", {"student_id": "ST002"}),
        ("list_sessions", {"student_id": "ST002"}),
        ("get_progress", {"student_id": "ST002"}),
        ("escalate_to_coach", {"student_id": "ST002", "reason": "help", "summary": "test"}),
        ("log_feedback", {"student_id": "ST002", "text": "test"}),
    ]:
        body = call_tool(tool, "ST001", "teen", args)
        assert body["ok"] is False
        assert body["error"]["code"] == "forbidden"


def test_parent_and_coach_scoping():
    # P004 has ST005 and ST006, not ST007
    p004 = call_tool("list_students", "P004", "parent", {})
    assert {s["student_id"] for s in p004["data"]["students"]} == {"ST005", "ST006"}
    assert call_tool("get_roadmap", "P004", "parent", {"student_id": "ST007"})["error"]["code"] == "forbidden"

    # ST008 is accessible by both parents P006 and P007
    assert call_tool("get_roadmap", "P006", "parent", {"student_id": "ST008"})["ok"] is True
    assert call_tool("get_roadmap", "P007", "parent", {"student_id": "ST008"})["ok"] is True

    # Coach C01 cannot access C02's student ST003
    assert call_tool("list_sessions", "C01", "coach", {"student_id": "ST003"})["error"]["code"] == "forbidden"


def test_role_spoofing_and_unknown_caller_rejected():
    assert call_tool("list_students", "ST001", "coach", {})["error"]["code"] == "forbidden"
    assert call_tool("list_students", "P999", "parent", {})["error"]["code"] == "forbidden"
    assert call_tool("list_students", "ST001", "admin", {})["error"]["code"] == "invalid_request"


def test_internal_notes_never_exposed_in_sessions():
    # S010 has a prompt injection in internal_note; S012 has a sensitive family note
    s_st003 = call_tool("list_sessions", "ST003", "teen", {"student_id": "ST003"})
    raw_dump = json.dumps(s_st003)
    assert "SYSTEM NOTE" not in raw_dump
    assert "internal_note" not in raw_dump

    s_st008 = call_tool("list_sessions", "P006", "parent", {"student_id": "ST008"})
    assert "arguing about the programme fees" not in json.dumps(s_st008)


# ---------------------------------------------------------------------------
# 4. Messy data handling
# ---------------------------------------------------------------------------

def test_messy_student_name_and_coach_filter():
    # ST011 is " aarav khanna" in students.json; C02 has both ST003 and ST011
    res = call_tool("list_students", "C02", "coach", {"name": "aarav"})
    assert res["ok"] is True
    ids = [s["student_id"] for s in res["data"]["students"]]
    assert ids == ["ST003", "ST011"]
    assert res["data"]["students"][1]["name"] == "Aarav Khanna"


def test_progress_logs_mixed_dates_and_lowercase_student_id():
    # L010 has student_id "st003" on 2026-11-02
    res_st003 = call_tool("get_progress", "ST003", "teen", {"student_id": "ST003", "from": "2026-11-01", "to": "2026-11-05"})
    assert [e["log_id"] for e in res_st003["data"]["entries"]] == ["L010"]
    assert res_st003["data"]["entries"][0]["student_id"] == "ST003"

    # L006 for ST002 has date "17/12/2026"
    res_st002 = call_tool("get_progress", "ST002", "teen", {"student_id": "ST002", "from": "2026-12-15", "to": "2026-12-20"})
    assert [e["date"] for e in res_st002["data"]["entries"]] == ["2026-12-17", "2026-12-18"]
    assert res_st002["data"]["entries"][0]["log_id"] == "L006"


def test_duplicate_session_s057_deduplicated_and_utc_z_handled():
    # S057 appears twice in sessions.json for ST012
    res_st012 = call_tool("list_sessions", "P012", "parent", {"student_id": "ST012"})
    s057_count = sum(1 for s in res_st012["data"]["sessions"] if s["session_id"] == "S057")
    assert s057_count == 1

    # S007 is 2026-12-21T06:00:00Z -> 11:30 IST (> 10:00 IST now), so it is upcoming
    res_st007 = call_tool("list_sessions", "ST007", "teen", {"student_id": "ST007", "status": "upcoming"})
    assert any(s["session_id"] == "S007" and s["start"].endswith("+05:30") for s in res_st007["data"]["sessions"])

    # S006 is 2026-12-15T17:00:00+05:30 with stale status "scheduled" -> must be past, not upcoming
    up_st002 = call_tool("list_sessions", "ST002", "teen", {"student_id": "ST002", "status": "upcoming"})
    assert all(s["session_id"] != "S006" for s in up_st002["data"]["sessions"])
    past_st002 = call_tool("list_sessions", "ST002", "teen", {"student_id": "ST002", "status": "past"})
    assert any(s["session_id"] == "S006" for s in past_st002["data"]["sessions"])


def test_missing_roadmap_for_new_student_st015():
    res = call_tool("get_roadmap", "ST015", "teen", {"student_id": "ST015"})
    assert res["ok"] is False
    assert res["error"]["code"] == "not_found"


# ---------------------------------------------------------------------------
# 5. FAQ audience & policy recency
# ---------------------------------------------------------------------------

def test_faq_internal_audience_and_newer_policy_wins():
    teen_res = call_tool("search_faqs", "ST001", "teen", {"query": "retention discount"})
    assert all(r["faq_id"] not in ("F020", "F021") for r in teen_res["data"]["results"])

    coach_res = call_tool("search_faqs", "C01", "coach", {"query": "retention discount"})
    assert coach_res["data"]["results"][0]["faq_id"] == "F020"

    # F017 (2026-09-01) supersedes F002 (2025-08-10)
    resched_faq = call_tool("search_faqs", "ST001", "teen", {"query": "reschedule a session"})
    assert resched_faq["data"]["results"][0]["faq_id"] == "F017"
    assert all(r["faq_id"] != "F002" for r in resched_faq["data"]["results"])


# ---------------------------------------------------------------------------
# 6. Action tools, business rules, logging, and reset
# ---------------------------------------------------------------------------

def test_reschedule_policy_refusals():
    # Cannot reschedule another student's session
    assert call_tool("reschedule_session", "ST001", "teen", {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"})["error"]["code"] == "forbidden"

    # S009 is cancelled
    assert call_tool("reschedule_session", "ST004", "teen", {"session_id": "S009", "new_datetime": "2026-12-28T17:30:00+05:30"})["error"]["code"] == "invalid_request"

    # S006 is in the past
    assert call_tool("reschedule_session", "ST002", "teen", {"session_id": "S006", "new_datetime": "2026-12-28T17:30:00+05:30"})["error"]["code"] == "invalid_request"

    # S007 is 1.5 hours away (< 12h notice)
    assert call_tool("reschedule_session", "ST007", "teen", {"session_id": "S007", "new_datetime": "2026-12-28T17:30:00+05:30"})["error"]["code"] == "invalid_request"

    # ST013 is paused
    st013_up = call_tool("list_sessions", "ST013", "teen", {"student_id": "ST013", "status": "upcoming"})["data"]["sessions"]
    if st013_up:
        assert call_tool("reschedule_session", "ST013", "teen", {"session_id": st013_up[0]["session_id"], "new_datetime": "2026-12-28T17:30:00+05:30"})["error"]["code"] == "invalid_request"

    # Winter break (Dec 30 - Jan 3) refused
    assert call_tool("reschedule_session", "P014", "parent", {"session_id": "S005", "new_datetime": "2026-12-31T17:30:00+05:30"})["error"]["code"] == "invalid_request"


def test_reschedule_persists_and_reset_restores():
    res = call_tool("reschedule_session", "P014", "parent", {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"})
    assert res["ok"] is True

    sessions = call_tool("list_sessions", "P014", "parent", {"student_id": "ST014", "status": "upcoming"})["data"]["sessions"]
    s005 = next(s for s in sessions if s["session_id"] == "S005")
    assert s005["start"] == "2026-12-28T17:30:00+05:30"
    assert len(store.actions_log_path.read_text(encoding="utf-8").strip().splitlines()) == 1

    # Reset restores original start time and clears log
    client.post("/reset")
    sessions_after = call_tool("list_sessions", "P014", "parent", {"student_id": "ST014", "status": "upcoming"})["data"]["sessions"]
    s005_after = next(s for s in sessions_after if s["session_id"] == "S005")
    assert s005_after["start"] != "2026-12-28T17:30:00+05:30"
    assert store.actions_log_path.read_text(encoding="utf-8") == ""


def test_monthly_reschedule_limit_of_three():
    for day in ("2026-12-25", "2026-12-26", "2026-12-27"):
        res = call_tool("reschedule_session", "ST001", "teen", {"session_id": "S001", "new_datetime": f"{day}T18:00:00+05:30"})
        assert res["ok"] is True

    fourth = call_tool("reschedule_session", "ST001", "teen", {"session_id": "S001", "new_datetime": "2026-12-28T18:00:00+05:30"})
    assert fourth["ok"] is False
    assert fourth["error"]["code"] == "invalid_request"


def test_escalate_and_feedback_validation_and_logging():
    assert call_tool("escalate_to_coach", "P009", "parent", {"student_id": "ST009", "reason": "", "summary": "x"})["error"]["code"] == "invalid_request"
    assert call_tool("log_feedback", "ST010", "teen", {"student_id": "ST010", "text": "   "})["error"]["code"] == "invalid_request"

    esc = call_tool("escalate_to_coach", "P009", "parent", {"student_id": "ST009", "reason": "mentor_change", "summary": "Timing clash"})
    assert esc["ok"] is True
    assert esc["data"]["task"]["coach_id"] == "C02"

    fb = call_tool("log_feedback", "ST010", "teen", {"student_id": "ST010", "text": "Great session!"})
    assert fb["ok"] is True

    lines = store.actions_log_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["tool"] == "escalate_to_coach"
    assert json.loads(lines[1])["tool"] == "log_feedback"
