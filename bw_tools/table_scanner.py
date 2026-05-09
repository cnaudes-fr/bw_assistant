"""
BW Table Scanner — reads BW metadata tables via the RFC backend.

Used by the Claude agent tools when the custom ZBC_BW_CONN_* connector
is not installed on the target system.
"""
import logging
from typing import Optional

from ..sap_connector.connector import SAPConnector
from .definitions import BW_OBJECT_TYPES, ObjectTypeInfo

logger = logging.getLogger(__name__)


def _obj_filter_clauses(name_filter: str) -> list[str]:
    """
    Convert a comma-separated list of patterns into WHERE clauses.
    Supports wildcard * → converted to LIKE with %.
    Example: "ZFCO*,ZFSD*" → ["( OBJNM LIKE 'ZFCO%' OR OBJNM LIKE 'ZFSD%' )"]
    """
    if not name_filter.strip():
        return []
    patterns = [p.strip().replace("*", "%") for p in name_filter.split(",") if p.strip()]
    if not patterns:
        return []
    conditions = " OR ".join(
        f"OBJNM LIKE '{p}'" if "%" in p else f"OBJNM EQ '{p}'"
        for p in patterns
    )
    return [f"( {conditions} )"]


def _key_filter_clauses(key_field: str, name_filter: str) -> list[str]:
    """Same as _obj_filter_clauses but uses the object's actual key field."""
    if not name_filter.strip():
        return []
    patterns = [p.strip().replace("*", "%") for p in name_filter.split(",") if p.strip()]
    if not patterns:
        return []
    conditions = " OR ".join(
        f"{key_field} LIKE '{p}'" if "%" in p else f"{key_field} EQ '{p}'"
        for p in patterns
    )
    return [f"( {conditions} )"]


def _date_clauses(date_from: str, date_to: str, field: str = "TIMESTMP") -> list[str]:
    clauses = []
    if date_from:
        clauses.append(f"{field} GE '{date_from.replace('-','')}000000'")
    if date_to:
        clauses.append(f"{field} LE '{date_to.replace('-','')}235959'")
    return clauses


