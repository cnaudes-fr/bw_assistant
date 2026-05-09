"""
Data models mirroring the ABAP TYPE definitions from ZBC_BW_SYST_CARTO_TOP.
All field names preserved from the original ABAP to ease cross-referencing.
"""
from dataclasses import dataclass, field
from typing import Optional


# ---------------------------------------------------------------------------
# Object List  (≙ TY_OBJECT_LIST / T_OBJ_LIST)
# ---------------------------------------------------------------------------
@dataclass
class ObjectRecord:
    """One row in the master object inventory (→ TAD_BC100)."""
    UNIQ_ID: int = 0
    OBJNM: str = ""               # Object name (max 60)
    INFOAREA: str = ""            # Info area
    VIEW_PACKAGE: str = ""        # HANA package (max 125)
    OBJTYP: str = ""              # Object type code (4 chars)
    OBJSTAT: str = ""             # Status (ACT / DEL …)
    DATATP: str = ""              # Data type
    INTLEN: int = 0               # Internal length
    OUTPUTLEN: int = 0            # Output length
    CONVEXIT: str = ""            # Conversion exit
    FVALEX: str = ""              # Fixed-value flag
    LOWERCASE: str = ""           # Lowercase allowed
    OBJDESC: str = ""             # Description (max 120)
    CREATEDBY: str = ""
    CHANGEDBY: str = ""
    CREATEDON: Optional[str] = None   # Date string YYYYMMDD
    CH_ON: Optional[str] = None
    SOURCE_SYST: str = ""         # Source logical system
    EXT_HANA: str = ""            # HANA model flag
    OBJ_VERS: str = ""            # Object version (3.x / 7.x)
    SOURCE_VIEW: str = ""         # Underlying HANA view name
    OBJNAME: str = ""             # SOBJ_NAME (used for history lookup)
    TRKORR: str = ""              # Last transport order


# ---------------------------------------------------------------------------
# Flow / Relationship  (≙ TY_FLOW_LIST / T_FLOW_LINK)
# ---------------------------------------------------------------------------
@dataclass
class FlowRecord:
    """One data-flow edge between two objects (→ TAD_BC101)."""
    OBJNM_SRC: str = ""           # Source object name
    SRC_LOGSYS: str = ""          # Source logical system
    OLTPSOURCE: str = ""          # DataSource / OLTPSource name
    SOURCETYPE: str = ""          # Source object type
    OBJ_TGT: str = ""             # Target object name
    TARGETTYPE: str = ""          # Target object type
    TRFNID: str = ""              # Transformation ID
    UPDID: str = ""               # Update rule ID
    LINK_TYPE: str = ""           # LOADING | VIRTUAL | …


# ---------------------------------------------------------------------------
# Object detail  (≙ TY_TAD_BC102)
# ---------------------------------------------------------------------------
@dataclass
class ObjectDetailRecord:
    """Detailed flow / DTP info (→ TAD_BC102)."""
    OBJNM_SRC: str = ""
    SRC_LOGSYS: str = ""
    OLTPSOURCE: str = ""
    SOURCETYPE: str = ""
    OBJ_TGT: str = ""
    TRFNID: str = ""
    UPDID: str = ""


# ---------------------------------------------------------------------------
# Mapping  (≙ TY_TAD_BC104)
# ---------------------------------------------------------------------------
@dataclass
class MappingRecord:
    """Field-level mapping between source and target (→ TAD_BC104)."""
    TRFNID: str = ""
    UPDID: str = ""
    SOURCE_FIELD: str = ""
    TARGET_FIELD: str = ""
    MAPPING_TYPE: str = ""        # DIRECT | FORMULA | CONSTANT | …
    FORMULA: str = ""


