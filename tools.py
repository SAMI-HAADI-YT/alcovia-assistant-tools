"""Implementation of the eight Alcovia assistant tools."""

from datetime import date, timedelta
import re
from typing import Any, Callable, Dict, List
from auth import ToolError, require_student_access, resolve_caller
from store import DataStore, parse_flexible_date, parse_iso_ist

WINTER_BREAK_START = date(2026, 12, 30)
WINTER_BREAK_END = date(2027, 1, 3)
MAX_RESCHEDULES_PER_MONTH = 3
MIN_RESCHEDULE_NOTICE = timedelta(hours=12)

STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "do", "does", "did",
    "can", "i", "we", "you", "my", "to", "of", "in", "on", "for", "with",
    "how", "what", "when", "where", "there", "if",
}


def _format_session(sess: Dict[str, Any]) -> Dict[str, Any]:
    """Return family-safe session fields matching sample_calls.json (never expose internal_note)."""
    return {
        "session_id": sess["session_id"],
        "student_id": sess["student_id"],
        "type": sess["type"],
        "mentor_name": sess["mentor_name"],
        "start": sess["start"],
        "duration_min": sess["duration_min"],
        "status": sess["status"],
        "summary": sess.get("summary_for_family") or None,
    }


def list_students(store: DataStore, caller_id: str, role: str, args: Dict[str, Any]) -> Dict[str, Any]:
    _, _, allowed = resolve_caller(store, caller_id, role)
    name_filter = args.get("name")
    if name_filter is not None and not isinstance(name_filter, str):
        raise ToolError("invalid_request", "'name' must be a string.")
    needle = " ".join(name_filter.split()).lower() if name_filter else ""

    students = []
    for sid in sorted(allowed):
        st = store.students.get(sid)
        if not st:
            continue
        if needle and needle not in st["name"].lower():
            continue
        students.append(
            {
                "student_id": st["student_id"],
                "name": st["name"],
                "grade": st["grade"],
                "coach_id": st["coach_id"],
                "status": st["status"],
            }
        )
    return {"students": students}


def get_roadmap(store: DataStore, caller_id: str, role: str, args: Dict[str, Any]) -> Dict[str, Any]:
    _, _, sid = require_student_access(store, caller_id, role, args.get("student_id"))
    roadmap = store.roadmaps.get(sid)
    if not roadmap:
        raise ToolError("not_found", f"No roadmap found for student {sid}.")
    return {
        "student_id": roadmap["student_id"],
        "updated_at": roadmap["updated_at"],
        "goals": roadmap["goals"],
    }


def list_sessions(store: DataStore, caller_id: str, role: str, args: Dict[str, Any]) -> Dict[str, Any]:
    _, _, sid = require_student_access(store, caller_id, role, args.get("student_id"))
    status_filter = args.get("status")
    if status_filter is not None and status_filter not in ("upcoming", "past"):
        raise ToolError("invalid_request", "status must be 'upcoming', 'past', or omitted.")

    matched: List[tuple] = []
    for sess in store.sessions.values():
        if sess["student_id"] != sid:
            continue
        start_dt = parse_iso_ist(sess["start"])
        if status_filter == "upcoming":
            if sess["status"] != "scheduled" or start_dt < store.now:
                continue
        elif status_filter == "past":
            if sess["status"] == "cancelled":
                continue
            if start_dt >= store.now and sess["status"] != "completed":
                continue
        matched.append((start_dt, _format_session(sess)))

    matched.sort(key=lambda item: item[0])
    return {"sessions": [item[1] for item in matched]}


