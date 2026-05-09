"""
RFC connection manager for SAP BW.

Wraps pyrfc.Connection with:
- config-file-driven initialisation
- environment-variable secret override (SAP_RFC_PASSWD)
- context-manager support
- simple call / read_table helpers
"""
import logging
import os
from contextlib import contextmanager
from typing import Any, Optional

import pyrfc

logger = logging.getLogger(__name__)


class RFCClient:
    """Manages a single persistent pyrfc connection."""

    def __init__(self, rfc_config: dict):
        """
        Parameters
        ----------
        rfc_config:
            The ``sap.rfc`` section of config.yaml already loaded as a dict.
        """
        self._params = dict(rfc_config)
        # Allow password override via environment variable
        env_passwd = os.environ.get("SAP_RFC_PASSWD")
        if env_passwd:
            self._params["passwd"] = env_passwd

        self._conn: Optional[pyrfc.Connection] = None

    # ------------------------------------------------------------------
    # Connection lifecycle
    # ------------------------------------------------------------------

    def connect(self) -> None:
        """Open the RFC connection."""
        if self._conn and self._conn.alive:
            return
        logger.info(
            "Connecting to SAP BW via RFC  host=%s  client=%s  user=%s",
            self._params.get("ashost", self._params.get("mshost")),
            self._params.get("client"),
            self._params.get("user"),
        )
        self._conn = pyrfc.Connection(**self._params)
        logger.info("RFC connection established.")

    def disconnect(self) -> None:
        """Close the RFC connection if open."""
        if self._conn:
            self._conn.close()
            self._conn = None
            logger.info("RFC connection closed.")

    def __enter__(self) -> "RFCClient":
        self.connect()
        return self

    def __exit__(self, *_) -> None:
        self.disconnect()

    # ------------------------------------------------------------------
    # Generic call
    # ------------------------------------------------------------------

    def call(self, fm_name: str, **kwargs) -> dict:
        """
        Call any RFC-enabled function module.

        Parameters
        ----------
        fm_name : str
            Function module name (e.g. ``RSDS_DATASOURCE_SINGLE_GET``).
        **kwargs :
            Parameters forwarded to the FM as-is.

        Returns
        -------
        dict
            The FM result dictionary.
        """
        if not self._conn:
            raise RuntimeError("RFC connection is not open. Call connect() first.")
        logger.debug("RFC call: %s", fm_name)
        return self._conn.call(fm_name, **kwargs)

    # ------------------------------------------------------------------
    # RFC_READ_TABLE wrapper (with BLOB-column protection)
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

        BLOB / RAWSTRING / LRAW / STRING columns must be excluded by the
        caller via the ``fields`` parameter — RFC_READ_TABLE cannot handle
        them and will raise a remote exception.

        Parameters
        ----------
        table_name : str
            SAP table name (e.g. ``RSDCUBE``).
        fields : list[str] | None
            Columns to retrieve.  ``None`` → all non-BLOB columns (use with
            caution on wide tables).
        where_clauses : list[str] | None
            Each string is one WHERE condition line (max 72 chars each).
        row_count : int
            Maximum rows to return (0 = unlimited).
        row_skip : int
            Skip the first N rows (for pagination).

        Returns
        -------
        list[dict]
            One dict per row, keyed by column name.
        """
        options = [{"TEXT": clause} for clause in (where_clauses or [])]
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

        # Parse the DATA table (pipe-delimited flat string) using FIELDS metadata
        col_meta = result.get("FIELDS", [])
        rows: list[dict] = []
        for data_row in result.get("DATA", []):
            raw = data_row.get("WA", "")
            record: dict = {}
            for col in col_meta:
                name = col["FIELDNAME"]
                offset = int(col["OFFSET"])
                length = int(col["LENGTH"])
                value = raw[offset : offset + length].strip()
                record[name] = value
            rows.append(record)

        logger.debug("RFC_READ_TABLE %s → %d rows", table_name, len(rows))
        return rows

    # ------------------------------------------------------------------
    # Convenience: paginated read (avoids RFC_READ_TABLE 32k row limit)
    # ------------------------------------------------------------------

    def read_table_all(
        self,
        table_name: str,
        fields: Optional[list[str]] = None,
        where_clauses: Optional[list[str]] = None,
        page_size: int = 5000,
    ) -> list[dict]:
        """
        Paginated variant of :meth:`read_table`.

        Fetches rows in chunks of ``page_size`` until the table is exhausted.
        """
        all_rows: list[dict] = []
        skip = 0
        while True:
            chunk = self.read_table(
                table_name,
                fields=fields,
                where_clauses=where_clauses,
                row_count=page_size,
                row_skip=skip,
            )
            all_rows.extend(chunk)
            if len(chunk) < page_size:
                break
            skip += page_size
        return all_rows
