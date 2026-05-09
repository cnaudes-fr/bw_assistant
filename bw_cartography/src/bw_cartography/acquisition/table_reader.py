"""
Layer 2 – Source Acquisition

Provides table-specific read functions for every BW metadata table used by the
cartography, hiding the RFC call details from the upper layers.

Rules applied here:
- BLOB / RAWSTRING / STRING columns are excluded from RFC_READ_TABLE calls.
  Where needed, they are fetched via HanaClient (optional) or standard BW FMs.
- Each function returns plain dicts (the model layer converts them to dataclasses).
- WHERE clauses are kept short (≤72 chars) to comply with RFC_READ_TABLE limits.
"""
import logging
from typing import Optional

from ..connection.rfc_client import RFCClient
from ..connection.hana_client import HanaClient

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _obj_filter_clauses(object_filter: list[str]) -> list[str]:
    """Convert a list of object name patterns into RFC_READ_TABLE WHERE lines."""
    if not object_filter:
        return []
    conditions = " OR ".join(f"OBJNM LIKE '{p}'" for p in object_filter)
    return [f"( {conditions} )"]


def _date_filter_clauses(date_from: str, date_to: str, field: str = "TIMESTMP") -> list[str]:
    """Build date-range WHERE clauses (dates as YYYYMMDD strings)."""
    clauses = []
    if date_from:
        # TIMESTMP is stored as a 14-char timestamp; compare prefix
        clauses.append(f"{field} >= '{date_from}000000'")
    if date_to:
        clauses.append(f"{field} <= '{date_to}235959'")
    return clauses


# ---------------------------------------------------------------------------
# InfoCubes  (RSDCUBE + RSDCUBET)
# ---------------------------------------------------------------------------

def read_infocubes(
    rfc: RFCClient,
    object_filter: list[str] = [],
    date_from: str = "",
    date_to: str = "",
    lang: str = "E",
) -> list[dict]:
    """Read InfoCubes / MultiProviders from RSDCUBE (active version only)."""
    where = ["OBJVERS EQ 'A'"]
    where += _date_filter_clauses(date_from, date_to)

    cubes = rfc.read_table_all(
        "RSDCUBE",
        fields=["INFOCUBE", "INFOAREA", "CUBETYPE", "OBJSTAT", "HANAMODELFL"],
        where_clauses=where,
    )

    # Fetch descriptions from text table
    descs: dict[str, str] = {}
    if cubes:
        cube_names = ",".join(f"'{r['INFOCUBE']}'" for r in cubes)
        txt_rows = rfc.read_table_all(
            "RSDCUBET",
            fields=["INFOCUBE", "TXTLG"],
            where_clauses=[f"LANGU EQ '{lang}'", f"INFOCUBE IN ({cube_names})", "OBJVERS EQ 'A'"],
        )
        descs = {r["INFOCUBE"]: r.get("TXTLG", "") for r in txt_rows}

    for row in cubes:
        row["OBJNM"] = row.pop("INFOCUBE")
        row["OBJDESC"] = descs.get(row["OBJNM"], "")
        row["OBJTYP"] = row.pop("CUBETYPE")
        row["EXT_HANA"] = row.pop("HANAMODELFL", "")

    logger.info("Read %d InfoCubes", len(cubes))
    return cubes


# ---------------------------------------------------------------------------
# Classic DSOs  (RSDODSO + RSDODSOT)
# ---------------------------------------------------------------------------

