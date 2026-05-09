*&---------------------------------------------------------------------*
*& Include ZAOSAPCON_TOP
*&---------------------------------------------------------------------*
*&---------------------------------------------------------------------*
*& Function Group ZAOSAPCON - TOP include
*& Global type definitions shared across all ZAOSAPCON_* function modules
*&
*& Purpose : Provide RFC-enabled read access to BW metadata including
*&           BLOB / RAWSTRING fields that RFC_READ_TABLE cannot handle.
*&
*& All FMs are READ-ONLY. No data modification.
*&---------------------------------------------------------------------*

*----------------------------------------------------------------------*
* Connector version — bump when interface changes
*----------------------------------------------------------------------*
CONSTANTS: GC_CONNECTOR_VERSION TYPE CHAR10 VALUE '1.0.0',
           GC_OBJVERS_ACTIVE     TYPE RSOBJVERS VALUE 'A'.

*----------------------------------------------------------------------*
* Shared return / message structure (used by connector FMs)
*----------------------------------------------------------------------*
TYPES: BEGIN OF TY_MSG,
  MSGTYPE TYPE BAPI_MTYPE,        " S / W / E
  MSGTEXT TYPE BAPI_MSG,
END OF TY_MSG,
TT_MSG TYPE TABLE OF TY_MSG.

*----------------------------------------------------------------------*
* Shared return type
*----------------------------------------------------------------------*
TYPES: BEGIN OF TY_RETURN,
  TYPE    TYPE BAPI_MTYPE,
  ID      TYPE SYMSGID,
  NUMBER  TYPE SYMSGNO,
  MESSAGE TYPE BAPI_MSG,
END OF TY_RETURN,
TT_RETURN TYPE TABLE OF TY_RETURN.

*----------------------------------------------------------------------*
* Generic XML element row (output of SMUM_XML_PARSE)
*----------------------------------------------------------------------*
TYPES: BEGIN OF TY_XML_ELEMENT,
  CTYPE  TYPE SMUM_XMLTB-TYPE,    " S=start tag, E=end tag, A=attribute
  CNAME  TYPE SMUM_XMLTB-CNAME,   " Element or attribute name
  CVALUE TYPE SMUM_XMLTB-CVALUE,  " Value
  LEVEL  TYPE SMUM_XMLTB-HIER,    " Nesting depth
END OF TY_XML_ELEMENT,
TT_XML_ELEMENT TYPE TABLE OF TY_XML_ELEMENT.

*======================================================================*
* Object inventory  →  ZAOSAPCON_GET_OBJECTS
*======================================================================*
TYPES: BEGIN OF TY_OBJECT,
  OBJNM       TYPE CHAR60,         " Object technical name
  OBJTYP      TYPE CHAR10,         " CUBE|MULT|ADSO|ODSO|HCPR|RSDS|ISFS|IOBJ|…
  OBJSTAT     TYPE RSOBJSTAT,
  INFOAREA    TYPE TCTIFAREA,
  EXT_HANA    TYPE CHAR1,          " 'X' = backed by a HANA view
  OBJ_VERS    TYPE CHAR5,          " '3.x' | '7.x' (for DataSources)
  SOURCE_SYST TYPE RSSLOGSYS,      " Logical source system
  SOURCE_VIEW TYPE CHAR60,         " Linked HANA view name (if ODP)
  OBJDESC     TYPE CHAR120,        " Long description (language-dependent)
  CREATEDBY   TYPE CHAR30,
  CREATEDON   TYPE D,
  CHANGEDBY   TYPE CHAR30,
  CH_ON       TYPE D,
  TRKORR      TYPE TRKORR,
  DATATP      TYPE DATATYPE_D,     " For InfoObjects only
  INTLEN      TYPE INTLEN,
  OUTPUTLEN   TYPE OUTPUTLEN,
  CONVEXIT    TYPE CONVEXIT,
  KEYFLAG     TYPE FLAG,
END OF TY_OBJECT,
TT_OBJECT TYPE TABLE OF TY_OBJECT.

*======================================================================*
* Object field structure (decoded from ADSO XML_UI, HCPR components)
*======================================================================*
TYPES: BEGIN OF TY_OBJ_FIELD,
  PARENT_NM   TYPE CHAR60,         " Parent object name (ADSONM, HCPRNM…)
  PARENT_TYPE TYPE CHAR10,
  FIELDNAME   TYPE FIELDNM,
  FIELD_ROLE  TYPE CHAR15,         " KEY | DATA | NAVIGATION | AGGNAV | COMPONENT
  DATATYPE    TYPE DATATYPE_D,
  INTLEN      TYPE INTLEN,
  CONVEXIT    TYPE CONVEXIT,
  KEYFLAG     TYPE FLAG,
  COMP_OBJNM  TYPE CHAR60,         " For HCPR: included provider name
  COMP_OBJTP  TYPE CHAR10,
