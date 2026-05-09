"""
Step 3 – Object Scanner  (≙ ZBC_BW_SYST_CARTO_OBJ)

Orchestrates all table reads, consolidates every object type into a single
object inventory list (T_OBJ_LIST) and generates the initial flow links
that are directly derivable from the object structure (query→cube,
ODS View→source, HANA view→DataSource, Open Hub→file/table, …).

Returns:
    objects : list[ObjectRecord]
    flows   : list[FlowRecord]   (structural / virtual links only)
"""
import logging
from dataclasses import asdict
from typing import Optional

from ..acquisition import table_reader as tr
from ..connection.rfc_client import RFCClient
from ..connection.hana_client import HanaClient
from ..models.types import ObjectRecord, FlowRecord, ObjectType, LinkType

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _cube_type_map(cubetype: str) -> str:
    mapping = {
        "B": ObjectType.CUBE,
        "M": ObjectType.MULT,
        "V": ObjectType.VIRT,
        "H": ObjectType.HYBD,
    }
    return mapping.get(cubetype, cubetype)


def _to_obj_record(**kwargs) -> ObjectRecord:
    rec = ObjectRecord()
    for k, v in kwargs.items():
        if hasattr(rec, k):
            setattr(rec, k, v or "")
    return rec


def _dedup(objects: list[ObjectRecord]) -> list[ObjectRecord]:
    """Remove duplicates by (OBJNM, OBJTYP)."""
    seen: set[tuple] = set()
    result = []
    for obj in objects:
        key = (obj.OBJNM, obj.OBJTYP)
        if key not in seen:
            seen.add(key)
            result.append(obj)
    return result


# ---------------------------------------------------------------------------
# History enrichment
# ---------------------------------------------------------------------------

