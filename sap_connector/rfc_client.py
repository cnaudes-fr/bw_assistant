"""
RFC connection client for BW Agent.

Wraps pyrfc.Connection with:
- config-driven initialisation
- SAP_RFC_PASSWD env-var override
- context-manager support
- RFC_READ_TABLE helper (with pagination + BLOB protection)
- generic FM call helper
"""
import logging
import os
from typing import Any, Optional

logger = logging.getLogger(__name__)

try:
    import pyrfc
    _PYRFC_AVAILABLE = True
except ImportError:
    _PYRFC_AVAILABLE = False
    logger.warning(
        "pyrfc not installed — RFC connection unavailable. "
        "Install SAP NW RFC SDK and 'pip install pyrfc' to enable."
    )


class RFCClient:
    """Persistent pyrfc connection with BW helpers."""

    def __init__(self, rfc_config: dict):
        if not _PYRFC_AVAILABLE:
            raise RuntimeError(
                "pyrfc is not installed. Cannot create RFC connection. "
                "Install SAP NW RFC SDK then: pip install pyrfc"
            )
        self._params = dict(rfc_config)
        # Password override via environment variable
        env_passwd = os.environ.get("SAP_RFC_PASSWD")
        if env_passwd:
            self._params["passwd"] = env_passwd
        self._conn: Optional["pyrfc.Connection"] = None

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def connect(self) -> None:
        if self._conn and self._conn.alive:
            return
        logger.info(
            "RFC connecting to %s  client=%s  user=%s",
            self._params.get("ashost", self._params.get("mshost", "?")),
            self._params.get("client"),
            self._params.get("user"),
        )
        self._conn = pyrfc.Connection(**self._params)
        logger.info("RFC connection established.")

    def disconnect(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None
            logger.info("RFC connection closed.")

    def __enter__(self) -> "RFCClient":
        self.connect()
        return self

    def __exit__(self, *_) -> None:
        self.disconnect()

    @property
    def is_connected(self) -> bool:
        return bool(self._conn and self._conn.alive)

    # ------------------------------------------------------------------
    # Generic FM call
    # ------------------------------------------------------------------

    def call(self, fm_name: str, **kwargs) -> dict:
        """Call any RFC-enabled function module."""
        if not self._conn:
            raise RuntimeError("RFC not connected. Call connect() first.")
        logger.debug("RFC call: %s  params=%s", fm_name, list(kwargs.keys()))
        return self._conn.call(fm_name, **kwargs)

    # ------------------------------------------------------------------
    # RFC_READ_TABLE
    # ------------------------------------------------------------------

    def read_table(
        self,
        table_name: str,
        fields: Optional[list[str]] = None,
        where_clauses: Optional[list[str]] = None,
        row_count: int = 0,
        row_skip: int = 0,
    ) -> list[dict]:
        """
        Read a transparent SAP table via RFC_READ_TABLE.

        BLOB / RAWSTRING / STRING columns must be excluded via `fields`.
        Each WHERE clause line must be ≤72 chars.
        """
        options = [{"TEXT": c} for c in (where_clauses or [])]
        field_params = [{"FIELDNAME": f} for f in (fields or [])]

        result = self.call(
            "RFC_READ_TABLE",
            QUERY_TABLE=table_name,
            DELIMITER="|",
            NO_DATA="",
            ROWSKIPS=row_skip,
            ROWCOUNT=row_count,
            OPTIONS=options,
            FIELDS=field_params,
        )

        col_meta = result.get("FIELDS", [])
        rows: list[dict] = []
        for data_row in result.get("DATA", []):
            raw = data_row.get("WA", "")
            record: dict = {}
            for col in col_meta:
                name = col["FIELDNAME"]
                offset = int(col["OFFSET"])
                length = int(col["LENGTH"])
                record[name] = raw[offset: offset + length].strip()
            rows.append(record)

        logger.debug("RFC_READ_TABLE %s → %d rows", table_name, len(rows))
        return rows

    def read_table_all(
        self,
        table_name: str,
        fields: Optional[list[str]] = None,
        where_clauses: Optional[list[str]] = None,
        page_size: int = 5000,
        max_total: int = 0,
    ) -> list[dict]:
        """
        Paginated RFC_READ_TABLE — avoids the 32k row transport limit.

        Parameters
        ----------
        max_total : int
            Hard cap on total rows (0 = unlimited).
        """
        all_rows: list[dict] = []
        skip = 0
        while True:
            chunk_size = page_size
            if max_total and (max_total - len(all_rows)) < page_size:
                chunk_size = max_total - len(all_rows)

            chunk = self.read_table(
                table_name,
                fields=fields,
                where_clauses=where_clauses,
                row_count=chunk_size,
                row_skip=skip,
            )
            all_rows.extend(chunk)

            if len(chunk) < chunk_size:
                break
            if max_total and len(all_rows) >= max_total:
                break
            skip += page_size

        return all_rows

    # ------------------------------------------------------------------
    # Convenience: ping via RFC_PING
    # ------------------------------------------------------------------

    def ping(self) -> bool:
        """Return True if the RFC server answers RFC_PING."""
        try:
            self.call("RFC_PING")
            return True
        except Exception as exc:
            logger.warning("RFC ping failed: %s", exc)
            return False
