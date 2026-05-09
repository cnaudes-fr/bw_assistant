"""
Optional direct HANA DB connection via hdbcli.

Used for:
- Native SQL against _SYS_REPO / _SYS_BIC (equivalent to ABAP EXEC SQL blocks
  in ZBC_BW_SYST_CARTO_HANA and ZBC_BW_SYST_CARTO_OBJ).
- Reading tables with BLOB / RAWSTRING columns that RFC_READ_TABLE cannot handle.

Requires: pip install hdbcli
If hdbcli is not installed the client degrades gracefully — callers must check
``is_available()`` before use.
"""
import logging
import os
from typing import Any, Optional

logger = logging.getLogger(__name__)

try:
    from hdbcli import dbapi as hdb_dbapi
    _HDBCLI_AVAILABLE = True
except ImportError:
    _HDBCLI_AVAILABLE = False
    logger.warning(
        "hdbcli is not installed — direct HANA DB access is disabled. "
        "Install with: pip install hdbcli"
    )


class HanaClient:
    """Thin wrapper around an hdbcli connection."""

    def __init__(self, hana_config: dict):
        """
        Parameters
        ----------
        hana_config:
            The ``sap.hana`` section of config.yaml already loaded as a dict.
        """
        self._cfg = dict(hana_config)
        env_passwd = os.environ.get("SAP_HANA_PASSWD")
        if env_passwd:
            self._cfg["passwd"] = env_passwd
        self._conn = None

    @staticmethod
    def is_available() -> bool:
        return _HDBCLI_AVAILABLE

    # ------------------------------------------------------------------
    # Connection lifecycle
    # ------------------------------------------------------------------

    def connect(self) -> None:
        if not _HDBCLI_AVAILABLE:
            raise RuntimeError(
                "hdbcli is not installed. Run: pip install hdbcli"
            )
        if self._conn:
            return
        logger.info(
            "Connecting to HANA DB  host=%s  port=%s  user=%s",
            self._cfg.get("host"),
            self._cfg.get("port"),
            self._cfg.get("user"),
        )
        self._conn = hdb_dbapi.connect(
            address=self._cfg["host"],
            port=int(self._cfg["port"]),
            user=self._cfg["user"],
            password=self._cfg["passwd"],
            databaseName=self._cfg.get("databaseName", ""),
        )
        logger.info("HANA DB connection established.")

    def disconnect(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None
            logger.info("HANA DB connection closed.")

    def __enter__(self) -> "HanaClient":
        self.connect()
        return self

    def __exit__(self, *_) -> None:
        self.disconnect()

    # ------------------------------------------------------------------
    # Query execution
    # ------------------------------------------------------------------

    def execute(self, sql: str, params: Optional[tuple] = None) -> list[dict]:
        """
        Execute a SELECT and return rows as list of dicts.

        Parameters
        ----------
        sql : str
            Native SQL statement.
        params : tuple | None
            Positional bind parameters (``?`` placeholders in the SQL).

        Returns
        -------
        list[dict]
            One dict per row, column names as keys.
        """
        cursor = self._conn.cursor()
        try:
            cursor.execute(sql, params or ())
            columns = [desc[0] for desc in cursor.description]
            return [dict(zip(columns, row)) for row in cursor.fetchall()]
        finally:
            cursor.close()

    # ------------------------------------------------------------------
    # Convenience helpers
    # ------------------------------------------------------------------

    def list_calc_views(self, package_filter: str = "") -> list[dict]:
        """
        Return all active Calculation Views visible in _SYS_REPO.

        Mirrors the ABAP EXEC SQL in FORM LIST_HANA_CALC_VIEWS.
        """
        where = ""
        params: tuple = ()
        if package_filter:
            where = "AND PACKAGE_ID LIKE ?"
            params = (package_filter,)

        sql = f"""
            SELECT
                PACKAGE_ID,
                OBJECT_NAME,
                OBJECT_SUFFIX,
                VERSION_ID,
                TO_VARCHAR(ACTIVATED_AT) AS ACTIVATED_AT,
                ACTIVATED_BY
            FROM _SYS_REPO.ACTIVE_OBJECT
            WHERE OBJECT_SUFFIX IN ('calculationview', 'analyticalview', 'attributeview')
            {where}
            ORDER BY PACKAGE_ID, OBJECT_NAME
        """
        return self.execute(sql, params or None)

    def get_calc_view_dependencies(self, package_id: str, object_name: str) -> list[dict]:
        """
        Return source→target links for a HANA Calculation View.

        Mirrors the EXEC SQL dependency query in ZBC_BW_SYST_CARTO_HANA.
        """
        sql = """
            SELECT
                BASE_OBJECT_NAME  AS SOURCE_OBJ,
                BASE_OBJECT_TYPE  AS SOURCE_TYPE,
                BASE_SCHEMA_NAME  AS SOURCE_PACKAGE,
                OBJECT_NAME       AS TARGET_VIEW,
                OBJECT_TYPE       AS TARGET_TYPE,
                SCHEMA_NAME       AS TARGET_PACKAGE
            FROM SYS.OBJECT_DEPENDENCIES
            WHERE SCHEMA_NAME    = ?
              AND OBJECT_NAME    = ?
              AND DEPENDENCY_TYPE = 1
        """
        return self.execute(sql, (package_id, object_name))

    def read_table_with_blobs(
        self,
        schema: str,
        table: str,
        columns: list[str],
        where: str = "",
    ) -> list[dict]:
        """
        Generic SQL SELECT including BLOB / CLOB columns.

        Use this instead of RFC_READ_TABLE when you need RAWSTRING fields
        (e.g. RSOADSO.XML_UI, RSANT_PROCESS.XML).

        Parameters
        ----------
        schema : str
            SAP schema name (e.g. ``SAPSR3`` or ``SAPHANADB``).
        table : str
            Table name (e.g. ``RSOADSO``).
        columns : list[str]
            Column names to select.
        where : str
            Optional WHERE clause (without the keyword).
        """
        col_list = ", ".join(columns)
        sql = f'SELECT {col_list} FROM "{schema}"."{table}"'
        if where:
            sql += f" WHERE {where}"
        return self.execute(sql)
