"""
BW Connector API — wraps the ZAOSAPCON function group.

Provides Python wrappers for the five RFC-callable function modules installed
on the SAP BW server.  Each call converts pyrfc data types to plain Python
types that the rest of the pipeline expects.

Function modules
----------------
ZAOSAPCON_PING           → ping() / is_available()
ZAOSAPCON_GET_OBJECTS    → get_objects()
ZAOSAPCON_GET_FLOWS      → get_flows()
ZAOSAPCON_GET_MAPPING    → get_mapping()
ZAOSAPCON_GET_LOAD_STATS → get_load_stats()
"""
import datetime
import logging
from decimal import Decimal
from typing import Optional

from ..connection.rfc_client import RFCClient
from ..models.types import ObjectRecord, FlowRecord

logger = logging.getLogger(__name__)

_FM_PING       = "ZAOSAPCON_PING"
_FM_OBJECTS    = "ZAOSAPCON_GET_OBJECTS"
_FM_FLOWS      = "ZAOSAPCON_GET_FLOWS"
_FM_MAPPING    = "ZAOSAPCON_GET_MAPPING"
_FM_LOAD_STATS = "ZAOSAPCON_GET_LOAD_STATS"


# ---------------------------------------------------------------------------
# Connectivity
# ---------------------------------------------------------------------------

def ping(rfc: RFCClient) -> dict:
    """
    Call ZAOSAPCON_PING and return its export parameters as a plain dict.
    Returns an empty dict if the FM is not installed or callable.
    """
    try:
        result = rfc.call(_FM_PING)
        _log_msgs(result.get("ET_MSG", []), _FM_PING)
        logger.info(
            "Connector ping OK — version %s, system %s/%s, user %s",
            result.get("EV_VERSION", "?"),
            result.get("EV_SYSTEM_ID", "?"),
            result.get("EV_CLIENT", "?"),
            result.get("EV_RFC_USER", "?"),
        )
        return {k: v for k, v in result.items()}
    except Exception as exc:
        logger.warning(
            "Connector ping failed (%s) — ZAOSAPCONECTOR not installed or not accessible.",
            exc,
        )
        return {}


def is_available(rfc: RFCClient) -> bool:
    """Return True if ZAOSAPCONECTOR is installed, reachable, and EV_OK='X'."""
    result = ping(rfc)
    return _str(result.get("EV_OK")) == "X"


# ---------------------------------------------------------------------------
# Object inventory
# ---------------------------------------------------------------------------

def get_objects(
    rfc: RFCClient,
    lang: str = "E",
    date_from: str = "",
    date_to: str = "",
) -> tuple[list[ObjectRecord], list[dict]]:
    """
    Call ZAOSAPCON_GET_OBJECTS and convert the result.

    Parameters
    ----------
    lang      : language key for descriptions (default 'E')
    date_from : YYYYMMDD filter (optional)
    date_to   : YYYYMMDD filter (optional)

    Returns
    -------
    objects    : list[ObjectRecord] — full BW object inventory
    obj_fields : list[dict]         — ADSO field structure + HCPR components
    """
    kwargs: dict = {"IV_LANGU": lang}
    if date_from:
        kwargs["IV_DATE_FROM"] = date_from
    if date_to:
        kwargs["IV_DATE_TO"] = date_to

    result = rfc.call(_FM_OBJECTS, **kwargs)
    _log_msgs(result.get("ET_MSG", []), _FM_OBJECTS)

    obj_fields = [_row_to_dict(r) for r in result.get("ET_OBJ_FIELDS", [])]

    objects: list[ObjectRecord] = []
    for i, row in enumerate(result.get("ET_OBJECTS", []), start=1):
        obj = ObjectRecord()
        obj.UNIQ_ID     = i
        obj.OBJNM       = _str(row.get("OBJNM"))
        obj.OBJTYP      = _str(row.get("OBJTYP"))
        obj.OBJSTAT     = _str(row.get("OBJSTAT"))
        obj.INFOAREA    = _str(row.get("INFOAREA"))
        obj.EXT_HANA    = "X" if _str(row.get("EXT_HANA")) == "X" else ""
        obj.OBJ_VERS    = _str(row.get("OBJ_VERS"))
        obj.SOURCE_SYST = _str(row.get("SOURCE_SYST"))
        obj.SOURCE_VIEW = _str(row.get("SOURCE_VIEW"))
        obj.OBJDESC     = _str(row.get("OBJDESC"))
        obj.CREATEDBY   = _str(row.get("CREATEDBY"))
        obj.CREATEDON   = _abap_date_str(row.get("CREATEDON"))
        obj.CHANGEDBY   = _str(row.get("CHANGEDBY"))
        obj.CH_ON       = _abap_date_str(row.get("CH_ON"))
        obj.TRKORR      = _str(row.get("TRKORR"))
        obj.DATATP      = _str(row.get("DATATP"))
        obj.INTLEN      = int(row.get("INTLEN") or 0)
        obj.OUTPUTLEN   = int(row.get("OUTPUTLEN") or 0)
        obj.CONVEXIT    = _str(row.get("CONVEXIT"))
        objects.append(obj)

    logger.info(
        "get_objects: %d objects, %d field records",
        len(objects), len(obj_fields),
    )
    return objects, obj_fields


