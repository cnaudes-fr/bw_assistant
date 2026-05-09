"""
SAPConnector — unified facade over RFC, OData and BTP backends.

Picks the active backends from config and exposes a single interface
to the BW tools layer. Connection priority:
  1. RFC (pyrfc)    — if enabled and pyrfc available
  2. OData (HTTP)   — if enabled and requests available
  3. BTP (OAuth2)   — if enabled and requests available
"""
import logging
from typing import Optional

from .rfc_client import RFCClient
from .odata_client import ODataClient
from .btp_client import BTPClient

logger = logging.getLogger(__name__)


class SAPConnector:
    """
    Facade that manages one or more SAP connection backends.

    Usage
    -----
    conn = SAPConnector(config["sap"])
    conn.connect()

    # RFC helpers
    rows = conn.read_table("RSDCUBE", fields=["INFOCUBE"], where_clauses=["OBJVERS EQ 'A'"])
    result = conn.call_rfc("RFC_PING")

    # OData helpers
    data = conn.odata_query("metadata", "InfoProviders", filter_expr="...")

    conn.disconnect()
    """

    def __init__(self, sap_config: dict):
        self._cfg = sap_config
        self.rfc: Optional[RFCClient] = None
        self.odata: Optional[ODataClient] = None
        self.btp: Optional[BTPClient] = None
        self._custom_connector_available: Optional[bool] = None

        # Instantiate enabled backends
        if sap_config.get("rfc", {}).get("enabled", False):
            try:
                self.rfc = RFCClient(sap_config["rfc"])
            except RuntimeError as e:
                logger.warning("RFC backend disabled: %s", e)

        if sap_config.get("odata", {}).get("enabled", False):
            try:
                self.odata = ODataClient(sap_config["odata"])
            except RuntimeError as e:
                logger.warning("OData backend disabled: %s", e)

        if sap_config.get("btp", {}).get("enabled", False):
            try:
                self.btp = BTPClient(sap_config["btp"])
            except RuntimeError as e:
                logger.warning("BTP backend disabled: %s", e)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def connect(self) -> None:
        if self.rfc:
            self.rfc.connect()
        if self.odata:
            self.odata.connect()
        if self.btp:
            self.btp.connect()
        logger.info(
            "SAPConnector connected — RFC=%s  OData=%s  BTP=%s",
            self.rfc is not None,
            self.odata is not None,
            self.btp is not None,
        )

    def disconnect(self) -> None:
        if self.rfc:
            self.rfc.disconnect()
        if self.odata:
            self.odata.disconnect()
        if self.btp:
            self.btp.disconnect()

    def __enter__(self) -> "SAPConnector":
        self.connect()
        return self

    def __exit__(self, *_) -> None:
        self.disconnect()

    # ------------------------------------------------------------------
    # Status
    # ------------------------------------------------------------------

    def status(self) -> dict:
        return {
            "rfc_available": self.rfc is not None,
            "rfc_connected": bool(self.rfc and self.rfc.is_connected),
            "odata_available": self.odata is not None,
            "odata_connected": bool(self.odata and self.odata.is_connected),
            "btp_available": self.btp is not None,
            "btp_connected": bool(self.btp and self.btp.is_connected),
            "custom_connector": self._custom_connector_available,
        }

    def ping(self) -> dict:
        results: dict = {}
        if self.rfc:
            results["rfc"] = self.rfc.ping()
        if self.odata:
            results["odata"] = self.odata.ping()
        if self.btp:
            results["btp"] = self.btp.ping()
        return results

    # ------------------------------------------------------------------
    # RFC shortcuts (delegates to RFCClient)
    # ------------------------------------------------------------------

    def read_table(
        self,
        table_name: str,
        fields: Optional[list[str]] = None,
        where_clauses: Optional[list[str]] = None,
        max_rows: int = 0,
        page_size: int = 5000,
    ) -> list[dict]:
        if not self.rfc:
            raise RuntimeError("RFC backend not available or not connected.")
        return self.rfc.read_table_all(
            table_name,
            fields=fields,
            where_clauses=where_clauses,
            page_size=page_size,
            max_total=max_rows,
        )

    def call_rfc(self, fm_name: str, **kwargs) -> dict:
        if not self.rfc:
            raise RuntimeError("RFC backend not available or not connected.")
        return self.rfc.call(fm_name, **kwargs)

    # ------------------------------------------------------------------
    # OData shortcuts
    # ------------------------------------------------------------------

    def odata_query(
        self,
        service_key: str,
        entity_set: str,
        filter_expr: str = "",
        select_fields: str = "",
        top: int = 100,
    ) -> list[dict]:
        if self.odata:
            return self.odata.query_service(service_key, entity_set, filter_expr, select_fields, top)
        if self.btp:
            return self.btp.query_service(service_key, entity_set, filter_expr, select_fields, top)
        raise RuntimeError("No OData/BTP backend available or connected.")

    # ------------------------------------------------------------------
    # Custom connector probe (ZBC_BW_CONN_*)
    # ------------------------------------------------------------------

    def probe_custom_connector(self) -> bool:
        """
        Check whether the ZBC_BW_CONNECTOR function group is installed on the system.
        Caches the result.
        """
        if self._custom_connector_available is not None:
            return self._custom_connector_available
        if not self.rfc:
            self._custom_connector_available = False
            return False
        try:
            result = self.rfc.call("ZBC_BW_CONN_PING")
            self._custom_connector_available = str(result.get("EV_OK", "")).strip() == "X"
        except Exception as exc:
            logger.info("Custom connector (ZBC_BW_CONN_*) not available: %s", exc)
            self._custom_connector_available = False
        return self._custom_connector_available