def read_classic_dsos(
    rfc: RFCClient,
    object_filter: list[str] = [],
    date_from: str = "",
    date_to: str = "",
    lang: str = "E",
) -> list[dict]:
    where = ["OBJVERS EQ 'A'"]
    where += _date_filter_clauses(date_from, date_to)

    rows = rfc.read_table_all(
        "RSDODSO",
        fields=["ODSOBJECT", "INFOAREA", "HANAMODELFL"],
        where_clauses=where,
    )

    descs: dict[str, str] = {}
    if rows:
        keys = ",".join(f"'{r['ODSOBJECT']}'" for r in rows)
        txt_rows = rfc.read_table_all(
            "RSDODSOT",
            fields=["ODSOBJECT", "TXTLG"],
            where_clauses=[f"LANGU EQ '{lang}'", f"ODSOBJECT IN ({keys})", "OBJVERS EQ 'A'"],
        )
        descs = {r["ODSOBJECT"]: r.get("TXTLG", "") for r in txt_rows}

    for row in rows:
        row["OBJNM"] = row.pop("ODSOBJECT")
        row["OBJTYP"] = "ODSO"
        row["OBJSTAT"] = "ACT"
        row["EXT_HANA"] = row.pop("HANAMODELFL", "")
        row["OBJDESC"] = descs.get(row["OBJNM"], "")

    logger.info("Read %d Classic DSOs", len(rows))
    return rows


# ---------------------------------------------------------------------------
# Advanced DSOs  (RSOADSO + RSOADSOT)
# NOTE: XML_UI is RAWSTRING — excluded from RFC_READ_TABLE call.
#       Use HanaClient.read_table_with_blobs() when XML_UI is needed.
# ---------------------------------------------------------------------------

def read_advanced_dsos(
    rfc: RFCClient,
    object_filter: list[str] = [],
    date_from: str = "",
    date_to: str = "",
    lang: str = "E",
    hana: Optional[HanaClient] = None,
    hana_schema: str = "",
) -> list[dict]:
    """
    Read Advanced DSOs.

    XML_UI (RAWSTRING) is skipped in the RFC path.
    If a HanaClient is provided, it is fetched separately and merged.
    """
    where = ["OBJVERS EQ 'A'"]
    where += _date_filter_clauses(date_from, date_to)

    # Explicitly exclude XML_UI (RAWSTRING — RFC_READ_TABLE limitation)
    safe_fields = ["ADSONM", "INFOAREA", "HANAMODELFL", "OBJVERS"]
    rows = rfc.read_table_all("RSOADSO", fields=safe_fields, where_clauses=where)

    descs: dict[str, str] = {}
    if rows:
        keys = ",".join(f"'{r['ADSONM']}'" for r in rows)
        txt_rows = rfc.read_table_all(
            "RSOADSOT",
            fields=["ADSONM", "DESCRIPTION"],
            where_clauses=[f"LANGU EQ '{lang}'", f"ADSONM IN ({keys})", "TTYP EQ 'EUSR'"],
        )
        descs = {r["ADSONM"]: r.get("DESCRIPTION", "") for r in txt_rows}

    # Optional: fetch XML_UI via HANA direct connection
    xml_ui_map: dict[str, bytes] = {}
    if hana and hana_schema:
        try:
            hana_rows = hana.read_table_with_blobs(
                schema=hana_schema,
                table="RSOADSO",
                columns=["ADSONM", "XML_UI"],
                where="OBJVERS = 'A'",
            )
            xml_ui_map = {r["ADSONM"]: r.get("XML_UI") for r in hana_rows}
            logger.info("Fetched XML_UI for %d ADSOs via HANA", len(xml_ui_map))
        except Exception as exc:
            logger.warning("Could not fetch ADSO XML_UI via HANA: %s", exc)

    for row in rows:
        row["OBJNM"] = row.pop("ADSONM")
        row["OBJTYP"] = "ADSO"
        row["OBJSTAT"] = "ACT"
        row["EXT_HANA"] = row.pop("HANAMODELFL", "")
        row["OBJDESC"] = descs.get(row["OBJNM"], "")
        row["XML_UI"] = xml_ui_map.get(row["OBJNM"])  # None if not available

    logger.info("Read %d Advanced DSOs", len(rows))
    return rows


# ---------------------------------------------------------------------------
# Composite Providers / HCPR  (RSOHCPR + RSOHCPRT)
# ---------------------------------------------------------------------------

