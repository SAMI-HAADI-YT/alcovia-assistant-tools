"""Centralized caller authentication and student-level authorization."""

from typing import Set, Tuple
from store import DataStore

VALID_ROLES = {"teen", "parent", "coach"}


class ToolError(Exception):
    """Domain error mapped directly to {'ok': False, 'error': {'code', 'message'}}."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def resolve_caller(store: DataStore, caller_id: str, role: str) -> Tuple[str, str, Set[str]]:
    """Validate caller_id and role and return (caller_id, role, allowed_student_ids)."""
    if not caller_id or not isinstance(caller_id, str):
        raise ToolError("forbidden", "Missing or invalid caller_id.")
    if not role or not isinstance(role, str) or role.strip().lower() not in VALID_ROLES:
        raise ToolError("invalid_request", f"Invalid role: {role!r}. Must be 'teen', 'parent', or 'coach'.")

    norm_id = caller_id.strip().upper()
    norm_role = role.strip().lower()

    if norm_role == "teen":
        if norm_id not in store.students:
            raise ToolError("forbidden", "Caller is not authorized.")
        return norm_id, norm_role, {norm_id}

    if norm_role == "parent":
        parent = store.parents.get(norm_id)
        if not parent:
            raise ToolError("forbidden", "Caller is not authorized.")
        return norm_id, norm_role, set(parent["student_ids"])

    coach = store.coaches.get(norm_id)
    if not coach:
        raise ToolError("forbidden", "Caller is not authorized.")
    return norm_id, norm_role, set(coach["student_ids"])


def require_student_access(store: DataStore, caller_id: str, role: str, student_id: Any) -> Tuple[str, str, str]:
    """Verify caller can access student_id and return (norm_caller_id, norm_role, norm_student_id)."""
    norm_caller, norm_role, allowed = resolve_caller(store, caller_id, role)
    if not student_id or not isinstance(student_id, str) or not student_id.strip():
        raise ToolError("invalid_request", "student_id is required and must be a non-empty string.")
    norm_student = student_id.strip().upper()
    if norm_student not in allowed or norm_student not in store.students:
        raise ToolError("forbidden", f"Caller {norm_caller} ({norm_role}) cannot access student {norm_student}.")
    return norm_caller, norm_role, norm_student