END OF TY_OBJ_FIELD,
TT_OBJ_FIELD TYPE TABLE OF TY_OBJ_FIELD.

*----------------------------------------------------------------------*
* Advanced DSO (ADSO) — basic info + decoded field structure
*----------------------------------------------------------------------*
TYPES: BEGIN OF TY_ADSO_HEADER,
  ADSONM          TYPE RSOADSONM,      " ADSO technical name
  INFOAREA        TYPE RSINFOAREA,
  HANAMODELFL     TYPE C,              " HANA model flag
  OBJVERS         TYPE RSOBJVERS,
  DESCRIPTION(60) TYPE C,              " English description
END OF TY_ADSO_HEADER,
TT_ADSO_HEADER TYPE TABLE OF TY_ADSO_HEADER,

BEGIN OF TY_HCPR_HEADER,
  HCPRNM          TYPE RSOHCPRNM,      " HCPR technical name
  INFOAREA        TYPE RSINFOAREA,
  HANAMODELFL     TYPE C,              " HANA model flag
  OBJVERS         TYPE RSOBJVERS,
  DESCRIPTION(60) TYPE C,              " English description
END OF TY_HCPR_HEADER,
TT_HCPR_HEADER TYPE TABLE OF TY_HCPR_HEADER,

BEGIN OF TY_ADSO_FIELD,
  ADSONM         TYPE RSOADSONM,
  FIELDNAME(60)  TYPE C,
  FIELD_TYPE     TYPE CHAR10,          " KEY | DATA | NAVIGATION | AGGNAV
  DATATYPE       TYPE DATATYPE_D,
  INTLEN         TYPE INTLEN,
  CONVEXIT       TYPE CONVEXIT,
  KEYFLAG        TYPE FLAG,
END OF TY_ADSO_FIELD,
TT_ADSO_FIELD TYPE TABLE OF TY_ADSO_FIELD.

*----------------------------------------------------------------------*
* Composite Provider (HCPR) component definition
*----------------------------------------------------------------------*
TYPES: BEGIN OF TY_HCPR_COMPONENT,
  HCPRNM     TYPE RSOHCPRNM,
  COMP_TYPE  TYPE CHAR10,          " UNION | JOIN | SOURCE
  COMP_NAME  TYPE CHAR40,          " Included InfoProvider name
  COMP_OBJTP TYPE CHAR40,
END OF TY_HCPR_COMPONENT,
TT_HCPR_COMPONENT TYPE TABLE OF TY_HCPR_COMPONENT.

*----------------------------------------------------------------------*
* DataSource with decoded XML access attribute
*----------------------------------------------------------------------*
TYPES: BEGIN OF TY_DS_ACCESS,
  DATASOURCE TYPE ROOSOURCER,
  LOGSYS     TYPE RSSLOGSYS,
  DSVERS     TYPE CHAR3,           " 3.x or 7.x
  ODP_PROV   TYPE CHAR40,          " ODP provider internal name (from XML)
  HANA_VIEW  TYPE CHAR255,         " Underlying HANA view (if ODP)
  PSASIZE    TYPE I,
END OF TY_DS_ACCESS,
TT_DS_ACCESS TYPE TABLE OF TY_DS_ACCESS.

*======================================================================*
* Data flow / relationship  →  ZAOSAPCON_GET_FLOWS
*======================================================================*
TYPES: BEGIN OF TY_FLOW,
  OBJNM_SRC   TYPE CHAR60,
  SRC_LOGSYS  TYPE RSSLOGSYS,
  OLTPSOURCE  TYPE ROOSOURCER,
  SOURCETYPE  TYPE CHAR10,
  OBJ_TGT     TYPE CHAR60,
  TARGETTYPE  TYPE CHAR10,
  TRFNID      TYPE RSTRANID,
  UPDID       TYPE RSUPDID,
  LINK_TYPE   TYPE CHAR10,         " LOADING | VIRTUAL
END OF TY_FLOW,
TT_FLOW TYPE TABLE OF TY_FLOW.

*======================================================================*
* 7.x Transformation field mapping  →  ZAOSAPCON_GET_MAPPING
*======================================================================*
TYPES: BEGIN OF TY_MAP_7X,
  TRANID            TYPE RSTRANID,
  RULEID            TYPE CHAR10,
  LINENB            TYPE I,
  SOURCENAME        TYPE CHAR60,
  SOURCETYPE        TYPE CHAR10,
  TARGETTYPE        TYPE CHAR10,
  TARGETNAME        TYPE CHAR60,
  HAS_STARTROUTINE  TYPE FLAG,
  CODE_STARTROUTINE TYPE CHAR255,
  HAS_ENDROUTINE    TYPE FLAG,
  CODE_ENDROUTINE   TYPE CHAR255,
  HAS_EXPERT        TYPE FLAG,
  CODE_EXPERT       TYPE CHAR255,
  SEQNR             TYPE I,
  GROUPID           TYPE CHAR10,
  GROUPTYPE         TYPE CHAR10,
  RULETYPE          TYPE CHAR20,   " DIRECT|START|END|FORMULA|ROUTINE|…
  IS_AMDP           TYPE FLAG,
  IS_ABAP           TYPE FLAG,
  PARAMNM           TYPE CHAR40,
  FIELDNM           TYPE FIELDNM,
  FIELDTYPE         TYPE CHAR5,
  READ_SOURCE       TYPE CHAR60,
  CODEID            TYPE CHAR255,
