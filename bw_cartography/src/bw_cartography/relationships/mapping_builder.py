"""
Step 4b – Field-Level Mapping Builder  (≙ ZBC_BW_SYST_CARTO_MAPPING)

Extracts field-level source→target mapping for:
1. 7.x Transformations   (RSTRANRULE + RSTRANSTEPRULE)
2. 3.x Update Rules      (RSUPDKEY + RSUPDMAP)
3. Open ODS View mapping (already available from table_reader)

Returns list[MappingRecord] (→ TAD_BC104).
"""
import logging
from typing import Optional

from ..connection.rfc_client import RFCClient
from ..models.types import MappingRecord, FlowRecord

logger = logging.getLogger(__name__)

# Mapping type codes (mirrors ABAP constants)
MAP_DIRECT   = "DIRECT"
MAP_FORMULA  = "FORMULA"
MAP_CONSTANT = "CONSTANT"
MAP_INIT     = "INIT"
MAP_ROUTINE  = "ROUTINE"


# ---------------------------------------------------------------------------
# 7.x Transformations
# ---------------------------------------------------------------------------

def get_transformation_mapping(rfc: RFCClient, flows: list[FlowRecord]) -> list[MappingRecord]:
    """
    Extract field mapping for all 7.x transformations referenced in ``flows``.

    Tables used:
    - RSTRANRULE      : one row per rule (field-level)
    - RSTRANSTEPRULE  : rule detail / formula

    Parameters
    ----------
    rfc   : open RFCClient
    flows : the complete flow list (only flows with a TRFNID are processed)
    """
    trfn_ids = list({f.TRFNID for f in flows if f.TRFNID})
    if not trfn_ids:
        return []

    logger.info("Fetching transformation mapping for %d transformations…", len(trfn_ids))

    results: list[MappingRecord] = []
    chunk_size = 50

    for i in range(0, len(trfn_ids), chunk_size):
        chunk = trfn_ids[i : i + chunk_size]
        in_clause = ",".join(f"'{t}'" for t in chunk)

        rules = rfc.read_table_all(
            "RSTRANRULE",
            fields=[
                "TRANID", "STEPID", "FIELDNM", "IOBJ",
                "RULETYPE", "TBRT_RULE",
            ],
            where_clauses=[f"TRANID IN ({in_clause})", "OBJVERS EQ 'A'"],
        )

        # Rule details (formula / constant value)
        rule_details = rfc.read_table_all(
            "RSTRANSTEPRULE",
            fields=["TRANID", "STEPID", "FIELDNM", "FORMULA"],
            where_clauses=[f"TRANID IN ({in_clause})", "OBJVERS EQ 'A'"],
        )
        detail_idx: dict[tuple, str] = {
            (r["TRANID"], r["STEPID"], r["FIELDNM"]): r.get("FORMULA", "")
            for r in rule_details
        }

        for rule in rules:
            tranid = rule.get("TRANID", "")
            stepid = rule.get("STEPID", "")
            target_field = rule.get("FIELDNM", "")
            source_field = rule.get("IOBJ", "") or rule.get("TBRT_RULE", "")
            ruletype = rule.get("RULETYPE", "")
            formula = detail_idx.get((tranid, stepid, target_field), "")

            map_type = _map_ruletype(ruletype)

            results.append(MappingRecord(
                TRFNID=tranid,
                TARGET_FIELD=target_field,
                SOURCE_FIELD=source_field,
                MAPPING_TYPE=map_type,
                FORMULA=formula,
            ))

    logger.info("Fetched %d transformation field mappings", len(results))
    return results


# ---------------------------------------------------------------------------
# 3.x Update Rules
# ---------------------------------------------------------------------------

