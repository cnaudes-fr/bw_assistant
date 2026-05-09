"""
SAP BTP OAuth2 client for BW Agent.

Authentication flow:
  1. POST to token_url with client_credentials grant
  2. Use Bearer token on subsequent OData requests

Token is cached and refreshed automatically when expired.
"""
import logging
import os
import time
from typing import Any, Optional

logger = logging.getLogger(__name__)

try:
    import requests
    _REQUESTS_AVAILABLE = True
except ImportError:
    _REQUESTS_AVAILABLE = False
    logger.warning("requests not installed — BTP connection unavailable.")


class BTPClient:
    """SAP BTP OData client with OAuth2 client_credentials flow."""

    def __init__(self, btp_config: dict):
        if not _REQUESTS_AVAILABLE:
            raise RuntimeError("requests library not installed: pip install requests")

        self._token_url = btp_config["token_url"]
        self._client_id = os.environ.get("SAP_BTP_CLIENT_ID") or btp_config.get("client_id", "")
        self._client_secret = os.environ.get("SAP_BTP_CLIENT_SECRET") or btp_config.get("client_secret", "")
        self._base_url = btp_config["base_url"].rstrip("/")
        self._verify_ssl = btp_config.get("verify_ssl", True)
        self._services: dict[str, str] = btp_config.get("services", {})

        self._session: Optional[requests.Session] = None
        self._token: Optional[str] = None
        self._token_expires_at: float = 0.0

    # ------------------------------------------------------------------
    # OAuth2 token management
    # ------------------------------------------------------------------

    def _fetch_token(self) -> None:
        logger.info("BTP: fetching OAuth2 token from %s", self._token_url)
        response = requests.post(
            self._token_url,
            data={"grant_type": "client_credentials"},
            auth=(self._client_id, self._client_secret),
            verify=self._verify_ssl,
            timeout=30,
        )
        response.raise_for_status()
        data = response.json()
        self._token = data["access_token"]
        expires_in = int(data.get("expires_in", 3600))
        self._token_expires_at = time.time() + expires_in - 60  # refresh 60s early
        logger.info("BTP: token obtained, expires in %ds", expires_in)

    def _ensure_token(self) -> str:
        if not self._token or time.time() >= self._token_expires_at:
            self._fetch_token()
        return self._token  # type: ignore

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------

    def connect(self) -> None:
        self._session = requests.Session()
        self._session.verify = self._verify_ssl
        self._session.headers.update({"Accept": "application/json"})
        self._ensure_token()
        self._session.headers["Authorization"] = f"Bearer {self._token}"
        logger.info("BTP session initialised for %s", self._base_url)

    def disconnect(self) -> None:
        if self._session:
            self._session.close()
            self._session = None
            logger.info("BTP session closed.")

    def __enter__(self) -> "BTPClient":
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
    ) -> dict | list:
        """GET an OData entity set, refreshing the token if needed."""
        if not self._session:
            raise RuntimeError("BTP session not open. Call connect() first.")

        # Refresh token header if expired
        self._ensure_token()
        self._session.headers["Authorization"] = f"Bearer {self._token}"

        url = f"{self._base_url}{service_path}/{entity_set}"
        query_params = {"$format": "json"}
        if params:
            query_params.update(params)

        logger.debug("BTP GET %s  params=%s", url, query_params)
        response = self._session.get(url, params=query_params, timeout=60)
        response.raise_for_status()

        data = response.json()
        if isinstance(data, dict) and "d" in data:
            inner = data["d"]
            if isinstance(inner, dict) and "results" in inner:
                return inner["results"]
            return inner
        return data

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
        """Query a named service from config."""
        service_path = self._services.get(service_key, service_key)
        params: dict[str, Any] = {"$top": top, "$skip": skip}
        if filter_expr:
            params["$filter"] = filter_expr
        if select_fields:
            params["$select"] = select_fields

        result = self.get(service_path, entity_set, params=params)
        return result if isinstance(result, list) else [result]

    # ------------------------------------------------------------------
    # Ping
    # ------------------------------------------------------------------

    def ping(self) -> bool:
        """Test connectivity by fetching a token and hitting the service root."""
        try:
            self._ensure_token()
            if not self._services:
                return bool(self._token)
            service_path = next(iter(self._services.values()))
            url = f"{self._base_url}{service_path}"
            hdrs = {"Authorization": f"Bearer {self._token}", "Accept": "application/json"}
            response = requests.get(url, headers=hdrs, verify=self._verify_ssl, timeout=10)
            return response.status_code < 400
        except Exception as exc:
            logger.warning("BTP ping failed: %s", exc)
            return False
