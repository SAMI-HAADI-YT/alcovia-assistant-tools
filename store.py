"""In-memory data store, messy-data normalization, action logging, and reset."""

from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

IST = timezone(timedelta(hours=5, minutes=30))


def parse_iso_ist(value: str) -> datetime:
    """Parse an ISO-8601 datetime string (including trailing 'Z') and convert to IST."""
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)
    return dt.astimezone(IST)


def parse_flexible_date(value: str) -> date:
    """Parse 'YYYY-MM-DD' or 'DD/MM/YYYY' into a date object."""
    text = value.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Invalid date format: {value!r}")


class DataStore:
    """Holds mutable runtime state loaded from data/ and logs actions to actions_log.jsonl."""

    def __init__(self, base_dir: Optional[Path] = None) -> None:
        self.base_dir = base_dir or Path(__file__).resolve().parent
        self.data_dir = self.base_dir / "data"
        self.actions_log_path = self.base_dir / "actions_log.jsonl"
        self.reset(clear_log=False)

    def _load_json(self, filename: str) -> Any:
        return json.loads((self.data_dir / filename).read_text(encoding="utf-8"))

    def reset(self, clear_log: bool = True) -> None:
        """Restore original dataset from disk and optionally clear actions_log.jsonl."""
        meta = self._load_json("meta.json")
        self.now: datetime = parse_iso_ist(meta["now"])

        raw_students = self._load_json("students.json")
        self.students: Dict[str, Dict[str, Any]] = {}
        for s in raw_students:
            sid = s["student_id"].strip().upper()
            cleaned = dict(s)
            cleaned["student_id"] = sid
            cleaned["name"] = " ".join(s["name"].split()).title()
            self.students[sid] = cleaned

        raw_parents = self._load_json("parents.json")
        self.parents: Dict[str, Dict[str, Any]] = {
            p["parent_id"].strip().upper(): {
                **p,
                "parent_id": p["parent_id"].strip().upper(),
                "student_ids": [sid.strip().upper() for sid in p.get("student_ids", [])],
            }
            for p in raw_parents
        }

        raw_coaches = self._load_json("coaches.json")
        self.coaches: Dict[str, Dict[str, Any]] = {
            c["coach_id"].strip().upper(): {
                **c,
                "coach_id": c["coach_id"].strip().upper(),
                "student_ids": [sid.strip().upper() for sid in c.get("student_ids", [])],
            }
            for c in raw_coaches
        }

        raw_roadmaps = self._load_json("roadmaps.json")
        self.roadmaps: Dict[str, Dict[str, Any]] = {
            r["student_id"].strip().upper(): r for r in raw_roadmaps
        }

        raw_sessions = self._load_json("sessions.json")
        self.sessions: Dict[str, Dict[str, Any]] = {}
        for sess in raw_sessions:
            sess_id = sess["session_id"].strip().upper()
            if sess_id in self.sessions:
                continue  # Deduplicate duplicate session rows (e.g. S057)
            item = dict(sess)
            item["session_id"] = sess_id
            item["student_id"] = sess["student_id"].strip().upper()
            item["start"] = parse_iso_ist(sess["start"]).isoformat()
            self.sessions[sess_id] = item

        raw_logs = self._load_json("progress_logs.json")
        self.progress_logs: List[Dict[str, Any]] = []
        for entry in raw_logs:
            norm_date = parse_flexible_date(entry["date"]).isoformat()
            self.progress_logs.append(
                {
                    "log_id": entry["log_id"].strip(),
                    "student_id": entry["student_id"].strip().upper(),
                    "date": norm_date,
                    "text": entry["text"],
                    "logged_by": entry.get("logged_by"),
                }
            )

        self.faqs: List[Dict[str, Any]] = self._load_json("faqs.json")

        self.reschedule_counts: Dict[Tuple[str, str], int] = {}
        self.task_counter = 0
        self.feedback_counter = 0

        if clear_log:
            self.actions_log_path.write_text("", encoding="utf-8")

    def append_action(self, tool: str, caller_id: str, role: str, payload: Dict[str, Any]) -> None:
        """Append a successful action entry as a JSON line to actions_log.jsonl."""
        record = {
            "timestamp": self.now.isoformat(),
            "tool": tool,
            "caller_id": caller_id,
            "role": role,
            **payload,
        }
        with self.actions_log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def next_task_id(self) -> str:
        self.task_counter += 1
        return f"T-{self.task_counter:04d}"

    def next_feedback_id(self) -> str:
        self.feedback_counter += 1
        return f"FB-{self.feedback_counter:04d}"
