"""
Step 4a – Relationship / Flow Builder  (≙ GET_SOURCE_TARGET + GET_FLOW_LOADING_DETAILS)

Builds the full data-flow graph by:
1. Loading all Transformations (RSTRAN) and resolving source→target pairs.
2. Loading all Update Rules (RSUPDINFO) with InfoSource mapping (3.x flows).
3. Merging with the structural flows already collected by object_scanner.
4. Filtering out "ghost" flows whose source system is not in RSBASIDOC.
5. Handling special cases:
   - Export DataSources (name starts with '8') → link DSO/Cube → DS
   - 3.x InfoSource → Cube flows via RSISOSMAP
   - Open Hub → file / table (already in structural flows)
   - HANA view → DataSource ODP links

Returns a deduplicated list[FlowRecord].
"""
import logging
from typing import Optional

from ..acquisition import table_reader as tr
from ..connection.rfc_client import RFCClient
from ..models.types import FlowRecord, ObjectRecord, ObjectType, LinkType

logger = logging.getLogger(__name__)


def build_flows(
    rfc: RFCClient,
    objects: list[ObjectRecord],
    structural_flows: list[FlowRecord],
) -> list[FlowRecord]:
    """
    Build the complete relationship list.

    Parameters
    ----------
    rfc              : open RFCClient
    objects          : output of object_scanner.scan_objects()
    structural_flows : virtual links already produced by the scanner

    Returns
    -------
    list[FlowRecord]  — deduplicated, all link types merged
    """
    flows: list[FlowRecord] = list(structural_flows)

    # Index objects for fast type look-up
    obj_type: dict[str, str] = {obj.OBJNM: obj.OBJTYP for obj in objects}

    # ------------------------------------------------------------------
    # 1. Known source systems (used to filter ghost flows)
    # ------------------------------------------------------------------
    known_source_systems = set(tr.read_source_systems(rfc))
    logger.debug("Known source systems: %s", known_source_systems)

    def is_valid_logsys(logsys: str) -> bool:
        return (not logsys) or (logsys in known_source_systems)

    # ------------------------------------------------------------------
    # 2. Update Rules (3.x flows)  →  RSUPDINFO + RSISOSMAP + RSIS
    # ------------------------------------------------------------------
    update_rules = tr.read_update_rules(rfc)
    logger.info("Processing %d update rules…", len(update_rules))

    # Clean up infocube name (strip "$..." suffix if present)
    for ur in update_rules:
        ic = ur.get("INFOCUBE", "")
        if "$" in ic:
            ur["INFOCUBE"] = ic[: ic.index("$")]

    # Deduplicate update rules
    seen_ur: set[tuple] = set()
    deduped_ur = []
    for ur in update_rules:
        key = (ur["UPDID"], ur["LOGSYS"], ur["OLTPSOURCE"])
        if key not in seen_ur:
            seen_ur.add(key)
            deduped_ur.append(ur)
    update_rules = deduped_ur

    for ur in update_rules:
        if not is_valid_logsys(ur.get("LOGSYS", "")):
            continue  # ghost flow

        oltpsource = ur.get("OLTPSOURCE", "")
        infocube = ur.get("INFOCUBE", "")
        isource = ur.get("ISOURCE", "")
        comstru = ur.get("COMSTRU", "")
        logsys = ur.get("LOGSYS", "")
        updid = ur.get("UPDID", "")

        if oltpsource:
            # Link 1: DataSource → InfoSource (COMSTRU)
            if comstru:
                flows.append(FlowRecord(
                    OBJNM_SRC=oltpsource, SRC_LOGSYS=logsys,
                    OLTPSOURCE=oltpsource,
                    SOURCETYPE=ObjectType.RSDS,
                    OBJ_TGT=comstru, TARGETTYPE=ObjectType.ISFS,
                    UPDID=updid, LINK_TYPE=LinkType.LOADING,
                ))

            # Link 2: InfoSource (COMSTRU) → DataTarget (INFOCUBE)
            tgt_type = obj_type.get(infocube, ObjectType.CUBE)
            flows.append(FlowRecord(
                OBJNM_SRC=comstru or isource, SRC_LOGSYS=logsys,
                OLTPSOURCE=oltpsource,
                SOURCETYPE=ObjectType.ISFS,
                OBJ_TGT=infocube, TARGETTYPE=tgt_type,
                UPDID=updid, LINK_TYPE=LinkType.LOADING,
            ))

            # Link 3: Export DataSource (starts with '8') → DSO/Cube back-link
            if oltpsource.startswith("8"):
                src_name = oltpsource[1:]  # strip leading '8'
                src_type = obj_type.get(src_name, ObjectType.CUBE)
                flows.append(FlowRecord(
                    OBJNM_SRC=src_name, SOURCETYPE=src_type,
                    OBJ_TGT=oltpsource, TARGETTYPE=ObjectType.RSDS,
                    UPDID=updid, LINK_TYPE=LinkType.LOADING,
                ))

    # ------------------------------------------------------------------
    # 3. Transformations (7.x flows)  →  RSTRAN
    # ------------------------------------------------------------------
    transformations = tr.read_transformations(rfc)
    logger.info("Processing %d transformations…", len(transformations))

    seen_trfn: set[str] = set()
    for trfn in transformations:
        tranid = trfn.get("TRANID", "")
        if tranid in seen_trfn:
            continue
        seen_trfn.add(tranid)

        src_name = trfn.get("SOURCENAME", "")
        src_type = trfn.get("SOURCETYPE", "")
        src_sub = trfn.get("SOURCESUBTYPE", "")
        tgt_name = trfn.get("TARGETNAME", "")
        tgt_type = obj_type.get(tgt_name, trfn.get("TARGETTYPE", ""))

        # Refine source type for InfoObject attributes / texts
        if src_type == "IOBJ" and src_sub == "ATTR":
            src_type = "IOBJA"
        elif src_type == "IOBJ" and src_sub == "TEXT":
            src_type = "IOBJT"

        # DataSource: name encodes DS(30) + LogSys(10)
        oltpsource = ""
        logsys = ""
        if src_type == ObjectType.RSDS and src_name:
            oltpsource = src_name[:30].strip()
            logsys = src_name[30:40].strip()

        if not is_valid_logsys(logsys):
            continue

        flows.append(FlowRecord(
            OBJNM_SRC=src_name[:60],
            SRC_LOGSYS=logsys,
            OLTPSOURCE=oltpsource,
            SOURCETYPE=src_type,
            OBJ_TGT=tgt_name,
            TARGETTYPE=tgt_type,
            TRFNID=tranid,
            LINK_TYPE=LinkType.LOADING,
        ))

    # ------------------------------------------------------------------
    # 4. Old 3.x flows not linked via update rules
    #    (RSOLTPSOURCE type M / H / T → Master Data targets)
    # ------------------------------------------------------------------
    old_3x = rfc.read_table_all(
        "RSOLTPSOURCE",
        fields=["OLTPSOURCE", "LOGSYS", "ISOURCE", "TYPE"],
        where_clauses=["OBJVERS EQ 'A'"],
    )
    for row in old_3x:
        typ = row.get("TYPE", "")
        if typ not in ("M", "H", "T"):
            continue
        if not is_valid_logsys(row.get("LOGSYS", "")):
            continue
        flows.append(FlowRecord(
            OBJNM_SRC=row["OLTPSOURCE"],
            SRC_LOGSYS=row.get("LOGSYS", ""),
            OLTPSOURCE=row["OLTPSOURCE"],
            SOURCETYPE=ObjectType.RSDS,
            OBJ_TGT=row.get("ISOURCE", ""),
            TARGETTYPE=ObjectType.MD,
            LINK_TYPE=LinkType.LOADING,
        ))

    # ------------------------------------------------------------------
    # 5. Deduplicate all flows
    # ------------------------------------------------------------------
    seen_flows: set[tuple] = set()
    unique_flows: list[FlowRecord] = []
    for f in flows:
        key = (
            f.OBJNM_SRC, f.SRC_LOGSYS, f.OLTPSOURCE,
            f.SOURCETYPE, f.OBJ_TGT, f.TARGETTYPE,
            f.TRFNID, f.UPDID,
        )
        if key not in seen_flows:
            seen_flows.add(key)
            unique_flows.append(f)

    # Remove broken Open Hub flows (destination with no target)
    unique_flows = [
        f for f in unique_flows
        if not (f.SOURCETYPE == ObjectType.DEST and not f.OBJ_TGT)
    ]

    logger.info(
        "Flow build complete: %d unique flow records (from %d raw)",
        len(unique_flows), len(flows),
    )
    return unique_flows