def read_composite_providers(
    rfc: RFCClient,
    object_filter: list[str] = [],
    date_from: str = "",
    date_to: str = "",
    lang: str = "E",
) -> list[dict]:
    where = ["OBJVERS EQ 'A'"]
    where += _date_filter_clauses(date_from, date_to)

    rows = rfc.read_table_all(
        "RSOHCPR",
        fields=["HCPRNM", "INFOAREA", "OBJSTAT", "HANAMODELFL"],
        where_clauses=where,
    )

    descs: dict[str, str] = {}
    if rows:
        keys = ",".join(f"'{r['HCPRNM']}'" for r in rows)
        txt_rows = rfc.read_table_all(
            "RSOHCPRT",
            fields=["HCPRNM", "DESCRIPTION"],
            where_clauses=[f"LANGU EQ '{lang}'", f"HCPRNM IN ({keys})", "COLNAME EQ ''"],
        )
        descs = {r["HCPRNM"]: r.get("DESCRIPTION", "") for r in txt_rows}

    for row in rows:
        row["OBJNM"] = row.pop("HCPRNM")
        row["OBJTYP"] = "HCPR"
        row["EXT_HANA"] = row.pop("HANAMODELFL", "")
        row["OBJDESC"] = descs.get(row["OBJNM"], "")

    logger.info("Read %d Composite Providers", len(rows))
    return rows


# ---------------------------------------------------------------------------
# InfoSources  (RSIS + RSIST)
# ---------------------------------------------------------------------------

def read_infosources(
    rfc: RFCClient,
    object_filter: list[str] = [],
    date_from: str = "",
    lang: str = "E",
) -> list[dict]:
    where = ["OBJVERS EQ 'A'"]
    if date_from:
        where.append(f"TIMESTMP GE '{date_from}000000'")

    rows = rfc.read_table_all(
        "RSIS",
        fields=["ISOURCE", "APPLNM"],
        where_clauses=where,
    )

    descs: dict[str, str] = {}
    if rows:
        keys = ",".join(f"'{r['ISOURCE']}'" for r in rows)
        txt_rows = rfc.read_table_all(
            "RSIST",
            fields=["ISOURCE", "TXTLG"],
            where_clauses=[f"LANGU EQ '{lang}'", f"ISOURCE IN ({keys})", "OBJVERS EQ 'A'"],
        )
        descs = {r["ISOURCE"]: r.get("TXTLG", "") for r in txt_rows}

    for row in rows:
        row["OBJNM"] = row.pop("ISOURCE")
        row["OBJTYP"] = "ISFS"
        row["OBJSTAT"] = "ACT"
        row["INFOAREA"] = row.pop("APPLNM", "")
        row["OBJDESC"] = descs.get(row["OBJNM"], "")

    logger.info("Read %d InfoSources", len(rows))
    return rows


# ---------------------------------------------------------------------------
# DataSources (7.x: RSDS, 3.x: RSOLTPSOURCE)
# ---------------------------------------------------------------------------

def read_datasources(
    rfc: RFCClient,
    object_filter: list[str] = [],
    date_from: str = "",
    lang: str = "E",
) -> list[dict]:
    """Read both 7.x (RSDS) and 3.x (RSOLTPSOURCE) DataSources."""
    where = ["OBJVERS EQ 'A'"]
    if date_from:
        where.append(f"TIMESTMP GE '{date_from}000000'")

    # 7.x DataSources
    rows_7x = rfc.read_table_all(
        "RSDS",
        fields=["DATASOURCE", "LOGSYS", "APPLNM"],
        where_clauses=where,
    )
    for row in rows_7x:
        row["OBJNM"] = row.pop("DATASOURCE")
        row["OBJTYP"] = "RSDS"
        row["OBJ_VERS"] = "7.x"
        row["OBJSTAT"] = "ACT"
        row["INFOAREA"] = row.pop("APPLNM", "")
        row["SOURCE_SYST"] = row.pop("LOGSYS", "")

    # 3.x DataSources
    rows_3x = rfc.read_table_all(
        "RSOLTPSOURCE",
        fields=["OLTPSOURCE", "LOGSYS", "APPLNM"],
        where_clauses=where,
    )
    for row in rows_3x:
        row["OBJNM"] = row.pop("OLTPSOURCE")
        row["OBJTYP"] = "RSDS"
        row["OBJ_VERS"] = "3.x"
        row["OBJSTAT"] = "ACT"
        row["INFOAREA"] = row.pop("APPLNM", "")
        row["SOURCE_SYST"] = row.pop("LOGSYS", "")

    all_rows = rows_7x + rows_3x
    logger.info("Read %d DataSources (%d 7.x + %d 3.x)", len(all_rows), len(rows_7x), len(rows_3x))
    return all_rows


