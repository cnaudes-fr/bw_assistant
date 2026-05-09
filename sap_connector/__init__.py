"""
SAP connector layer for BW Agent.

Provides three connection backends:
  RFCClient    — direct RFC via pyrfc (fastest, requires SAP NW RFC lib)
  ODataClient  — HTTP OData/REST via requests
  BTPClient    — SAP BTP OAuth2 + OData via requests

The SAPConnector facade picks the active backend(s) from config.
"""
from .rfc_client import RFCClient
from .odata_client import ODataClient
from .btp_client import BTPClient
from .connector import SAPConnector

__all__ = ["RFCClient", "ODataClient", "BTPClient", "SAPConnector"]
