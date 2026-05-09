*&=====================================================================*
*& Function Module : ZAOSAPCON_PING
*& Function Group  : ZAOSAPCON
*&
*& Purpose:
*&   Connectivity test and version handshake.
*&   Call this first from Python to verify the connector is installed,
*&   the RFC user has sufficient authorizations, and the SAP release
*&   matches the minimum required version.
*&
*& RFC-enabled: YES (Remote-Enabled Module)
*&=====================================================================*
FUNCTION ZAOSAPCON_PING.
*"----------------------------------------------------------------------
*"*"Local interface:
*"  EXPORTING
*"     VALUE(EV_VERSION)     TYPE  CHAR10
*"     VALUE(EV_SYSTEM_ID)   TYPE  SYSID
*"     VALUE(EV_CLIENT)      TYPE  MANDT
*"     VALUE(EV_SAP_RELEASE) TYPE  CHAR10
*"     VALUE(EV_HOST)        TYPE  CHAR60
*"     VALUE(EV_RFC_USER)    TYPE  CHAR30
*"     VALUE(EV_TIMESTAMP)   TYPE  TSTMP
*"     VALUE(EV_OK)          TYPE  FLAG
*"     VALUE(ET_MSG)         TYPE  TT_MSG
*"----------------------------------------------------------------------

  DATA: LS_MSG TYPE TY_MSG.

  " Connector version
  EV_VERSION     = GC_CONNECTOR_VERSION.
  EV_SYSTEM_ID   = SY-SYSID.
  EV_CLIENT      = SY-MANDT.
  EV_SAP_RELEASE = SY-SAPRL.
  EV_HOST        = SY-HOST.
  EV_RFC_USER    = SY-UNAME.
  GET TIME STAMP FIELD EV_TIMESTAMP.
  EV_OK          = ABAP_TRUE.

  " Check minimum SAP release (BW on HANA 7.5x = ABAP 7.50+)
  IF SY-SAPRL < '750'.
    LS_MSG-MSGTYPE = 'W'.
    LS_MSG-MSGTEXT = |SAP release { SY-SAPRL } is below recommended 750. Some features may not work.|.
    APPEND LS_MSG TO ET_MSG.
  ENDIF.

  " Check that key BW tables are accessible
  DATA: LV_COUNT TYPE I.
  SELECT COUNT(*) FROM RSDCUBE INTO LV_COUNT.
  IF SY-SUBRC <> 0.
    EV_OK = ABAP_FALSE.
    LS_MSG-MSGTYPE = 'E'.
    LS_MSG-MSGTEXT = 'Cannot access RSDCUBE — check RFC user authorizations (S_TABU_DIS).'.
    APPEND LS_MSG TO ET_MSG.
  ELSE.
    LS_MSG-MSGTYPE = 'S'.
    LS_MSG-MSGTEXT = |Connector ready. BW system { SY-SYSID } / { SY-MANDT }. Release { SY-SAPRL }.|.
    APPEND LS_MSG TO ET_MSG.
  ENDIF.

ENDFUNCTION.