# ---------------------------------------------------------------------------
# Master Data / InfoObjects  (RSDCHABAS + RSDIOBJ)
# ---------------------------------------------------------------------------

def read_master_data(
    rfc: RFCClient,
    object_filter: list[str] = [],
    date_from: str = "",
    lang: str = "E",
) -> list[dict]:
    where = ["OBJVERS EQ 'A'", "IOBJTP NE 'DPA'", "IOBJTP NE 'KYF'"]
    if date_from:
        where.append(f"TIMESTMP GE '{date_from}000000'")

    rows = rfc.read_table_all(
        "RSDCHABAS",
        fields=["CHABASNM", "INFOAREA", "DATATP", "INTLEN", "OUTPUTLEN", "CONVEXIT", "FVALEX", "LOWERCASE"],
        where_clauses=where,
    )

    descs: dict[str, str] = {}
    if rows:
        keys = ",".join(f"'{r['CHABASNM']}'" for r in rows)
        txt_rows = rfc.read_table_all(
            "RSDIOBJT",
            fields=["IOBJNM", "TXTLG"],
            where_clauses=[f"LANGU EQ '{lang}'", f"IOBJNM IN ({keys})", "OBJVERS EQ 'A'"],
        )
        descs = {r["IOBJNM"]: r.get("TXTLG", "") for r in txt_rows}

    for row in rows:
        row["OBJNM"] = row.pop("CHABASNM")
        row["OBJTYP"] = "IOBJ"
        row["OBJSTAT"] = "ACT"
        row["OBJDESC"] = descs.get(row["OBJNM"], "")

    logger.info("Read %d Master Data / InfoObjects", len(rows))
    return rows


# ---------------------------------------------------------------------------
# BEx Queries  (RSRREPDIR)
# ---------------------------------------------------------------------------

def read_queries(rfc: RFCClient, lang: str = "E") -> list[dict]:
    rows = rfc.read_table_all(
        "RSRREPDIR",
        fields=["COMPID", "COMPUID", "INFOCUBE", "OBJSTAT"],
        where_clauses=["OBJVERS EQ 'A'"],
    )

    descs: dict[str, str] = {}
    if rows:
        uids = ",".join(f"'{r['COMPUID']}'" for r in rows)
        txt_rows = rfc.read_table_all(
            "RSZELTTXT",
            fields=["ELTUID", "TXTLG"],
            where_clauses=[f"LANGU EQ '{lang}'", f"ELTUID IN ({uids})", "OBJVERS EQ 'A'"],
        )
        descs = {r["ELTUID"]: r.get("TXTLG", "") for r in txt_rows}

    result = []
    for row in rows:
        if row["COMPID"].startswith("!"):
            continue
        result.append({
            "OBJNM": row["COMPID"],
            "OBJTYP": "QRY ",
            "OBJSTAT": row.get("OBJSTAT", ""),
            "INFOCUBE": row.get("INFOCUBE", ""),
            "OBJDESC": descs.get(row.get("COMPUID", ""), ""),
        })

    logger.info("Read %d BEx Queries", len(result))
    return result


# ---------------------------------------------------------------------------
# Open Hub Destinations  (RSBOHDEST + RSBOHDESTT)
# ---------------------------------------------------------------------------

