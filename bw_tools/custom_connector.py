"""
Wrapper for the ZBC_BW_CONNECTOR custom ABAP function group.

These FMs were developed as part of the Cartography project and may be
installed on the target BW system.  When available they provide richer,
pre-joined data in a single RFC call.

Function modules
----------------
ZBC_BW_CONN_PING           → ping()
ZBC_BW_CONN_GET_OBJECTS    → get_objects()
ZBC_BW_CONN_GET_FLOWS      → get_flows()
ZBC_BW_CONN_GET_MAPPING    → get_mapping()
ZBC_BW_CONN_GET_LOAD_STATS → get_load_stats()
"""
import datetime
import logging
from decimal import Decimal
from typing import Optional

from ..sap_connector.connector import SAPConnector

logger = logging.getLogger(__name__)

_FM_PING       = "ZBC_BW_CONN_PING"
_FM_OBJECTS    = "ZBC_BW_CONN_GET_OBJECTS"
_FM_FLOWS      = "ZBC_BW_CONN_GET_FLOWS"
_FM_MAPPING    = "ZBC_BW_CONN_GET_MAPPING"
_FM_LOAD_STATS = "ZBC_BW_CONN_GET_LOAD_STATS"


class BWCustomConnector:
    """Calls ZBC_BW_CONN_* FMs when they are installed on the system."""

    def __init__(self, connector: SAPConnector):
        self._conn = connector

    def is_available(self) -> bool:
        return self._conn.probe_custom_connector()

    # ------------------------------------------------------------------
    # Ping
    # ------------------------------------------------------------------

    def ping(self) -> dict:
        try:
            result = self._conn.call_rfc(_FM_PING)
            _log_msgs(result.get("ET_MSG", []), _FM_PING)
            return {k: _str(v) for k, v in result.items() if not isinstance(v, list)}
        except Exception as exc:
            logger.warning("ZBC_BW_CONN_PING failed: %s", exc)
            return {}

    # ------------------------------------------------------------------
    # Object inventory
    # ------------------------------------------------------------------

    def get_objects(
        self,
        lang: str = "E",
        date_from: str = "",
        date_to: str = "",
    ) -> tuple[list[dict], list[dict]]:
        """
        Call ZBC_BW_CONN_GET_OBJECTS.

        Returns
        -------
        objects    : list[dict] — full BW object inventory
        obj_fields : list[dict] — ADSO field structure + HCPR components
        """
        kwargs: dict = {"IV_LANGU": lang}
        if date_from:
            kwargs["IV_DATE_FROM"] = date_from.replace("-", "")
        if date_to:
            kwargs["IV_DATE_TO"] = date_to.replace("-", "")

        result = self._conn.call_rfc(_FM_OBJECTS, **kwargs)
        _log_msgs(result.get("ET_MSG", []), _FM_OBJECTS)

        obj_fields = [_row_to_dict(r) for r in result.get("ET_OBJ_FIELDS", [])]
        objects = [_row_to_dict(r) for r in result.get("ET_OBJECTS", [])]

        logger.info("get_objects → %d objects, %d field records", len(objects), len(obj_fields))
        return objects, obj_fields

    # ------------------------------------------------------------------
    # Data flows
    # ------------------------------------------------------------------

    def get_flows(self) -> list[dict]:
        """Call ZBC_BW_CONN_GET_FLOWS — returns one dict per flow edge."""
        result = self._conn.call_rfc(_FM_FLOWS)
        _log_msgs(result.get("ET_MSG", []), _FM_FLOWS)
        flows = [_row_to_dict(r) for r in result.get("ET_FLOWS", [])]
        logger.info("get_flows → %d flow records", len(flows))
        return flows

    # ------------------------------------------------------------------
    # Field-level mapping
    # ------------------------------------------------------------------

    def get_mapping(self) -> tuple[list[dict], list[dict], list[dict]]:
        """
        Call ZBC_BW_CONN_GET_MAPPING.

        Returns
        -------
        mapping_7x, mapping_3x_ts, mapping_3x_up
        """
        result = self._conn.call_rfc(_FM_MAPPING)
        _log_msgs(result.get("ET_MSG", []), _FM_MAPPING)

        m7  = [_row_to_dict(r) for r in result.get("ET_MAP_7X", [])]
        m3t = [_row_to_dict(r) for r in result.get("ET_MAP_3X_TS", [])]
        m3u = [_row_to_dict(r) for r in result.get("ET_MAP_3X_UP", [])]

        logger.info("get_mapping → 7x=%d  3x_ts=%d  3x_up=%d", len(m7), len(m3t), len(m3u))
        return m7, m3t, m3u

    # ------------------------------------------------------------------
    # Load statistics
    # ------------------------------------------------------------------

    def get_load_stats(self, include_3x: bool = True) -> list[dict]:
        """Call ZBC_BW_CONN_GET_LOAD_STATS — returns recent load history."""
        result = self._conn.call_rfc(
            _FM_LOAD_STATS,
            IV_INCLUDE_3X="X" if include_3x else "",
        )
        _log_msgs(result.get("ET_MSG", []), _FM_LOAD_STATS)
        stats = [_row_to_dict(r) for r in result.get("ET_LOAD_STATS", [])]
        logger.info("get_load_stats → %d records", len(stats))
        return stats


# ---------------------------------------------------------------------------
# Internal helpers (identical to cartography bw_apis.py)
# ---------------------------------------------------------------------------

def _str(value) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _abap_date_str(value) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime.date) and not isinstance(value, datetime.datetime):
        if value == datetime.date(1, 1, 1):
            return None
        return value.strftime("%Y%m%d")
    s = str(value).strip().replace("-", "")
    return s if len(s) == 8 and s.isdigit() and s != "00000000" else None


def _abap_time_str(value) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime.time):
        return value.strftime("%H%M%S")
    s = str(value).strip().replace(":", "")
    return s if len(s) == 6 and s.isdigit() else None


def _row_to_dict(row) -> dict:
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
        level_map = {"E": logger.error, "W": logger.warning, "S": logger.info}
        log_fn = level_map.get(msg_type, logger.debug)
        log_fn("%s: %s", fm_name, text)
