"""
BW Object type catalogue.

Each entry maps a logical object type to:
- label         : human-readable name
- main_table    : primary SAP table
- text_table    : description/text table (if any)
- key_field     : primary key field name in main_table
- text_field    : description field in text_table
- safe_fields   : fields safe for RFC_READ_TABLE (no BLOB/STRING columns)
- where_active  : standard WHERE clause to filter active objects
- description   : short explanation for the Claude agent
"""
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class ObjectTypeInfo:
    label: str
    main_table: str
    text_table: Optional[str]
    key_field: str
    text_field: Optional[str]
    safe_fields: list[str]
    where_active: str
    description: str
    extra_tables: dict[str, str] = field(default_factory=dict)  # name → purpose


BW_OBJECT_TYPES: dict[str, ObjectTypeInfo] = {

    # --- InfoProviders / Storage objects ---
    "CUBE": ObjectTypeInfo(
        label="InfoCube / MultiProvider",
        main_table="RSDCUBE",
        text_table="RSDCUBET",
        key_field="INFOCUBE",
        text_field="TXTLG",
        safe_fields=["INFOCUBE", "INFOAREA", "CUBETYPE", "OBJSTAT", "HANAMODELFL",
                     "OBJVERS", "TIMESTMP"],
        where_active="OBJVERS EQ 'A'",
        description="Classic InfoCubes and MultiProviders (CUBETYPE: INFOCUBE/MULTIPROVIDER).",
        extra_tables={"RSDICMULTIIOBJ": "MultiProvider components"},
    ),

    "ODSO": ObjectTypeInfo(
        label="Classic DSO (DataStore Object)",
        main_table="RSDODSO",
        text_table="RSDODSOT",
        key_field="ODSOBJECT",
        text_field="TXTLG",
        safe_fields=["ODSOBJECT", "INFOAREA", "HANAMODELFL", "OBJVERS", "TIMESTMP"],
        where_active="OBJVERS EQ 'A'",
        description="Classic DataStore Objects (write-optimised, standard, direct-update).",
    ),

    "ADSO": ObjectTypeInfo(
        label="Advanced DSO (aDSO)",
        main_table="RSOADSO",
        text_table="RSOADSOT",
        key_field="ADSONM",
        text_field="DESCRIPTION",
        safe_fields=["ADSONM", "INFOAREA", "HANAMODELFL", "OBJVERS"],
        where_active="OBJVERS EQ 'A'",
        description="Advanced DataStore Objects (BW/4HANA generation).",
    ),

    "HCPR": ObjectTypeInfo(
        label="CompositeProvider (HCPR)",
        main_table="RSOHCPR",
        text_table="RSOHCPRT",
        key_field="HCPRNM",
        text_field="DESCRIPTION",
        safe_fields=["HCPRNM", "INFOAREA", "OBJSTAT", "HANAMODELFL", "OBJVERS"],
        where_active="OBJVERS EQ 'A'",
        description="CompositeProviders / Hybrid Providers combining multiple sources.",
    ),

    "OOVI": ObjectTypeInfo(
        label="Open ODS View",
        main_table="RSFBP",
        text_table=None,
        key_field="FBPNAME",
        text_field=None,
        safe_fields=["FBPNAME", "INFOAREA", "OBJSTAT", "OBJVERS"],
        where_active="OBJVERS EQ 'A'",
        description="Open ODS Views — virtual providers over any data source.",
        extra_tables={
            "RSFBPFIELD": "Field definitions",
            "RSFBPSOURCE": "Source system mapping",
            "RSFBPSEMANTICS": "Semantic mapping",
        },
    ),

    "AGGL": ObjectTypeInfo(
        label="Aggregation Level",
        main_table="RSPLS_ALVL",
        text_table=None,
        key_field="AGGRLEVEL",
        text_field=None,
        safe_fields=["AGGRLEVEL", "INFOAREA", "OBJSTAT", "INFOPROV", "OBJVERS"],
        where_active="OBJVERS EQ 'A'",
        description="Aggregation Levels for Integrated Planning.",
    ),

    # --- Data flow ---
    "TRAN": ObjectTypeInfo(
        label="Transformation",
        main_table="RSTRAN",
        text_table=None,
        key_field="TRANID",
        text_field=None,
        safe_fields=["TRANID", "SOURCENAME", "SOURCETYPE", "SOURCESUBTYPE",
                     "TARGETNAME", "TARGETTYPE", "OBJVERS"],
        where_active="OBJVERS EQ 'A'",
        description="Transformation rules linking source and target objects.",
    ),

    "DTP": ObjectTypeInfo(
        label="Data Transfer Process (DTP)",
        main_table="RSBKDTP",
        text_table="RSBKDTPT",
        key_field="DTPNM",
        text_field="TXTLG",
        safe_fields=["DTPNM", "SOURCENM", "SOURCETYPE", "TARGETNM", "TARGETTYPE",
                     "OBJSTAT", "LOGSYS", "OBJVERS"],
        where_active="OBJVERS EQ 'A'",
        description="Data Transfer Processes — execution units between source and target.",
    ),

    "UPDR": ObjectTypeInfo(
        label="Update Rules (3.x)",
        main_table="RSUPDINFO",
        text_table=None,
        key_field="UPDID",
        text_field=None,
        safe_fields=["UPDID", "INFOCUBE", "ISOURCE", "OBJVERS"],
        where_active="OBJVERS EQ 'A'",
        description="Classic 3.x Update Rules (predecessor of Transformations).",
    ),

    # --- Extraction ---
    "RSDS": ObjectTypeInfo(
        label="DataSource (7.x)",
        main_table="RSDS",
        text_table="RSDST",
        key_field="DATASOURCE",
        text_field="TXTLG",
        safe_fields=["DATASOURCE", "LOGSYS", "APPLNM", "OBJVERS", "TIMESTMP"],
        where_active="OBJVERS EQ 'A'",
        description="7.x DataSources (extraction structures from source systems).",
    ),

    "OLTP": ObjectTypeInfo(
        label="DataSource (3.x / OLTP)",
        main_table="RSOLTPSOURCE",
        text_table=None,
        key_field="OLTPSOURCE",
        text_field=None,
        safe_fields=["OLTPSOURCE", "LOGSYS", "APPLNM", "OBJVERS"],
        where_active="OBJVERS EQ 'A'",
        description="Classic 3.x OLTP DataSources.",
    ),

    "ISFS": ObjectTypeInfo(
        label="InfoSource",
        main_table="RSIS",
        text_table="RSIST",
        key_field="ISOURCE",
        text_field="TXTLG",
        safe_fields=["ISOURCE", "APPLNM", "COMSTRU", "OBJVERS", "TIMESTMP"],
        where_active="OBJVERS EQ 'A'",
        description="InfoSources — intermediate staging structures.",
    ),

    # --- Reporting ---
    "QRY": ObjectTypeInfo(
        label="BEx Query",
        main_table="RSRREPDIR",
        text_table="RSZELTTXT",
        key_field="COMPID",
        text_field="TXTLG",
        safe_fields=["COMPID", "COMPUID", "INFOCUBE", "OBJSTAT", "OBJVERS"],
        where_active="OBJVERS EQ 'A'",
        description="BEx Queries (reporting definitions on InfoProviders).",
    ),

    "DEST": ObjectTypeInfo(
        label="Open Hub Destination",
        main_table="RSBOHDEST",
        text_table="RSBOHDESTT",
        key_field="OHDEST",
        text_field="TXTLG",
        safe_fields=["OHDEST", "BWAPPL", "OBJSTAT", "OBJVERS"],
        where_active="OBJVERS EQ 'A'",
        description="Open Hub Destinations — data export endpoints.",
    ),

    # --- Master data ---
    "IOBJ": ObjectTypeInfo(
        label="InfoObject (Characteristic / Key Figure)",
        main_table="RSDCHABAS",
        text_table="RSDIOBJT",
        key_field="CHABASNM",
        text_field="TXTLG",
        safe_fields=["CHABASNM", "INFOAREA", "DATATP", "INTLEN", "OUTPUTLEN",
                     "CONVEXIT", "IOBJTP", "OBJVERS", "TIMESTMP"],
        where_active="OBJVERS EQ 'A'",
        description="InfoObjects — characteristics (attributes, texts, hierarchies) "
                    "and key figures.",
    ),

    # --- Process chains ---
    "PRCH": ObjectTypeInfo(
        label="Process Chain",
        main_table="RSPCCHAIN",
        text_table="RSPCCHAIND",
        key_field="CHAIN_ID",
        text_field="DESCRIPT",
        safe_fields=["CHAIN_ID", "OBJSTAT", "OBJVERS"],
        where_active="OBJVERS EQ 'A'",
        description="Process Chains — scheduled loading sequences.",
        extra_tables={"RSPCVARIANT": "Process chain variants/steps"},
    ),

    # --- Semantically Partitioned Objects (BW 7.x) ---
    "SPO": ObjectTypeInfo(
        label="Semantically Partitioned Object (SPO)",
        main_table="RSSPART",
        text_table="RSSPARTT",
        key_field="SPARTOBJ",
        text_field="TXTLG",
        safe_fields=["SPARTOBJ", "INFOAREA", "OBJSTAT", "OBJVERS", "TIMESTMP"],
        where_active="OBJVERS EQ 'A'",
        description="Semantically Partitioned Objects (BW 7.x) — InfoProviders partitioned "
                    "by a characteristic (e.g. company code), each partition backed by its "
                    "own physical InfoCube or DSO.",
        extra_tables={"RSSPARTPART": "Individual partition definitions (partition key values)"},
    ),

    # --- InfoAreas ---
    "AREA": ObjectTypeInfo(
        label="InfoArea",
        main_table="RSDAREA",
        text_table="RSDATXT",
        key_field="INFOAREA",
        text_field="TXTLG",
        safe_fields=["INFOAREA", "PARENTAREA", "OBJVERS"],
        where_active="OBJVERS EQ 'A'",
        description="InfoAreas — organisational hierarchy for BW objects.",
    ),

    # --- Source systems ---
    "SRCS": ObjectTypeInfo(
        label="Source System",
        main_table="RSBASIDOC",
        text_table=None,
        key_field="SLOGSYS",
        text_field=None,
        safe_fields=["SLOGSYS", "OBJSTAT", "SYSTYPE"],
        where_active="",
        description="Source systems connected to the BW system.",
    ),
}


def get_object_type_info(object_type: str) -> Optional[ObjectTypeInfo]:
    """Return ObjectTypeInfo for a given type code (case-insensitive)."""
    return BW_OBJECT_TYPES.get(object_type.upper())


def list_object_types_summary() -> list[dict]:
    """Return a compact summary of all object types for Claude."""
    return [
        {
            "code": code,
            "label": info.label,
            "main_table": info.main_table,
            "description": info.description,
        }
        for code, info in BW_OBJECT_TYPES.items()
    ]