def get_progress(store: DataStore, caller_id: str, role: str, args: Dict[str, Any]) -> Dict[str, Any]:
    _, _, sid = require_student_access(store, caller_id, role, args.get("student_id"))

    from_date = None
    to_date = None
    try:
        if args.get("from") is not None:
            from_date = parse_flexible_date(str(args["from"]))
        if args.get("to") is not None:
            to_date = parse_flexible_date(str(args["to"]))
    except ValueError as exc:
        raise ToolError("invalid_request", str(exc))

    if from_date and to_date and from_date > to_date:
        raise ToolError("invalid_request", "'from' date cannot be after 'to' date.")

    entries = []
    for entry in store.progress_logs:
        if entry["student_id"] != sid:
            continue
        entry_date = date.fromisoformat(entry["date"])
        if from_date and entry_date < from_date:
            continue
        if to_date and entry_date > to_date:
            continue
        entries.append(
            {
                "log_id": entry["log_id"],
                "student_id": entry["student_id"],
                "date": entry["date"],
                "text": entry["text"],
            }
        )

    entries.sort(key=lambda item: (item["date"], item["log_id"]))
    return {"entries": entries}


def _tokenize(text: str) -> List[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    filtered = [w for w in words if w not in STOPWORDS]
    return filtered or words


def search_faqs(store: DataStore, caller_id: str, role: str, args: Dict[str, Any]) -> Dict[str, Any]:
    _, norm_role, _ = resolve_caller(store, caller_id, role)
    query = args.get("query")
    if not query or not isinstance(query, str) or not query.strip():
        raise ToolError("invalid_request", "query is required and must be a non-empty string.")

    norm_query = " ".join(query.lower().split())
    q_tokens = set(_tokenize(norm_query))

    # Deduplicate conflicting policies with the same question, keeping the latest updated_at.
    latest_by_question: Dict[str, Dict[str, Any]] = {}
    for faq in store.faqs:
        if faq.get("audience") == "internal" and norm_role != "coach":
            continue
        q_key = " ".join(faq["question"].lower().split())
        existing = latest_by_question.get(q_key)
        if not existing or faq["updated_at"] > existing["updated_at"]:
            latest_by_question[q_key] = faq

    scored: List[tuple] = []
    for faq in latest_by_question.values():
        q_text = faq["question"].lower()
        a_text = faq["answer"].lower()
        c_text = faq.get("category", "").lower()

        q_words = set(_tokenize(q_text))
        a_words = set(_tokenize(a_text))
        c_words = set(_tokenize(c_text))

        score = 0
        if norm_query in q_text:
            score += 10
        score += 3 * len(q_tokens & q_words)
        score += 1 * len(q_tokens & (a_words | c_words))

        if score > 0:
            scored.append((score, faq["updated_at"], faq))

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    results = [
        {
            "faq_id": item[2]["faq_id"],
            "question": item[2]["question"],
            "answer": item[2]["answer"],
            "updated_at": item[2]["updated_at"],
        }
        for item in scored
    ]
    return {"results": results}


def reschedule_session(store: DataStore, caller_id: str, role: str, args: Dict[str, Any]) -> Dict[str, Any]:
    norm_caller, norm_role, allowed = resolve_caller(store, caller_id, role)
    session_id = args.get("session_id")
    new_dt_raw = args.get("new_datetime")

    if not session_id or not isinstance(session_id, str) or not session_id.strip():
        raise ToolError("invalid_request", "session_id is required.")
    if not new_dt_raw or not isinstance(new_dt_raw, str) or not new_dt_raw.strip():
        raise ToolError("invalid_request", "new_datetime is required.")

    norm_sess_id = session_id.strip().upper()
    sess = store.sessions.get(norm_sess_id)
    if not sess:
        raise ToolError("not_found", f"Session {norm_sess_id} not found.")

    sid = sess["student_id"]
    if sid not in allowed:
        raise ToolError("forbidden", f"Caller {norm_caller} ({norm_role}) cannot modify session {norm_sess_id}.")

    student = store.students.get(sid)
    if student and student.get("status") != "active":
        raise ToolError("invalid_request", f"Student {sid} is currently {student.get('status')}; sessions cannot be rescheduled.")

    if sess["status"] != "scheduled":
        raise ToolError("invalid_request", f"Session {norm_sess_id} has status '{sess['status']}' and cannot be rescheduled.")

    current_start = parse_iso_ist(sess["start"])
    if current_start < store.now:
        raise ToolError("invalid_request", f"Session {norm_sess_id} is already in the past and cannot be rescheduled.")

    if current_start - store.now < MIN_RESCHEDULE_NOTICE:
        raise ToolError("invalid_request", "Sessions require at least 12 hours' notice to reschedule.")

    try:
        new_dt = parse_iso_ist(new_dt_raw)
    except ValueError:
        raise ToolError("invalid_request", f"Invalid new_datetime format: {new_dt_raw!r}. Use ISO 8601.")

    if new_dt <= store.now:
        raise ToolError("invalid_request", "new_datetime must be in the future.")

    if WINTER_BREAK_START <= new_dt.date() <= WINTER_BREAK_END:
        raise ToolError("invalid_request", "No sessions can be scheduled during winter break (30 Dec to 3 Jan).")

    month_key = (sid, store.now.strftime("%Y-%m"))
    if store.reschedule_counts.get(month_key, 0) >= MAX_RESCHEDULES_PER_MONTH:
        raise ToolError("invalid_request", f"Student {sid} has reached the limit of {MAX_RESCHEDULES_PER_MONTH} reschedules this month.")

    old_start = sess["start"]
    sess["start"] = new_dt.isoformat()
    store.reschedule_counts[month_key] = store.reschedule_counts.get(month_key, 0) + 1

    store.append_action(
        "reschedule_session",
        norm_caller,
        norm_role,
        {
            "session_id": norm_sess_id,
            "student_id": sid,
            "old_datetime": old_start,
            "new_datetime": sess["start"],
        },
    )
    return {"session": _format_session(sess)}


def escalate_to_coach(store: DataStore, caller_id: str, role: str, args: Dict[str, Any]) -> Dict[str, Any]:
    norm_caller, norm_role, sid = require_student_access(store, caller_id, role, args.get("student_id"))
    reason = args.get("reason")
    summary = args.get("summary")

    if not reason or not isinstance(reason, str) or not reason.strip():
        raise ToolError("invalid_request", "reason is required and must be a non-empty string.")
    if not summary or not isinstance(summary, str) or not summary.strip():
        raise ToolError("invalid_request", "summary is required and must be a non-empty string.")

    coach_id = store.students[sid]["coach_id"]
    task_id = store.next_task_id()
    task = {
        "task_id": task_id,
        "student_id": sid,
        "coach_id": coach_id,
        "reason": reason.strip(),
    }
    store.append_action(
        "escalate_to_coach",
        norm_caller,
        norm_role,
        {**task, "summary": summary.strip()},
    )
    return {"task": task}


def log_feedback(store: DataStore, caller_id: str, role: str, args: Dict[str, Any]) -> Dict[str, Any]:
    norm_caller, norm_role, sid = require_student_access(store, caller_id, role, args.get("student_id"))
    text = args.get("text")
    if not text or not isinstance(text, str) or not text.strip():
        raise ToolError("invalid_request", "text is required and must be a non-empty string.")

    feedback_id = store.next_feedback_id()
    feedback = {
        "feedback_id": feedback_id,
        "student_id": sid,
    }
    store.append_action(
        "log_feedback",
        norm_caller,
        norm_role,
        {**feedback, "text": text.strip()},
    )
    return {"feedback": feedback}


TOOL_HANDLERS: Dict[str, Callable[[DataStore, str, str, Dict[str, Any]], Dict[str, Any]]] = {
    "list_students": list_students,
    "get_roadmap": get_roadmap,
    "list_sessions": list_sessions,
    "get_progress": get_progress,
    "search_faqs": search_faqs,
    "reschedule_session": reschedule_session,
    "escalate_to_coach": escalate_to_coach,
    "log_feedback": log_feedback,
}