# ---------------------------------------------------------------------------
# Flow graph
# ---------------------------------------------------------------------------

def get_flows(rfc: RFCClient) -> list[FlowRecord]:
    """
    Call ZAOSAPCON_GET_FLOWS and convert to FlowRecord list.

    Returns
    -------
    list[FlowRecord] — one per source→target data-flow edge
    """
    result = rfc.call(_FM_FLOWS)
    _log_msgs(result.get("ET_MSG", []), _FM_FLOWS)

    flows: list[FlowRecord] = []
    for row in result.get("ET_FLOWS", []):
        flows.append(FlowRecord(
            OBJNM_SRC  = _str(row.get("OBJNM_SRC")),
            SRC_LOGSYS = _str(row.get("SRC_LOGSYS")),
            OLTPSOURCE = _str(row.get("OLTPSOURCE")),
            SOURCETYPE = _str(row.get("SOURCETYPE")),
            OBJ_TGT    = _str(row.get("OBJ_TGT")),
            TARGETTYPE = _str(row.get("TARGETTYPE")),
            TRFNID     = _str(row.get("TRFNID")),
            UPDID      = _str(row.get("UPDID")),
            LINK_TYPE  = _str(row.get("LINK_TYPE")),
        ))

    logger.info("get_flows: %d flow records", len(flows))
    return flows


# ---------------------------------------------------------------------------
# Field-level mapping
# ---------------------------------------------------------------------------

def get_mapping(
    rfc: RFCClient,
) -> tuple[list[dict], list[dict], list[dict]]:
    """
    Call ZAOSAPCON_GET_MAPPING and return the three mapping tables.

    Returns
    -------
    mapping_7x    : 7.x transformation rules  (ET_MAP_7X rows as plain dicts)
    mapping_3x_ts : 3.x transfer-structure rules (ET_MAP_3X_TS rows)
    mapping_3x_up : 3.x update-rule rows       (ET_MAP_3X_UP rows)
    """
    result = rfc.call(_FM_MAPPING)
    _log_msgs(result.get("ET_MSG", []), _FM_MAPPING)

    mapping_7x    = [_row_to_dict(r) for r in result.get("ET_MAP_7X", [])]
    mapping_3x_ts = [_row_to_dict(r) for r in result.get("ET_MAP_3X_TS", [])]
    mapping_3x_up = [_row_to_dict(r) for r in result.get("ET_MAP_3X_UP", [])]

    logger.info(
        "get_mapping: 7x=%d  3x_ts=%d  3x_up=%d",
        len(mapping_7x), len(mapping_3x_ts), len(mapping_3x_up),
    )
    return mapping_7x, mapping_3x_ts, mapping_3x_up


