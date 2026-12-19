"""Pydantic request/response schemas and LLM-facing tool definitions."""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class ToolRequest(BaseModel):
    """Envelope for POST /tools/{tool_name}."""

    caller_id: str = Field(..., description="Authenticated ID of the caller (e.g. ST001, P001, C01).")
    role: str = Field(..., description="Caller role: 'teen', 'parent', or 'coach'.")
    args: Dict[str, Any] = Field(default_factory=dict, description="Tool-specific arguments.")


class ErrorDetail(BaseModel):
    code: str
    message: str


class ToolResponse(BaseModel):
    ok: bool
    data: Optional[Dict[str, Any]] = None
    error: Optional[ErrorDetail] = None


def ok_response(data: Dict[str, Any]) -> Dict[str, Any]:
    return {"ok": True, "data": data}


def error_response(code: str, message: str) -> Dict[str, Any]:
    return {"ok": False, "error": {"code": code, "message": message}}


TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "list_students",
        "description": (
            "List the students that the authenticated caller is permitted to view or act for. "
            "For a teen, returns only themselves; for a parent, returns their linked child(ren); "
            "for a coach, returns their assigned students. Optionally filter by a case-insensitive "
            "substring of the student's name. Call this first when you need a student_id from a name. "
            "Errors: 'forbidden' if caller_id/role is invalid."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Optional full or partial student name to filter by (case-insensitive).",
                }
            },
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_roadmap",
        "description": (
            "Fetch a student's personal roadmap, including goals, milestones, statuses "
            "('done', 'in_progress', 'not_started'), and due dates. Use this to answer questions "
            "about what a student is working on or what is left on their roadmap. "
            "Errors: 'forbidden' if the caller cannot access this student; 'not_found' if the "
            "student has no roadmap yet; 'invalid_request' if student_id is missing."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "The student's unique ID (e.g., 'ST001').",
                }
            },
            "required": ["student_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_sessions",
        "description": (
            "List mentor sessions for a student, sorted by start time (earliest first). "
            "Optionally filter by status: 'upcoming' (scheduled sessions at or after now), "
            "'past' (completed or already-elapsed sessions), or omit for all sessions. "
            "Note: Cancelled sessions are excluded from 'upcoming' and 'past' filters. "
            "Errors: 'forbidden' if caller cannot access student_id; 'invalid_request' for invalid arguments."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "The student's unique ID (e.g., 'ST001').",
                },
                "status": {
                    "type": "string",
                    "enum": ["upcoming", "past"],
                    "description": "Optional filter: 'upcoming' or 'past'. Omit to return all sessions.",
                },
            },
            "required": ["student_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_progress",
        "description": (
            "Retrieve dated progress log entries for a student, sorted by date (earliest first). "
            "Optionally filter by an inclusive date range using 'from' and 'to' in YYYY-MM-DD format. "
            "Errors: 'forbidden' if caller cannot access student_id; 'invalid_request' if dates are "
            "malformed or 'from' is after 'to'."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "The student's unique ID (e.g., 'ST001').",
                },
                "from": {
                    "type": "string",
                    "description": "Optional inclusive start date in YYYY-MM-DD format.",
                },
                "to": {
                    "type": "string",
                    "description": "Optional inclusive end date in YYYY-MM-DD format.",
                },
            },
            "required": ["student_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "search_faqs",
        "description": (
            "Search Alcovia program FAQs for policies, schedules, payments, and support answers. "
            "Results are ranked by relevance with the most recently updated policy returned first. "
            "Internal operational FAQs are automatically excluded for teens and parents. "
            "Errors: 'forbidden' if caller is invalid; 'invalid_request' if query is empty."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Natural-language question or keywords to search FAQs.",
                }
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "reschedule_session",
        "description": (
            "Move an upcoming scheduled session to a new date and time. "
            "Enforces program rules: the student must be active (not paused), the session must be "
            "'scheduled' and in the future, at least 12 hours' notice is required before the current "
            "session start, each student can reschedule at most 3 times per calendar month, and the "
            "new time cannot fall during winter break (Dec 30 to Jan 3 inclusive) or in the past. "
            "Errors: 'not_found' if session_id does not exist; 'forbidden' if caller cannot act for "
            "that student; 'invalid_request' if any policy or datetime check fails."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "session_id": {
                    "type": "string",
                    "description": "The session ID to reschedule (e.g., 'S005').",
                },
                "new_datetime": {
                    "type": "string",
                    "description": "New start time in ISO 8601 format (e.g., '2026-12-28T17:30:00+05:30').",
                },
            },
            "required": ["session_id", "new_datetime"],
            "additionalProperties": False,
        },
    },
    {
        "name": "escalate_to_coach",
        "description": (
            "Create an escalation task for a student's assigned guidance coach (for example, "
            "mentor change requests, programme pauses, or urgent concerns). "
            "Errors: 'forbidden' if caller cannot act for student_id; 'invalid_request' if "
            "reason or summary is missing or empty."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "The student's unique ID (e.g., 'ST009').",
                },
                "reason": {
                    "type": "string",
                    "description": "Short category/reason for escalation (e.g., 'mentor_change', 'pause_request', 'support').",
                },
                "summary": {
                    "type": "string",
                    "description": "Clear, concise summary of what the caller asked for and relevant context.",
                },
            },
            "required": ["student_id", "reason", "summary"],
            "additionalProperties": False,
        },
    },
    {
        "name": "log_feedback",
        "description": (
            "Record feedback, praise, or a complaint about a session, workshop, or the programme "
            "for a student. Errors: 'forbidden' if caller cannot act for student_id; "
            "'invalid_request' if text is missing or empty."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "The student's unique ID (e.g., 'ST010').",
                },
                "text": {
                    "type": "string",
                    "description": "The feedback or complaint text to record.",
                },
            },
            "required": ["student_id", "text"],
            "additionalProperties": False,
        },
    },
]