class BWTableScanner:
    """
    Scans BW metadata tables via RFC_READ_TABLE.

    Methods map one-to-one with BW object types defined in definitions.py.
    """

    def __init__(self, connector: SAPConnector, default_lang: str = "E"):
        self._conn = connector
        self._lang = default_lang

    # ------------------------------------------------------------------
    # Generic scan by object type
    # ------------------------------------------------------------------

    def scan(
        self,
        object_type: str,
        name_filter: str = "",
        date_from: str = "",
        date_to: str = "",
        max_rows: int = 500,
    ) -> list[dict]:
        """
        Scan BW metadata for a given object type.

        Parameters
        ----------
        object_type : str
            One of the codes in BW_OBJECT_TYPES (e.g. CUBE, ADSO, TRAN).
        name_filter : str
            Comma-separated name patterns. Supports * wildcard.
        date_from, date_to : str
            Date range filter YYYY-MM-DD (applied on TIMESTMP when available).
        max_rows : int
            Maximum rows to return.
        """
        info = BW_OBJECT_TYPES.get(object_type.upper())
        if not info:
            raise ValueError(
                f"Unknown object type '{object_type}'. "
                f"Valid types: {', '.join(BW_OBJECT_TYPES.keys())}"
            )

        where: list[str] = []
        if info.where_active:
            where.append(info.where_active)

        # Apply name filter on the key field
        where += _key_filter_clauses(info.key_field, name_filter)

        # Apply date filter when the main table has TIMESTMP
        if date_from or date_to:
            where += _date_clauses(date_from, date_to, "TIMESTMP")

        rows = self._conn.read_table(
            info.main_table,
            fields=info.safe_fields,
            where_clauses=where if where else None,
            max_rows=max_rows,
        )

        # Enrich with descriptions from text table
        if info.text_table and info.text_field and rows:
            rows = self._merge_descriptions(rows, info)

        # Normalise key field to OBJNM for uniform output
        for row in rows:
            if info.key_field in row and info.key_field != "OBJNM":
                row["OBJNM"] = row.pop(info.key_field)
            row["OBJTYP"] = object_type.upper()

        logger.info("scan(%s, filter=%r) → %d rows", object_type, name_filter, len(rows))
        return rows

    # ------------------------------------------------------------------
    # Description merge
    # ------------------------------------------------------------------

    def _merge_descriptions(self, rows: list[dict], info: ObjectTypeInfo) -> list[dict]:
        """Fetch text table descriptions and merge them into rows."""
        keys = list({row.get(info.key_field, "") for row in rows if row.get(info.key_field)})
        if not keys:
            return rows

        # Chunk to avoid excessively long WHERE clauses
        chunk_size = 50
        desc_map: dict[str, str] = {}
        for i in range(0, len(keys), chunk_size):
            chunk = keys[i: i + chunk_size]
            in_clause = ",".join(f"'{k}'" for k in chunk)
            text_where = [
                f"LANGU EQ '{self._lang}'",
                f"{info.key_field} IN ({in_clause})",
            ]
            if info.where_active and info.text_table != info.main_table:
                text_where.append(info.where_active)

            try:
                txt_rows = self._conn.read_table(
                    info.text_table,  # type: ignore
                    fields=[info.key_field, info.text_field],
                    where_clauses=text_where,
                )
                for r in txt_rows:
                    key = r.get(info.key_field, "")
                    if key:
                        desc_map[key] = r.get(info.text_field, "")
            except Exception as exc:
                logger.warning("Could not fetch descriptions from %s: %s", info.text_table, exc)

        for row in rows:
            key = row.get(info.key_field, "")
            row["OBJDESC"] = desc_map.get(key, "")

        return rows

    # ------------------------------------------------------------------
    # Raw table query (generic — for any table)
    # ------------------------------------------------------------------

    def query_table(
        self,
        table_name: str,
        fields: Optional[list[str]] = None,
        where_clauses: Optional[list[str]] = None,
        max_rows: int = 200,
    ) -> list[dict]:
        """
        Raw RFC_READ_TABLE query on any SAP table.

        Caller is responsible for excluding BLOB/STRING fields.
        """
        return self._conn.read_table(
            table_name,
            fields=fields,
            where_clauses=where_clauses,
            max_rows=max_rows,
        )

    # ------------------------------------------------------------------
    # Specific object scanners (convenience wrappers)
    # ------------------------------------------------------------------

    def scan_infocubes(self, name_filter: str = "", max_rows: int = 500) -> list[dict]:
        return self.scan("CUBE", name_filter=name_filter, max_rows=max_rows)

    def scan_adsos(self, name_filter: str = "", max_rows: int = 500) -> list[dict]:
        return self.scan("ADSO", name_filter=name_filter, max_rows=max_rows)

    def scan_hcprs(self, name_filter: str = "", max_rows: int = 500) -> list[dict]:
        return self.scan("HCPR", name_filter=name_filter, max_rows=max_rows)

    def scan_transformations(self, name_filter: str = "", max_rows: int = 500) -> list[dict]:
        return self.scan("TRAN", name_filter=name_filter, max_rows=max_rows)

    def scan_dtps(self, name_filter: str = "", max_rows: int = 500) -> list[dict]:
        return self.scan("DTP", name_filter=name_filter, max_rows=max_rows)

    def scan_datasources(self, name_filter: str = "", max_rows: int = 500) -> list[dict]:
        """Scan both 7.x (RSDS) and 3.x (RSOLTPSOURCE) DataSources."""
        rows_7x = self.scan("RSDS", name_filter=name_filter, max_rows=max_rows)
        rows_3x = self.scan("OLTP", name_filter=name_filter, max_rows=max_rows)
        return rows_7x + rows_3x

    def scan_queries(self, name_filter: str = "", max_rows: int = 500) -> list[dict]:
        rows = self.scan("QRY", name_filter=name_filter, max_rows=max_rows)
        # Filter out technical entries (starting with !)
        return [r for r in rows if not r.get("OBJNM", "").startswith("!")]

    def scan_infoobjects(self, name_filter: str = "", max_rows: int = 500) -> list[dict]:
        return self.scan("IOBJ", name_filter=name_filter, max_rows=max_rows)

    def scan_process_chains(self, name_filter: str = "", max_rows: int = 500) -> list[dict]:
        return self.scan("PRCH", name_filter=name_filter, max_rows=max_rows)

    def scan_spos(self, name_filter: str = "", max_rows: int = 500) -> list[dict]:
        return self.scan("SPO", name_filter=name_filter, max_rows=max_rows)