def read_open_hub_destinations(rfc: RFCClient, lang: str = "E") -> list[dict]:
    rows = rfc.read_table_all(
        "RSBOHDEST",
        fields=["OHDEST", "BWAPPL", "OBJSTAT"],
        where_clauses=["OBJVERS EQ 'A'"],
    )

    descs: dict[str, str] = {}
    if rows:
        keys = ",".join(f"'{r['OHDEST']}'" for r in rows)
        txt_rows = rfc.read_table_all(
            "RSBOHDESTT",
            fields=["OHDEST", "TXTLG"],
            where_clauses=[f"LANGU EQ '{lang}'", f"OHDEST IN ({keys})", "OBJVERS EQ 'A'"],
        )
        descs = {r["OHDEST"]: r.get("TXTLG", "") for r in txt_rows}

    for row in rows:
        row["OBJNM"] = row.pop("OHDEST")
        row["OBJTYP"] = "DEST"
        row["INFOAREA"] = row.pop("BWAPPL", "")
        row["OBJDESC"] = descs.get(row["OBJNM"], "")

    logger.info("Read %d Open Hub Destinations", len(rows))
    return rows


# ---------------------------------------------------------------------------
# Aggregation Levels  (RSPLS_ALVL)
# ---------------------------------------------------------------------------

def read_aggregation_levels(rfc: RFCClient, lang: str = "E") -> list[dict]:
    rows = rfc.read_table_all(
        "RSPLS_ALVL",
        fields=["AGGRLEVEL", "INFOAREA", "OBJSTAT", "INFOPROV"],
        where_clauses=["OBJVERS EQ 'A'"],
    )
    for row in rows:
        row["OBJNM"] = row.pop("AGGRLEVEL")
        row["OBJTYP"] = "AGGL"

    logger.info("Read %d Aggregation Levels", len(rows))
    return rows


# ---------------------------------------------------------------------------
# Transformations  (RSTRAN)
# ---------------------------------------------------------------------------

def read_transformations(rfc: RFCClient) -> list[dict]:
    rows = rfc.read_table_all(
        "RSTRAN",
        fields=[
            "TRANID", "SOURCENAME", "SOURCETYPE", "SOURCESUBTYPE",
            "TARGETNAME", "TARGETTYPE",
        ],
        where_clauses=["OBJVERS EQ 'A'"],
    )
    logger.info("Read %d Transformations", len(rows))
    return rows


# ---------------------------------------------------------------------------
# Update Rules  (RSUPDINFO + RSISOSMAP + RSIS)
# ---------------------------------------------------------------------------

def read_update_rules(rfc: RFCClient) -> list[dict]:
    updr = rfc.read_table_all(
        "RSUPDINFO",
        fields=["UPDID", "INFOCUBE", "ISOURCE"],
        where_clauses=["OBJVERS EQ 'A'"],
    )

    isosmap = rfc.read_table_all(
        "RSISOSMAP",
        fields=["ISOURCE", "LOGSYS", "OLTPSOURCE"],
        where_clauses=["OBJVERS EQ 'A'"],
    )
    isosmap_idx: dict[str, dict] = {r["ISOURCE"]: r for r in isosmap}

    isource = rfc.read_table_all(
        "RSIS",
        fields=["ISOURCE", "COMSTRU"],
        where_clauses=["OBJVERS EQ 'A'"],
    )
    isource_idx: dict[str, dict] = {r["ISOURCE"]: r for r in isource}

    result = []
    for row in updr:
        iso = isosmap_idx.get(row.get("ISOURCE", ""), {})
        is_ = isource_idx.get(row.get("ISOURCE", ""), {})
        result.append({
            "UPDID": row.get("UPDID", ""),
            "INFOCUBE": row.get("INFOCUBE", ""),
            "ISOURCE": row.get("ISOURCE", ""),
            "LOGSYS": iso.get("LOGSYS", ""),
            "OLTPSOURCE": iso.get("OLTPSOURCE", ""),
            "COMSTRU": is_.get("COMSTRU", ""),
        })

    logger.info("Read %d Update Rules", len(result))
    return result


# ---------------------------------------------------------------------------
# Open ODS Views  (RSFBP / RSFBPFIELD / RSFBPSOURCE / RSFBPSEMANTICS)
# ---------------------------------------------------------------------------

