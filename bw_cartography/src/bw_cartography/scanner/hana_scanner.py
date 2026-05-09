"""
HANA View Scanner  (≙ ZBC_BW_SYST_CARTO_HANA)

Scans HANA Calculation Views and their dependency graph.
Requires a live HanaClient (direct HANA DB connection).

Returns:
    hana_objects : list[ObjectRecord]   — one per CalcView
    hana_flows   : list[FlowRecord]     — source→target links between views
"""
import logging
from typing import Optional

from ..connection.hana_client import HanaClient
from ..models.types import ObjectRecord, FlowRecord, ObjectType, LinkType

logger = logging.getLogger(__name__)


def scan_hana_views(
    hana: HanaClient,
    package_filter: str = "",
) -> tuple[list[ObjectRecord], list[FlowRecord]]:
    """
    List all active HANA Calculation Views and resolve their dependencies.

    Parameters
    ----------
    hana           : open HanaClient
    package_filter : optional LIKE pattern for PACKAGE_ID (e.g. ``'sap.bw%'``)

    Returns
    -------
    hana_objects : ObjectRecord list (OBJTYP = VIEW)
    hana_flows   : FlowRecord list (VIEW → VIEW dependencies)
    """
    hana_objects: list[ObjectRecord] = []
    hana_flows: list[FlowRecord] = []

    # ------------------------------------------------------------------
    # Step 1: list all active Calculation Views
    # ------------------------------------------------------------------
    logger.info("Listing HANA Calculation Views (package_filter=%r)…", package_filter)
    views = hana.list_calc_views(package_filter=package_filter)
    logger.info("Found %d HANA views", len(views))

    for v in views:
        obj = ObjectRecord(
            OBJNM=v.get("OBJECT_NAME", ""),
            VIEW_PACKAGE=v.get("PACKAGE_ID", ""),
            OBJTYP=ObjectType.VIEW,
            OBJSTAT="ACT",
            CHANGEDBY=v.get("ACTIVATED_BY", ""),
            CH_ON=_ts_to_date(v.get("ACTIVATED_AT", "")),
        )
        hana_objects.append(obj)

    # ------------------------------------------------------------------
    # Step 2: resolve dependencies for each view
    # ------------------------------------------------------------------
    logger.info("Resolving HANA view dependencies…")
    for v in views:
        pkg = v.get("PACKAGE_ID", "")
        name = v.get("OBJECT_NAME", "")
        try:
            deps = hana.get_calc_view_dependencies(pkg, name)
        except Exception as exc:
            logger.warning("Could not get deps for %s/%s: %s", pkg, name, exc)
            continue

        for dep in deps:
            flows_record = FlowRecord(
                OBJNM_SRC=dep.get("SOURCE_OBJ", ""),
                SOURCETYPE=_map_hana_type(dep.get("SOURCE_TYPE", "")),
                VIEW_PACKAGE_SRC=dep.get("SOURCE_PACKAGE", ""),
                OBJ_TGT=dep.get("TARGET_VIEW", ""),
                TARGETTYPE=ObjectType.VIEW,
                VIEW_PACKAGE_TGT=dep.get("TARGET_PACKAGE", ""),
                LINK_TYPE=LinkType.VIRTUAL,
            )
            hana_flows.append(flows_record)

    logger.info(
        "HANA scan complete: %d views, %d dependency links",
        len(hana_objects), len(hana_flows),
    )
    return hana_objects, hana_flows


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _ts_to_date(ts: str) -> str:
    """Convert 'YYYYMMDDHHMMSS' or 'YYYY-MM-DD …' to 'YYYYMMDD'."""
    if not ts:
        return ""
    ts = ts.replace("-", "").replace(" ", "").replace(":", "")
    return ts[:8]


def _map_hana_type(hana_type: str) -> str:
    """Map HANA SYS.OBJECT_DEPENDENCIES type codes to our vocabulary."""
    mapping = {
        "calculationview": ObjectType.VIEW,
        "analyticalview": ObjectType.VIEW,
        "attributeview": ObjectType.VIEW,
        "TABLE": "TABL",
        "VIEW": ObjectType.VIEW,
    }
    return mapping.get(hana_type, hana_type)


# ---------------------------------------------------------------------------
# FlowRecord needs two extra optional fields for HANA packages.
# We monkey-patch them here to avoid changing the core model.
# In production, add VIEW_PACKAGE_SRC / VIEW_PACKAGE_TGT to FlowRecord.
# ---------------------------------------------------------------------------
# (The dataclass is imported from models.types — extend it there if needed.)
setattr(FlowRecord, "VIEW_PACKAGE_SRC", "")
setattr(FlowRecord, "VIEW_PACKAGE_TGT", "")