# ---------------------------------------------------------------------------
# Load statistics
# ---------------------------------------------------------------------------

def get_load_stats(
    rfc: RFCClient,
    include_3x: bool = True,
) -> list[dict]:
    """
    Call ZAOSAPCON_GET_LOAD_STATS.

    Returns
    -------
    list[dict] — one per (DTA, source) pair with its most-recent load status.
    DATE_* fields are normalised to YYYYMMDD strings.
    TIME_* fields are normalised to HHMMSS strings.
    TIMESTAMP_* fields are normalised to integers.
    """
    result = rfc.call(
        _FM_LOAD_STATS,
        IV_INCLUDE_3X="X" if include_3x else "",
    )
    _log_msgs(result.get("ET_MSG", []), _FM_LOAD_STATS)

    stats: list[dict] = []
    for row in result.get("ET_LOAD_STATS", []):
        d = _row_to_dict(row)
        # Normalise date / time / timestamp fields
        for date_fld in ("DATE_START", "DATE_END"):
            d[date_fld] = _abap_date_str(d.get(date_fld))
        for time_fld in ("TIME_START", "TIME_END"):
            d[time_fld] = _abap_time_str(d.get(time_fld))
        for ts_fld in ("TIMESTAMP_START", "TIMESTAMP_END"):
            d[ts_fld] = _abap_ts_int(d.get(ts_fld))
        stats.append(d)

    logger.info("get_load_stats: %d load stat records", len(stats))
    return stats


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _str(value) -> str:
    """Cast an ABAP field value to a stripped Python str."""
    if value is None:
        return ""
    return str(value).strip()


def _abap_date_str(value) -> Optional[str]:
    """
    Convert an ABAP DATE value to a plain YYYYMMDD string.

    pyrfc returns ABAP type D as a Python datetime.date.
    SAP zero-date (00000000) → None.
    """
    if value is None:
        return None
    if isinstance(value, datetime.date):
        if value == datetime.date(1, 1, 1):   # ABAP "00000000" maps here
            return None
        return value.strftime("%Y%m%d")
    s = str(value).strip().replace("-", "")
    if len(s) == 8 and s.isdigit() and s != "00000000":
        return s
    return None


def _abap_time_str(value) -> Optional[str]:
    """
    Convert an ABAP TIME value (pyrfc → datetime.time) to HHMMSS string.
    """
    if value is None:
        return None
    if isinstance(value, datetime.time):
        return value.strftime("%H%M%S")
    s = str(value).strip().replace(":", "")
    return s if len(s) == 6 and s.isdigit() else None


def _abap_ts_int(value) -> Optional[int]:
    """
    Convert an ABAP TIMESTAMP (TSTMP / DEC 15) to int.
    pyrfc may return this as Decimal or string.
    """
    if value is None:
        return None
    try:
        return int(Decimal(str(value)))
    except Exception:
        return None


def _row_to_dict(row) -> dict:
    """
    Convert a pyrfc table row to a plain Python dict.
    date/time fields are converted to normalised strings; numeric types kept as-is.
    """
    result: dict = {}
    for k, v in row.items():
        if isinstance(v, datetime.date) and not isinstance(v, datetime.datetime):
            result[k] = _abap_date_str(v)
        elif isinstance(v, datetime.time):
            result[k] = _abap_time_str(v)
        elif isinstance(v, (Decimal, int, float)):
            result[k] = v
        else:
            result[k] = _str(v) if v is not None else ""
    return result


def _log_msgs(msgs, fm_name: str) -> None:
    for msg in msgs:
        msg_type = _str(msg.get("MSGTYPE"))
        text = _str(msg.get("MSGTEXT"))
        if msg_type == "E":
            logger.error("%s: %s", fm_name, text)
        elif msg_type == "W":
            logger.warning("%s: %s", fm_name, text)
        elif msg_type == "S":
            logger.info("%s: %s", fm_name, text)
        else:
            logger.debug("%s [%s]: %s", fm_name, msg_type, text)