# ---------------------------------------------------------------------------
# HANA Calculation View  (≙ TY_HANA_CALC_VIEW)
# ---------------------------------------------------------------------------
@dataclass
class HanaCalcView:
    PACKAGE_ID: str = ""
    OBJECT_NAME: str = ""
    OBJECT_SUFFIX: str = ""
    VERSION_ID: int = 0
    ACTIVATED_AT: str = ""
    ACTIVATED_BY: str = ""


# ---------------------------------------------------------------------------
# DataSource details  (≙ TY_DATA_SOURCE_DETAILS)
# ---------------------------------------------------------------------------
@dataclass
class DataSourceDetails:
    DATASOURCE: str = ""
    LOGSYS: str = ""
    DSVERS: str = ""              # "3.x" or "7.x"
    PSASIZE: int = 0
    XML: Optional[bytes] = None


# ---------------------------------------------------------------------------
# Update rule info  (≙ TY_UPDR_INFO / T_UPD_INFO)
# ---------------------------------------------------------------------------
@dataclass
class UpdateRuleInfo:
    UPDID: str = ""
    LOGSYS: str = ""
    OLTPSOURCE: str = ""
    INFOCUBE: str = ""
    ISOURCE: str = ""
    COMSTRU: str = ""


# ---------------------------------------------------------------------------
# Load information  (≙ TY_LOAD_INFO)
# ---------------------------------------------------------------------------
@dataclass
class LoadInfo:
    STATUS_TEXT: str = ""
    DTA: str = ""
    DTA_TYPE: str = ""
    RNR: str = ""
    PARTNR: str = ""
    STATUS: str = ""
    STATUS_OUT: str = ""
    TSTATUS: str = ""
    ODSRNRSID: str = ""
    ODSRNR: str = ""
    DATUM_ANF: Optional[str] = None
    DATUM_VERB: Optional[str] = None
    ZEIT_ANF: Optional[str] = None
    ZEIT_VERB: Optional[str] = None
    TS_ENTRY_MADE: Optional[str] = None
    LOGDPID: str = ""
    ISOURCE: str = ""
    LOGSYS: str = ""
    OLTPSOURCE: str = ""
    UPDMODE: str = ""
    ANZ_RECS: int = 0
    INSERT_RECS: int = 0
    REPAIR_FULL: str = ""
    TIMESTAMP_ANF: Optional[str] = None
    TIMESTAMP_VERB: Optional[str] = None
    SOURCE_DTA: str = ""
    SOURCE_DTA_TYPE: str = ""
    LINESREADLONG: int = 0
    LINESTRANSFERREDLONG: int = 0
    ACTIVE_TIMESTAMP: Optional[str] = None
    STATUS_ACT: str = ""
    ACTIVATED_RECS: int = 0


# ---------------------------------------------------------------------------
# Object type constants  (≙ ABAP constants C_xxx_TYPE)
# ---------------------------------------------------------------------------
class ObjectType:
    CUBE = "CUBE"      # InfoCube (basic)
    MULT = "MULT"      # MultiProvider
    VIRT = "VIRT"      # VirtualProvider
    HYBD = "HYBD"      # Hybrid Provider
    ODSO = "ODSO"      # Classic DSO
    ADSO = "ADSO"      # Advanced DSO
    HCPR = "HCPR"      # Composite Provider
    MD   = "IOBJ"      # Master Data / InfoObject
    RSDS = "RSDS"      # DataSource (7.x)
    ISFS = "ISFS"      # InfoSource
    TRCS = "TRCS"      # Transformation / InfoSource 3.x
    VIEW = "VIEW"      # HANA Calculation View
    OOVI = "OOVI"      # Open ODS View
    DEST = "DEST"      # Open Hub Destination
    AGGL = "AGGL"      # Aggregation Level
    QRY  = "QRY "      # BEx Query
    FILE = "FILE"      # Logical file
    DDIC = "DDIC"      # DDIC table (Z/Y)
    APD  = "APD "      # APD Process


class LinkType:
    LOADING = "LOADING"
    VIRTUAL = "VIRTUAL"
