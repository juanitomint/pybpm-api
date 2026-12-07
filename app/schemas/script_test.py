"""Pydantic v2 schemas for the script test API.

Endpoint: POST /bpm/test/run_script in `app/api/bpm/script_test.py`.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class RunScriptRequest(BaseModel):
    """POST /bpm/test/run_script — ad-hoc script to execute against a case.

    Sent by the case manager's "test script" dialog as ``jsonData``;
    ``idwf``/``idcase`` travel as query params alongside it.
    """

    code: str = Field(
        default="",
        description="Script source to execute (empty string is a no-op)",
    )
