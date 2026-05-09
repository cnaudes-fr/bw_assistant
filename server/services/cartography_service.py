"""
CartographyService — wraps bw_cartography for use by the FastAPI routes.
Manages a single shared RFC connection per server lifetime.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Optional

import yaml

ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(ROOT / "bw_cartography" / "src"))

from bw_cartography.connection.rfc_client import RFCClient
from bw_cartography.acquisition import bw_apis
from bw_cartography.acquisition.table_reader import read_advanced_dsos, read_composite_providers
from bw_cartography.scanner.flow_scanner import build_indexes, scan_descending

logger = logging.getLogger(__name__)


def _load_config() -> dict:
    path = ROOT / "bw_cartography" / "config" / "config.yaml"
    with open(path) as f:
        return yaml.safe_load(f)


def _get_rfc() -> RFCClient:
    config = _load_config()
    rfc = RFCClient(config["sap"]["rfc"])
    rfc.connect()
    return rfc


# ---------------------------------------------------------------------------
# Public service functions
# ---------------------------------------------------------------------------

def ping_sap() -> dict:
    """Test the RFC connection and return connector info."""
    rfc = _get_rfc()
    try:
        result = bw_apis.ping(rfc)
        return {
            "connected": result.get("EV_OK") == "X",
            "version":   result.get("EV_VERSION", ""),
            "system_id": result.get("EV_SYSTEM_ID", ""),
            "client":    result.get("EV_CLIENT", ""),
            "release":   result.get("EV_SAP_RELEASE", ""),
            "user":      result.get("EV_RFC_USER", ""),
            "messages":  [
                {"type": m.get("MSGTYPE", ""), "text": m.get("MSGTEXT", "")}
                for m in result.get("ET_MSG", [])
            ],
        }
    finally:
        rfc.disconnect()


def list_objects(lang: str = "E", object_types: Optional[list[str]] = None) -> list[dict]:
    """Return BW objects, optionally filtered by type."""
    rfc = _get_rfc()
    try:
        result = []
        if bw_apis.is_available(rfc):
            objects, _ = bw_apis.get_objects(rfc, lang=lang)
            for obj in objects:
                obj_type = getattr(obj, "OBJTYP", "").strip()
                if object_types and obj_type not in object_types:
                    continue
                result.append({
                    "name":        getattr(obj, "OBJNM", "").strip(),
                    "type":        obj_type,
                    "description": (getattr(obj, "OBJDESC", "") or "").strip(),
                    "infoarea":    (getattr(obj, "INFOAREA", "") or "").strip(),
                    "ext_hana":    getattr(obj, "EXT_HANA", "") == "X",
                    "obj_vers":    (getattr(obj, "OBJ_VERS", "") or "").strip(),
                })
        else:
            rows = read_advanced_dsos(rfc) + read_composite_providers(rfc)
            for row in rows:
                obj_type = row.get("OBJTYP", "").strip()
                if object_types and obj_type not in object_types:
                    continue
                result.append({
                    "name":        row.get("OBJNM", "").strip(),
                    "type":        obj_type,
                    "description": row.get("OBJDESC", "").strip(),
                    "infoarea":    row.get("INFOAREA", "").strip(),
                    "ext_hana":    False,
                    "obj_vers":    "",
                })
        logger.info("list_objects: %d objects returned", len(result))
        return result
    finally:
        rfc.disconnect()


def full_scan(lang: str = "E") -> dict:
    """Run a full cartography scan — objects + flows + mapping."""
    rfc = _get_rfc()
    try:
        if not bw_apis.is_available(rfc):
            raise RuntimeError("ZAOSAPCON function group not available on this system.")

        objects, obj_fields = bw_apis.get_objects(rfc, lang=lang)
        flows                = bw_apis.get_flows(rfc)
        map_7x, map_3x_ts, map_3x_up = bw_apis.get_mapping(rfc)

        logger.info(
            "full_scan complete — objects=%d  flows=%d  mapping_7x=%d",
            len(objects), len(flows), len(map_7x),
        )
        return {
            "objects":      [o.__dict__ for o in objects],
            "obj_fields":   obj_fields,
            "flows":        [f.__dict__ for f in flows],
            "mapping_7x":   map_7x,
            "mapping_3x_ts": map_3x_ts,
            "mapping_3x_up": map_3x_up,
        }
    finally:
        rfc.disconnect()


def scan_descending_tree(object_name: str) -> dict:
    """Return the full descending lineage tree for a given HCPR or ADSO."""
    rfc = _get_rfc()
    try:
        if not bw_apis.is_available(rfc):
            raise RuntimeError("ZAOSAPCON function group not available on this system.")

        objects, obj_fields = bw_apis.get_objects(rfc, lang="E")
        flows               = bw_apis.get_flows(rfc)
        map_7x, _, map_3x_up = bw_apis.get_mapping(rfc)

        obj_index, fields_by_parent, flows_by_target, map_by_tranid, map_by_updid = \
            build_indexes(objects, obj_fields, flows, map_7x, map_3x_up)

        tree = scan_descending(
            object_name,
            obj_index, fields_by_parent, flows_by_target,
            map_by_tranid, map_by_updid,
        )
        logger.info("scan_descending_tree: %s — done", object_name)
        return tree
    finally:
        rfc.disconnect()