def get_update_rule_mapping(rfc: RFCClient, flows: list[FlowRecord]) -> list[MappingRecord]:
    """
    Extract field mapping for all 3.x update rules referenced in ``flows``.

    Tables:
    - RSUPDKEY  : key field mapping
    - RSUPDMAP  : data field mapping
    """
    upd_ids = list({f.UPDID for f in flows if f.UPDID})
    if not upd_ids:
        return []

    logger.info("Fetching update-rule mapping for %d update rules…", len(upd_ids))

    results: list[MappingRecord] = []
    chunk_size = 50

    for i in range(0, len(upd_ids), chunk_size):
        chunk = upd_ids[i : i + chunk_size]
        in_clause = ",".join(f"'{u}'" for u in chunk)

        key_rows = rfc.read_table_all(
            "RSUPDKEY",
            fields=["UPDID", "KEYFIELD", "SRCFIELD", "UPDTYPE"],
            where_clauses=[f"UPDID IN ({in_clause})", "OBJVERS EQ 'A'"],
        )
        for row in key_rows:
            results.append(MappingRecord(
                UPDID=row.get("UPDID", ""),
                TARGET_FIELD=row.get("KEYFIELD", ""),
                SOURCE_FIELD=row.get("SRCFIELD", ""),
                MAPPING_TYPE=_map_updtype(row.get("UPDTYPE", "")),
            ))

        map_rows = rfc.read_table_all(
            "RSUPDMAP",
            fields=["UPDID", "FIELDNAME", "ISOURCE", "UPDTYPE", "FORMULA"],
            where_clauses=[f"UPDID IN ({in_clause})", "OBJVERS EQ 'A'"],
        )
        for row in map_rows:
            results.append(MappingRecord(
                UPDID=row.get("UPDID", ""),
                TARGET_FIELD=row.get("FIELDNAME", ""),
                SOURCE_FIELD=row.get("ISOURCE", ""),
                MAPPING_TYPE=_map_updtype(row.get("UPDTYPE", "")),
                FORMULA=row.get("FORMULA", ""),
            ))

    logger.info("Fetched %d update-rule field mappings", len(results))
    return results


# ---------------------------------------------------------------------------
# Open ODS View mapping  (reuse data already read by table_reader)
# ---------------------------------------------------------------------------

def get_open_ods_view_mapping_records(
    oodsv_mapping: list[dict],
) -> list[MappingRecord]:
    """
    Convert raw Open ODS View mapping rows to MappingRecord.
    ``oodsv_mapping`` comes from ``table_reader.read_open_ods_view_mapping()``.
    """
    results = []
    for row in oodsv_mapping:
        results.append(MappingRecord(
            TARGET_FIELD=row.get("FIELDNAME", ""),
            SOURCE_FIELD=row.get("SRCFIELD", ""),
            MAPPING_TYPE=MAP_DIRECT,
        ))
    logger.info("Converted %d Open ODS View mapping rows", len(results))
    return results


# ---------------------------------------------------------------------------
# Combined entry point
# ---------------------------------------------------------------------------

def build_mapping(
    rfc: RFCClient,
    flows: list[FlowRecord],
    oodsv_mapping: Optional[list[dict]] = None,
) -> list[MappingRecord]:
    """
    Build the complete field mapping list.

    Parameters
    ----------
    rfc           : open RFCClient
    flows         : complete list of FlowRecord (from flow_builder)
    oodsv_mapping : raw rows from table_reader.read_open_ods_view_mapping()
    """
    mapping: list[MappingRecord] = []
    mapping += get_transformation_mapping(rfc, flows)
    mapping += get_update_rule_mapping(rfc, flows)
    if oodsv_mapping:
        mapping += get_open_ods_view_mapping_records(oodsv_mapping)

    logger.info("Total field mapping records: %d", len(mapping))
    return mapping


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _map_ruletype(ruletype: str) -> str:
    """Convert RSTRANRULE.RULETYPE to a human-readable mapping type."""
    mapping = {
        "1": MAP_DIRECT,
        "2": MAP_FORMULA,
        "3": MAP_CONSTANT,
        "4": MAP_INIT,
        "5": MAP_ROUTINE,
        "D": MAP_DIRECT,
        "F": MAP_FORMULA,
        "C": MAP_CONSTANT,
        "I": MAP_INIT,
        "R": MAP_ROUTINE,
    }
    return mapping.get(ruletype, ruletype or MAP_DIRECT)


def _map_updtype(updtype: str) -> str:
    """Convert RSUPDKEY/RSUPDMAP.UPDTYPE."""
    mapping = {
        "K": MAP_DIRECT,
        "X": MAP_CONSTANT,
        "M": MAP_ROUTINE,
        "N": MAP_INIT,
        "R": MAP_ROUTINE,
    }
    return mapping.get(updtype, updtype or MAP_DIRECT)