def _enrich_with_history(objects: list[ObjectRecord], rfc: RFCClient) -> None:
    """Add CREATEDON/BY and CH_ON/BY from RSOTLOGOHISTORY (in-place)."""
    names = list({obj.OBJNM for obj in objects if obj.OBJNM})
    if not names:
        return

    history = tr.read_object_history(rfc, names)
    # Index: {objname: [(versno, date, user, trkorr), ...]}
    hist_map: dict[str, list] = {}
    for row in history:
        hist_map.setdefault(row["OBJNAME"], []).append(
            (int(row.get("OBJVERSNO") or 0), row.get("VERSDATE", ""),
             row.get("RESPUSER", ""), row.get("TRKORR", ""))
        )

    for hist_list in hist_map.values():
        hist_list.sort(key=lambda x: x[0])

    obj_idx: dict[str, ObjectRecord] = {obj.OBJNM: obj for obj in objects}
    for name, entries in hist_map.items():
        obj = obj_idx.get(name)
        if not obj:
            continue
        obj.CREATEDON = entries[0][1]
        obj.CREATEDBY = entries[0][2]
        obj.CH_ON = entries[-1][1]
        obj.CHANGEDBY = entries[-1][2]
        obj.TRKORR = entries[-1][3]


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def scan_objects(
    rfc: RFCClient,
    config: dict,
    hana: Optional[HanaClient] = None,
) -> tuple[list[ObjectRecord], list[FlowRecord]]:
    """
    Full object scan.

    Parameters
    ----------
    rfc    : open RFCClient
    config : the full loaded config dict
    hana   : optional open HanaClient (for ADSO XML_UI and HANA views)

    Returns
    -------
    objects : consolidated list of ObjectRecord
    flows   : list of FlowRecord for structural links discovered during scan
    """
    scan_cfg = config.get("scan", {})
    obj_filter: list[str] = scan_cfg.get("object_filter", [])
    date_from: str = scan_cfg.get("date_from", "").replace("-", "")
    date_to: str = scan_cfg.get("date_to", "").replace("-", "")
    lang: str = scan_cfg.get("language", "E")
    hana_schema: str = config.get("sap", {}).get("hana", {}).get("schema", "")

    objects: list[ObjectRecord] = []
    flows: list[FlowRecord] = []

    # ------------------------------------------------------------------
    # 1. InfoCubes / MultiProviders
    # ------------------------------------------------------------------
    for row in tr.read_infocubes(rfc, obj_filter, date_from, date_to, lang):
        obj = _to_obj_record(
            OBJNM=row["OBJNM"],
            OBJTYP=_cube_type_map(row["OBJTYP"]),
            OBJSTAT=row.get("OBJSTAT", ""),
            INFOAREA=row.get("INFOAREA", ""),
            EXT_HANA=row.get("EXT_HANA", ""),
            OBJDESC=row.get("OBJDESC", ""),
        )
        objects.append(obj)

    # ------------------------------------------------------------------
    # 2. Classic DSOs
    # ------------------------------------------------------------------
    for row in tr.read_classic_dsos(rfc, obj_filter, date_from, date_to, lang):
        objects.append(_to_obj_record(
            OBJNM=row["OBJNM"], OBJTYP=ObjectType.ODSO,
            OBJSTAT="ACT", INFOAREA=row.get("INFOAREA", ""),
            EXT_HANA=row.get("EXT_HANA", ""), OBJDESC=row.get("OBJDESC", ""),
        ))

    # ------------------------------------------------------------------
    # 3. Advanced DSOs
    # ------------------------------------------------------------------
    for row in tr.read_advanced_dsos(
        rfc, obj_filter, date_from, date_to, lang,
        hana=hana, hana_schema=hana_schema,
    ):
        objects.append(_to_obj_record(
            OBJNM=row["OBJNM"], OBJTYP=ObjectType.ADSO,
            OBJSTAT="ACT", INFOAREA=row.get("INFOAREA", ""),
            EXT_HANA=row.get("EXT_HANA", ""), OBJDESC=row.get("OBJDESC", ""),
        ))

    # ------------------------------------------------------------------
    # 4. Composite Providers (HCPR)
    # ------------------------------------------------------------------
    for row in tr.read_composite_providers(rfc, obj_filter, date_from, date_to, lang):
        objects.append(_to_obj_record(
            OBJNM=row["OBJNM"], OBJTYP=ObjectType.HCPR,
            OBJSTAT=row.get("OBJSTAT", ""), INFOAREA=row.get("INFOAREA", ""),
            EXT_HANA=row.get("EXT_HANA", ""), OBJDESC=row.get("OBJDESC", ""),
        ))

    # ------------------------------------------------------------------
    # 5. InfoSources
    # ------------------------------------------------------------------
    for row in tr.read_infosources(rfc, obj_filter, date_from, lang=lang):
        objects.append(_to_obj_record(
            OBJNM=row["OBJNM"], OBJTYP=ObjectType.ISFS,
            OBJSTAT="ACT", INFOAREA=row.get("INFOAREA", ""),
            OBJDESC=row.get("OBJDESC", ""),
        ))

    # ------------------------------------------------------------------
    # 6. DataSources (7.x + 3.x)
    # ------------------------------------------------------------------
    for row in tr.read_datasources(rfc, obj_filter, date_from, lang=lang):
        objects.append(_to_obj_record(
            OBJNM=row["OBJNM"], OBJTYP=ObjectType.RSDS,
            OBJSTAT="ACT", INFOAREA=row.get("INFOAREA", ""),
            SOURCE_SYST=row.get("SOURCE_SYST", ""),
            OBJ_VERS=row.get("OBJ_VERS", ""),
            OBJDESC=row.get("OBJDESC", ""),
        ))

    # ------------------------------------------------------------------
    # 7. Master Data / InfoObjects
    # ------------------------------------------------------------------
    for row in tr.read_master_data(rfc, obj_filter, date_from, lang=lang):
        objects.append(_to_obj_record(
            OBJNM=row["OBJNM"], OBJTYP=ObjectType.MD,
            OBJSTAT="ACT", INFOAREA=row.get("INFOAREA", ""),
            DATATP=row.get("DATATP", ""), OBJDESC=row.get("OBJDESC", ""),
        ))

    # ------------------------------------------------------------------
    # 8. Open ODS Views + structural flow links
    # ------------------------------------------------------------------
    oodsv_rows = tr.read_open_ods_views(rfc, lang=lang)
    for row in oodsv_rows:
        objects.append(_to_obj_record(
            OBJNM=row["OBJNM"], OBJTYP=ObjectType.OOVI,
            OBJSTAT=row.get("OBJSTAT", ""), INFOAREA=row.get("INFOAREA", ""),
        ))

    oodsv_mapping = tr.read_open_ods_view_mapping(rfc)
    # Build structural flows: source → ODS View
    seen_odsv_flows: set[tuple] = set()
    for m in oodsv_mapping:
        src_type = m.get("SRCTYPE", "")
        src_obj = m.get("SRCOBJNM", "")
        tgt_obj = m.get("FBPNAME", "")
        logsys = m.get("SLOGSYS", "")
        key = (src_obj, logsys, tgt_obj)
        if key in seen_odsv_flows:
            continue
        seen_odsv_flows.add(key)

        # If HDB source: extract short name after last /
        if src_type == "HDB" and "/" in src_obj:
            src_obj = src_obj.rsplit("/", 1)[-1]
            src_type = ObjectType.VIEW

        flows.append(FlowRecord(
            OBJNM_SRC=src_obj,
            SRC_LOGSYS=logsys,
            SOURCETYPE=src_type,
            OBJ_TGT=tgt_obj,
            TARGETTYPE=ObjectType.OOVI,
            LINK_TYPE=LinkType.VIRTUAL,
        ))

    # ------------------------------------------------------------------
    # 9. Open Hub Destinations + file/table flow links
    # ------------------------------------------------------------------
    for row in tr.read_open_hub_destinations(rfc, lang=lang):
        objects.append(_to_obj_record(
            OBJNM=row["OBJNM"], OBJTYP=ObjectType.DEST,
            OBJSTAT=row.get("OBJSTAT", ""), INFOAREA=row.get("INFOAREA", ""),
            OBJDESC=row.get("OBJDESC", ""),
        ))

    # Open Hub → file / table structural links (RSBDBTAB + RSBFILE)
    ohub_tables = rfc.read_table_all(
        "RSBDBTAB",
        fields=["OHDEST", "DBTAB"],
        where_clauses=["OBJVERS EQ 'A'"],
    )
    for row in ohub_tables:
        flows.append(FlowRecord(
            OBJNM_SRC=row["OHDEST"], SOURCETYPE=ObjectType.DEST,
            OBJ_TGT=row["DBTAB"], TARGETTYPE="TABLE",
            LINK_TYPE=LinkType.VIRTUAL,
        ))

    ohub_files = rfc.read_table_all(
        "RSBFILE",
        fields=["OHDEST", "FILEINTERN"],
        where_clauses=["OBJVERS EQ 'A'"],
    )
    for row in ohub_files:
        if row.get("FILEINTERN"):
            flows.append(FlowRecord(
                OBJNM_SRC=row["OHDEST"], SOURCETYPE=ObjectType.DEST,
                OBJ_TGT=row["FILEINTERN"], TARGETTYPE="FILE",
                LINK_TYPE=LinkType.VIRTUAL,
            ))

    # ------------------------------------------------------------------
    # 10. Aggregation Levels
    # ------------------------------------------------------------------
    for row in tr.read_aggregation_levels(rfc, lang=lang):
        objects.append(_to_obj_record(
            OBJNM=row["OBJNM"], OBJTYP=ObjectType.AGGL,
            OBJSTAT=row.get("OBJSTAT", ""), INFOAREA=row.get("INFOAREA", ""),
        ))

    # ------------------------------------------------------------------
    # 11. BEx Queries + query→cube virtual links
    # ------------------------------------------------------------------
    for row in tr.read_queries(rfc, lang=lang):
        objects.append(_to_obj_record(
            OBJNM=row["OBJNM"], OBJTYP=ObjectType.QRY,
            OBJSTAT=row.get("OBJSTAT", ""), OBJDESC=row.get("OBJDESC", ""),
        ))
        if row.get("INFOCUBE"):
            flows.append(FlowRecord(
                OBJNM_SRC=row["INFOCUBE"],
                OBJ_TGT=row["OBJNM"],
                TARGETTYPE=ObjectType.QRY,
                LINK_TYPE=LinkType.VIRTUAL,
            ))

    # ------------------------------------------------------------------
    # 12. HANA view → BW object structural links
    #     (objects with EXT_HANA flag have an underlying HANA view whose
    #     name is typically the BW object name stripped of a leading '0')
    # ------------------------------------------------------------------
    obj_by_name: dict[str, ObjectRecord] = {obj.OBJNM: obj for obj in objects}
    for obj in list(objects):
        if obj.EXT_HANA and obj.OBJTYP != ObjectType.VIEW:
            # Derive HANA view name (leading '0' stripped → standard convention)
            hana_nm = obj.OBJNM.lstrip("0") or obj.OBJNM
            if hana_nm in obj_by_name and obj_by_name[hana_nm].OBJTYP == ObjectType.VIEW:
                flows.append(FlowRecord(
                    OBJNM_SRC=obj.OBJNM,
                    SOURCETYPE=obj.OBJTYP,
                    OBJ_TGT=hana_nm,
                    TARGETTYPE=ObjectType.VIEW,
                    LINK_TYPE=LinkType.VIRTUAL,
                ))

    # ------------------------------------------------------------------
    # Consolidate, deduplicate, enrich with history
    # ------------------------------------------------------------------
    objects = _dedup(objects)
    logger.info("Total objects before history enrichment: %d", len(objects))

    _enrich_with_history(objects, rfc)

    # Assign sequential unique IDs
    for i, obj in enumerate(objects, start=1):
        obj.UNIQ_ID = i

    logger.info(
        "Object scan complete: %d objects, %d structural flow links",
        len(objects), len(flows),
    )
    return objects, flows
