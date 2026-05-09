"""
BW Assistant — FastAPI server.

Exposes the BW Cartography and BW Agent capabilities as a REST API
consumed by the Eclipse plugin (or any HTTP client).

Start
-----
    uvicorn server.main:app --reload --port 8765

Endpoints
---------
    GET  /health                    Server health check
    POST /cartography/ping          Test SAP RFC connection
    GET  /cartography/objects       List all BW objects
    POST /cartography/scan          Full cartography scan
    POST /cartography/scan-descending  Descending lineage for one object
    POST /assistant/ask             Ask Claude about BW metadata
"""
from __future__ import annotations

import ctypes
import logging
import sys
from pathlib import Path

# Pre-load SAP NW RFC SDK libraries before pyrfc is imported.
# Order matters: ICU first, then sapucum, then sapnwrfc.
_SAP_LIB_DIR = Path("/usr/local/sap/nwrfcsdk/nwrfcsdk/lib")
for _lib in (
    "libicudata57.dylib",
    "libicuuc57.dylib",
    "libicui18n57.dylib",
    "libsapucum.dylib",
    "libsapnwrfc.dylib",
):
    _lib_path = _SAP_LIB_DIR / _lib
    if _lib_path.exists():
        try:
            ctypes.CDLL(str(_lib_path))
            print(f"[SAP] Loaded {_lib}")
        except OSError as e:
            print(f"[SAP] Failed to load {_lib}: {e}")

import yaml
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

# Make sure local packages are importable
ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bw_cartography" / "src"))

from server.routes.cartography import router as cartography_router
from server.routes.assistant import router as assistant_router

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
def _load_config() -> dict:
    path = ROOT / "bw_cartography" / "config" / "config.yaml"
    with open(path) as f:
        return yaml.safe_load(f)

# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------
app = FastAPI(
    title="BW Assistant API",
    description="REST API for SAP BW Cartography and AI-powered BW Assistant",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],       # restrict in production
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(cartography_router, prefix="/cartography", tags=["Cartography"])
app.include_router(assistant_router,   prefix="/assistant",   tags=["Assistant"])


@app.get("/health", tags=["Health"])
def health():
    return {"status": "ok", "version": "1.0.0"}


@app.on_event("startup")
def on_startup():
    try:
        config = _load_config()
        logger.info(
            "BW Assistant server started — SAP host: %s / client: %s",
            config["sap"]["rfc"].get("ashost", "?"),
            config["sap"]["rfc"].get("client", "?"),
        )
    except Exception as e:
        logger.warning("Could not read config at startup: %s", e)
