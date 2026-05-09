"""
Assistant routes — /assistant/*
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from server.services import agent_service

router = APIRouter()


# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------

class AskRequest(BaseModel):
    question: str
    history:  Optional[list[dict]] = None   # multi-turn conversation history


class AskResponse(BaseModel):
    answer:  str
    history: list[dict]


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post("/ask", response_model=AskResponse)
def ask(req: AskRequest):
    """
    Send a natural-language question to the Claude-powered BW Agent.
    Supports multi-turn conversations via the history field.

    Example request:
        {
            "question": "List all ADSOs in the Finance area",
            "history":  []
        }
    """
    try:
        result = agent_service.ask(
            question=req.question,
            conversation_history=req.history,
        )
        return AskResponse(
            answer=result["answer"],
            history=result["history"],
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