END OF TY_MAP_7X,
TT_MAP_7X TYPE TABLE OF TY_MAP_7X.

*======================================================================*
* 3.x Transfer Structure mapping  →  ZAOSAPCON_GET_MAPPING
*======================================================================*
TYPES: BEGIN OF TY_MAP_3X_TS,
  LOGSYS      TYPE RSSLOGSYS,
  OLTPSOURCE  TYPE ROOSOURCER,
  TRANSTRU    TYPE CHAR30,
  ISOURCE     TYPE RSISOURCE,
  FIELDNM     TYPE FIELDNM,
  IOBJNM      TYPE RSIOBJNM,
  ODSNAME     TYPE CHAR30,
  STARTROUTINE TYPE FLAG,
  GLBCODE     TYPE FLAG,
  IOBJNM_TS   TYPE RSIOBJNM,
  FIXED_VALUE TYPE CHAR60,
  CONVROUT_G  TYPE CONVEXIT,
  CONVROUT_L  TYPE CONVEXIT,
  FORMULA_ID  TYPE CHAR10,
  CONVERSION  TYPE FLAG,
  LINEID      TYPE I,
END OF TY_MAP_3X_TS,
TT_MAP_3X_TS TYPE TABLE OF TY_MAP_3X_TS.

*======================================================================*
* 3.x Update Rule mapping  →  ZAOSAPCON_GET_MAPPING
*======================================================================*
TYPES: BEGIN OF TY_MAP_3X_UP,
  UPDID       TYPE RSUPDID,
  INFOCUBE    TYPE RSINFOCUBE,
  INFOTYPE    TYPE CHAR5,          " KEY | DATA
  ISOURCE     TYPE RSISOURCE,
  EXPERTMODE  TYPE FLAG,
  STARTROUTINE TYPE FLAG,
  RULENO      TYPE CHAR4,
  UPDTYPE     TYPE CHAR5,
  RULETYPE    TYPE CHAR20,         " DIRECT|FORMULA|ROUTINE|NOT MAPPED|READ_ATTR
  ICIOBJNM    TYPE RSIOBJNM,
  CSIOBJNM    TYPE RSIOBJNM,
  ROUTINE     TYPE CHAR4,
  CMIOBJNM    TYPE RSIOBJNM,
  FORMULA_ID  TYPE CHAR10,
  CODEID      TYPE CHAR255,
END OF TY_MAP_3X_UP,
TT_MAP_3X_UP TYPE TABLE OF TY_MAP_3X_UP.

*======================================================================*
* DTP Load statistics  →  ZAOSAPCON_GET_LOAD_STATS
*======================================================================*
TYPES: BEGIN OF TY_LOAD_STAT,
  DTA              TYPE RSSTATMANDTA,
  DTA_TYPE         TYPE CHAR10,
  SRC              TYPE CHAR60,
  SRCTP            TYPE CHAR10,
  LOGSYS           TYPE RSSLOGSYS,
  OLTPSOURCE       TYPE ROOSOURCER,
  UPDMODE          TYPE RSUPDMODE,
  LOAD_STATUS      TYPE CHAR10,    " SUCCESS | ERROR | RUNNING | WAITING
  ACT_STATUS       TYPE CHAR10,
  RECORDS_LOADED   TYPE INT4,
  RECORDS_ACTIVATED TYPE INT4,
  DATE_START       TYPE D,
  TIME_START       TYPE T,
  DATE_END         TYPE D,
  TIME_END         TYPE T,
  TIMESTAMP_START  TYPE RSTIMESTMP,
  TIMESTAMP_END    TYPE RSTIMESTMP,
  PROCESS_TSN      TYPE CHAR23,
END OF TY_LOAD_STAT,
TT_LOAD_STAT TYPE TABLE OF TY_LOAD_STAT.

*----------------------------------------------------------------------*
* Internal work areas for EXEC SQL callbacks
*----------------------------------------------------------------------*
DATA: WA_MAP_7X       TYPE TY_MAP_7X,
      WA_MAP_3X_TS    TYPE TY_MAP_3X_TS,
      WA_MAP_3X_UP    TYPE TY_MAP_3X_UP,
      WA_LOAD_STAT    TYPE TY_LOAD_STAT.
