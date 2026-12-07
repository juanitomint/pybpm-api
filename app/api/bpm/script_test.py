"""FastAPI router for ad-hoc script testing.

POST /bpm/test/run_script — execute a script against live case data via the
morty runtime (in-process, ``import morty``). Nothing is persisted and no
tokens advance: this is a dry run used by the case manager's "test script"
dialog.

Client contract (Ext.Ajax.request):
- Query params: ``idwf``, ``idcase``
- JSON body: ``{ "code": "<script>" }``
- Reply: ``{ "result", "output", "data" }`` — the dialog displays ``result``.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_user
from app.models.case import BpmCase
from app.models.user import User
from app.schemas.script_test import RunScriptRequest
from app.services.runtime_service import (
    ScriptData,
    ScriptRuntimeError,
    ScriptRuntimeService,
)
from extensions import get_async_db

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/bpm/test", tags=["script-test"])


@router.post("/run_script")
async def run_script(
    idwf: str,
    idcase: str,
    body: RunScriptRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
):
    """Execute ``body.code`` against the case's live data (dry run).

    The script receives the injected ``data`` object per §1.2.2
    (case_id, idwf, variables, metadata) and may mutate it; a
    top-level ``result`` variable sets the outcome value shown in the dialog.

    Args:
        idwf: Workflow/model identifier (query param)
        idcase: Case instance identifier (query param)
        body: JSON body with the script code to execute

    Returns:
        ``{"result": <display text>, "output": <stdout>, "data": <injected data>}``

    Raises:
        HTTPException: 404 if the case does not exist, 500 if the script fails.
    """
    case = (
        await db.execute(
            select(BpmCase).where(BpmCase.idcase == idcase, BpmCase.idwf == idwf)
        )
    ).scalar_one_or_none()
    if case is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Case '{idcase}' not found in workflow '{idwf}'",
        )

    case_data = ScriptData(
        case_id=idcase,
        idwf=idwf,
        variables=case.data or {},
        metadata={},
    )

    try:
        reply = await ScriptRuntimeService().execute(body.code, case_data.to_payload())
    except ScriptRuntimeError as err:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(err)
        ) from err

    if reply is None:  # empty script — nothing executed
        return {"result": "", "output": ""}

    outcome = reply.get("result")
    result_text = str(outcome) if outcome is not None else reply.get("output", "")
    logger.debug("Test script run for case %s/%s", idwf, idcase)
    return {
        "result": result_text,
        "output": reply.get("output", ""),
        "data": reply.get("data"),
    }
