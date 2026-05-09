"""
OData / REST client for BW Agent.

Wraps requests with:
- Basic auth (SAP Gateway pattern)
- SAP CSRF token handling for write operations
- JSON and XML response parsing
- Configurable SSL verification
"""
import logging
import os
from typing import Any, Optional
from urllib.parse import urljoin

logger = logging.getLogger(__name__)

try:
    import requests
    from requests.auth import HTTPBasicAuth
    _REQUESTS_AVAILABLE = True
except ImportError:
    _REQUESTS_AVAILABLE = False
    logger.warning("requests not installed — OData connection unavailable.")


class ODataClient:
    """HTTP OData client for SAP Gateway / BTP OData services."""

    def __init__(self, odata_config: dict):
        if not _REQUESTS_AVAILABLE:
            raise RuntimeError("requests library not installed: pip install requests")

        self._base_url = odata_config["base_url"].rstrip("/")
        self._client = odata_config.get("client", "100")
        user = odata_config.get("user", "")
        passwd = os.environ.get("SAP_ODATA_PASSWD") or odata_config.get("passwd", "")
        self._auth = HTTPBasicAuth(user, passwd)
        self._verify_ssl = odata_config.get("verify_ssl", True)
        self._services: dict[str, str] = odata_config.get("services", {})
        self._session: Optional["requests.Session"] = None

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------

    def connect(self) -> None:
        self._session = requests.Session()
        self._session.auth = self._auth
        self._session.headers.update({
            "Accept": "application/json",
            "sap-client": self._client,
        })
        logger.info("OData session initialised for %s", self._base_url)

    def disconnect(self) -> None:
        if self._session:
            self._session.close()
            self._session = None
            logger.info("OData session closed.")

    def __enter__(self) -> "ODataClient":
        self.connect()
        return self

    def __exit__(self, *_) -> None:
        self.disconnect()

    @property
    def is_connected(self) -> bool:
        return self._session is not None

    # ------------------------------------------------------------------
    # Low-level GET
    # ------------------------------------------------------------------

    def get(
        self,
        service_path: str,
        entity_set: str,
        params: Optional[dict] = None,
        extra_headers: Optional[dict] = None,
    ) -> dict | list:
        """
        Perform a GET request against an OData entity set.

        Parameters
        ----------
        service_path : str
            Relative path to the OData service (e.g. /sap/opu/odata/SAP/BW_CATALOG_SRV).
        entity_set : str
            Entity set name, optionally with key or navigation (e.g. InfoProviders or Cubes('ZFCO')).
        params : dict
            OData query options: $filter, $select, $top, $skip, $expand, $format, ...
        """
        if not self._session:
            raise RuntimeError("OData session not open. Call connect() first.")

        url = f"{self._base_url}{service_path}/{entity_set}"
        query_params = {"$format": "json"}
        if params:
            query_params.update(params)

        headers = {}
        if extra_headers:
            headers.update(extra_headers)

        logger.debug("OData GET %s  params=%s", url, query_params)
        response = self._session.get(
            url,
            params=query_params,
            headers=headers,
            verify=self._verify_ssl,
            timeout=60,
        )
        response.raise_for_status()

        data = response.json()
        # Unwrap SAP OData envelope: {"d": {"results": [...]}} or {"d": {...}}
        if isinstance(data, dict) and "d" in data:
            inner = data["d"]
            if isinstance(inner, dict) and "results" in inner:
                return inner["results"]
            return inner
        return data

    # ------------------------------------------------------------------
    # Metadata
    # ------------------------------------------------------------------

    def get_metadata(self, service_path: str) -> str:
        """Fetch the $metadata XML document for a service."""
        if not self._session:
            raise RuntimeError("OData session not open.")
        url = f"{self._base_url}{service_path}/$metadata"
        response = self._session.get(url, verify=self._verify_ssl, timeout=30)
        response.raise_for_status()
        return response.text

    # ------------------------------------------------------------------
    # Convenience: service shortcut
    # ------------------------------------------------------------------

    def query_service(
        self,
        service_key: str,
        entity_set: str,
        filter_expr: str = "",
        select_fields: str = "",
        top: int = 100,
        skip: int = 0,
    ) -> list[dict]:
        """
        Query a named service (from config services dict).

        Parameters
        ----------
        service_key : str
            Key from config sap.odata.services (e.g. "metadata", "infoproviders").
        """
        service_path = self._services.get(service_key, service_key)
        params: dict[str, Any] = {"$top": top, "$skip": skip}
        if filter_expr:
            params["$filter"] = filter_expr
        if select_fields:
            params["$select"] = select_fields

        result = self.get(service_path, entity_set, params=params)
        if isinstance(result, list):
            return result
        return [result]

    # ------------------------------------------------------------------
    # Ping
    # ------------------------------------------------------------------

    def ping(self) -> bool:
        """Test connectivity by fetching the root of the first configured service."""
        if not self._services:
            return False
        service_path = next(iter(self._services.values()))
        try:
            url = f"{self._base_url}{service_path}"
            response = self._session.get(
                url,
                params={"$format": "json"},
                verify=self._verify_ssl,
                timeout=10,
            )
            return response.status_code < 400
        except Exception as exc:
            logger.warning("OData ping failed: %s", exc)
            return False
