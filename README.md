# Alcovia Assistant Tool Layer

FastAPI HTTP service exposing the eight assistant tools (`GET /tools`, `POST /tools/{tool_name}`, `POST /reset`) with centralized RBAC privacy checks, messy-data normalization, and JSONL action logging.

## Quick Start

```bash
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000
```

Run tests:

```bash
pytest -v
```

## What We Found in `data/`

1. **Messy identifiers & text:** `ST011` is stored as `" aarav khanna"` (leading space + lowercase) alongside `ST003` (`Aarav Mehta`) under coach `C02`; `L010` in `progress_logs.json` uses lowercase `"st003"`.
2. **Mixed date & timezone formats:** `progress_logs.json` mixes `YYYY-MM-DD` with `DD/MM/YYYY` (`L006`, `L023`, `L042`). `sessions.json` mixes `+05:30` IST with `Z` UTC (`S007`, `S008`).
3. **Duplicate & stale records:** `S057` appears twice in `sessions.json`. `S006` has a past start time (`2026-12-15`) but stale status `"scheduled"`. `S009` is `"cancelled"`. `ST015` (joined `2026-12-14`) has no roadmap yet.
4. **Sensitive internal data:** `sessions.json` has `internal_note` fields (including a prompt-injection string in `S010` and a private family note in `S012`). `faqs.json` has `audience: "internal"` entries (`F020`, `F021`).
5. **Conflicting policy FAQs:** `F002` vs `F017` (reschedule notice/limit) and `F003` vs `F018` (refunds) share questions with different `updated_at` dates.

## Key Decisions & Assumptions

- **Centralized Privacy (`auth.py`):** Every student-scoped call validates `caller_id` + `role` (`teen` = self, `parent` = linked `student_ids`, `coach` = assigned `student_ids`). Unauthorized or unknown callers receive `forbidden`.
- **No `internal_note` leakage:** `list_sessions` and `reschedule_session` only expose `summary_for_family` as `summary`.
- **Time & Normalization (`store.py`):** All comparisons use `meta.json` (`now = 2026-12-21T10:00:00+05:30`) in IST; UTC `Z` timestamps and `DD/MM/YYYY` dates are normalized on load, and duplicate `S057` is deduplicated.
- **Session & Reschedule Rules (`tools.py`):** `upcoming` requires `status == "scheduled"` and `start >= now` (excluding `S006` and `S009`). Rescheduling enforces active student status (`ST013` paused is refused), `>= 12h` notice (`S007` refused), winter break blackout (`2026-12-30` to `2027-01-03`), and max 3 reschedules per month.
- **FAQs:** Internal FAQs are hidden from `teen`/`parent`; duplicate questions keep the newest `updated_at` (`F017`, `F018`).
- **Action Persistence:** `reschedule_session`, `escalate_to_coach`, and `log_feedback` append to `actions_log.jsonl`; `POST /reset` restores original `data/*.json` state and clears the log.