def read_open_ods_views(rfc: RFCClient, lang: str = "E") -> list[dict]:
    rows = rfc.read_table_all(
        "RSFBP",
        fields=["FBPNAME", "INFOAREA", "OBJSTAT"],
        where_clauses=["OBJVERS EQ 'A'"],
    )
    for row in rows:
        row["OBJNM"] = row.pop("FBPNAME")
        row["OBJTYP"] = "OOVI"

    logger.info("Read %d Open ODS Views", len(rows))
    return rows


def read_open_ods_view_mapping(rfc: RFCClient) -> list[dict]:
    """
    Read field mapping for Open ODS Views.

    The original ABAP used EXEC SQL for a 4-way join; we replicate it
    with individual RFC reads and a Python-side join.
    """
    fields_rows = rfc.read_table_all(
        "RSFBPFIELD",
        fields=["FBPNAME", "SEMANTICS", "FIELDNAME", "POSIT", "TYPE_ROLE_AGGR", "SRCFIELD"],
        where_clauses=["OBJVERS EQ 'A'"],
    )
    source_rows = rfc.read_table_all(
        "RSFBPSOURCE",
        fields=["FBPNAME", "SEMANTICS", "SLOGSYS"],
        where_clauses=["OBJVERS EQ 'A'"],
    )
    semantic_rows = rfc.read_table_all(
        "RSFBPSEMANTICS",
        fields=["FBPNAME", "SEMANTICS", "SRCTYPE", "SRCOBJNM"],
        where_clauses=["OBJVERS EQ 'A'"],
    )

    # Index by (FBPNAME, SEMANTICS)
    source_idx = {(r["FBPNAME"], r["SEMANTICS"]): r for r in source_rows}
    semantic_idx = {(r["FBPNAME"], r["SEMANTICS"]): r for r in semantic_rows}

    result = []
    for f in fields_rows:
        key = (f["FBPNAME"], f["SEMANTICS"])
        src = source_idx.get(key, {})
        sem = semantic_idx.get(key, {})
        result.append({
            "FBPNAME": f["FBPNAME"],
            "SEMANTICS": f["SEMANTICS"],
            "FIELDNAME": f["FIELDNAME"],
            "POSIT": f["POSIT"],
            "TYPE_ROLE_AGGR": f["TYPE_ROLE_AGGR"],
            "SRCFIELD": f["SRCFIELD"],
            "SLOGSYS": src.get("SLOGSYS", ""),
            "SRCTYPE": sem.get("SRCTYPE", ""),
            "SRCOBJNM": sem.get("SRCOBJNM", ""),
        })

    logger.info("Read %d Open ODS View field mappings", len(result))
    return result


# ---------------------------------------------------------------------------
# Object history  (RSOTLOGOHISTORY)
# ---------------------------------------------------------------------------

def read_object_history(rfc: RFCClient, object_names: list[str]) -> list[dict]:
    """Fetch creation / change history for the given object names."""
    if not object_names:
        return []

    # RFC_READ_TABLE IN-clause is limited; chunk if needed
    chunk_size = 100
    results = []
    for i in range(0, len(object_names), chunk_size):
        chunk = object_names[i : i + chunk_size]
        in_clause = ",".join(f"'{n}'" for n in chunk)
        rows = rfc.read_table_all(
            "RSOTLOGOHISTORY",
            fields=["OBJNAME", "OBJTYPE", "OBJVERSNO", "VERSDATE", "RESPUSER", "TRKORR"],
            where_clauses=[f"OBJNAME IN ({in_clause})"],
        )
        results.extend(rows)

    logger.info("Read %d history records for %d objects", len(results), len(object_names))
    return results


# ---------------------------------------------------------------------------
# Source systems list  (RSBASIDOC)
# ---------------------------------------------------------------------------

def read_source_systems(rfc: RFCClient) -> list[str]:
    rows = rfc.read_table_all("RSBASIDOC", fields=["SLOGSYS"])
    systems = list({r["SLOGSYS"] for r in rows if r.get("SLOGSYS")})
    logger.info("Found %d source systems", len(systems))
    return systems
