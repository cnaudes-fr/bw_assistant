"""
Cartography routes — /cartography/*
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from server.services import cartography_service

router = APIRouter()


# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------

class ObjectsRequest(BaseModel):
    lang:         str             = "E"
    object_types: Optional[list[str]] = None  # e.g. ["ADSO", "HCPR"] — None = all


class ScanDescendingRequest(BaseModel):
    object_name: str


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post("/ping")
def ping():
    """Test the RFC connection to the SAP BW system."""
    try:
        return cartography_service.ping_sap()
    except Exception as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.get("/objects")
def get_objects(lang: str = "E"):
    """Return all BW objects (ADSO, HCPR, CUBE, RSDS, …)."""
    try:
        return cartography_service.list_objects(lang=lang)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/objects")
def post_objects(req: ObjectsRequest):
    """Return BW objects with optional type filter and language."""
    try:
        return cartography_service.list_objects(
            lang=req.lang,
            object_types=req.object_types,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/scan")
def full_scan(lang: str = "E"):
    """
    Run a full cartography scan.
    Returns objects, flows and field-level mapping.
    Warning: this call can take several minutes on large BW systems.
    """
    try:
        return cartography_service.full_scan(lang=lang)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/scan-descending")
def scan_descending(req: ScanDescendingRequest):
    """
    Return the full descending data lineage tree for a given HCPR or ADSO.
    Requires ZAOSAPCON function group installed on the SAP system.
    """
    try:
        return cartography_service.scan_descending_tree(req.object_name)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
