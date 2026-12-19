"""FastAPI HTTP service for the Alcovia assistant tool layer."""

from fastapi import FastAPI
from auth import ToolError
from schemas import TOOL_DEFINITIONS, ToolRequest, error_response, ok_response
from store import DataStore
from tools import TOOL_HANDLERS

app = FastAPI(
    title="Alcovia Assistant Tool Layer",
    description="HTTP tool service with strict privacy, data normalization, and action logging.",
    version="1.0.0",
)

store = DataStore()


@app.get("/tools")
def get_tools():
    """Return tool definitions and JSON schemas for an LLM tool-caller."""
    return TOOL_DEFINITIONS


@app.post("/tools/{tool_name}")
def call_tool(tool_name: str, request: ToolRequest):
    """Execute a named tool on behalf of an authenticated caller."""
    handler = TOOL_HANDLERS.get(tool_name)
    if not handler:
        return error_response("not_found", f"Unknown tool: {tool_name}")

    try:
        data = handler(store, request.caller_id, request.role, request.args)
        return ok_response(data)
    except ToolError as exc:
        return error_response(exc.code, exc.message)


@app.post("/reset")
def reset_state():
    """Restore the original dataset and clear actions_log.jsonl."""
    store.reset(clear_log=True)
    return {"ok": True}
