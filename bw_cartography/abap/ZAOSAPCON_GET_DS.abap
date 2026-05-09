*&---------------------------------------------------------------------*
*& Function Module : ZAOSAPCON_GET_DS
*& Function Group  : ZAOSAPCON
*&
*& Purpose:
*&   Returns DataSources (7.x + 3.x) with decoded XML access attributes.
*&   Specifically extracts the ODP provider name and linked HANA view
*&   from the binary XML stored in the DS access attribute — the same
*&   logic as RSDS_DATASOURCE_SINGLE_GET + SMUM_XML_PARSE used in the
*&   original ABAP report, now exposed as a single RFC call.
*&
*& RFC-enabled: YES
*&---------------------------------------------------------------------*
FUNCTION ZAOSAPCON_GET_DS.
*"----------------------------------------------------------------------
*"*"Local interface:
*"  IMPORTING
*"     VALUE(IV_OBJVERS) TYPE  RSOBJVERS DEFAULT 'A'
*"     VALUE(IV_LANGU)   TYPE  SYLANGU   DEFAULT 'E'
*"  EXPORTING
*"     VALUE(ET_DS_ACCESS) TYPE  TT_DS_ACCESS
*"     VALUE(ET_RETURN)    TYPE  ZAOSIS_TT_RETURN
*"----------------------------------------------------------------------

  DATA: LS_ACCESS     TYPE TY_DS_ACCESS,
        LT_ACCESS_ATTR TYPE RSDS_T_ACCESSATTR,
        LS_ACCESS_ATTR TYPE RSDS_ACCESSATTR,
        LT_XML_DEF    TYPE TABLE OF SMUM_XMLTB,
        LT_RETURN_XML TYPE TABLE OF BAPIRET2,
        LS_RETURN     TYPE TY_RETURN.

  " ----- 7.x DataSources (RSDS) -----
  DATA: LT_RSDS TYPE TABLE OF RSDS,
        LS_RSDS TYPE RSDS.

  SELECT *
    FROM RSDS
    INTO TABLE LT_RSDS
    WHERE OBJVERS = IV_OBJVERS.

  LOOP AT LT_RSDS INTO LS_RSDS.
    CLEAR : LS_ACCESS, LT_ACCESS_ATTR[].

    LS_ACCESS-DATASOURCE = LS_RSDS-DATASOURCE.
    LS_ACCESS-LOGSYS     = LS_RSDS-LOGSYS.
    LS_ACCESS-DSVERS     = '7.x'.

    " Use BW standard API to get the access attribute (contains XML blob)
    CALL FUNCTION 'RSDS_DATASOURCE_SINGLE_GET'
      EXPORTING
        I_DATASOURCE = LS_RSDS-DATASOURCE
        I_LOGSYS     = LS_RSDS-LOGSYS
        I_OBJVERS    = RS_C_OBJVERS-ACTIVE
        I_OLD_DS     = RS_C_TRUE
        I_NEW_DS     = RS_C_TRUE
      IMPORTING
        E_T_DSACCESSATTR = LT_ACCESS_ATTR
      EXCEPTIONS
        NOT_FOUND      = 1
        INTERNAL_ERROR = 2
        OTHERS         = 3.

    IF SY-SUBRC = 0 AND LT_ACCESS_ATTR[] IS NOT INITIAL.
      READ TABLE LT_ACCESS_ATTR INTO LS_ACCESS_ATTR INDEX 1.

      IF LS_ACCESS_ATTR-XML IS NOT INITIAL.
        CLEAR: LT_XML_DEF[], LT_RETURN_XML[].

        CALL FUNCTION 'SMUM_XML_PARSE'
          EXPORTING
            XML_INPUT = LS_ACCESS_ATTR-XML
          TABLES
            XML_TABLE = LT_XML_DEF
            RETURN    = LT_RETURN_XML.

        IF SY-SUBRC = 0.
          " Extract P_ODP attribute: encodes the ODP provider name
          " Format: <provider_internal_name>$<rest>
          SORT LT_XML_DEF BY CNAME.
          READ TABLE LT_XML_DEF INTO DATA(LS_XML_DEF)
            WITH KEY CNAME = 'P_ODP'
            BINARY SEARCH.

          IF SY-SUBRC = 0 AND LS_XML_DEF-CVALUE IS NOT INITIAL.
            FIND FIRST OCCURRENCE OF '$' IN LS_XML_DEF-CVALUE
              RESULTS DATA(LS_FIND).
            IF SY-SUBRC = 0.
              LS_ACCESS-ODP_PROV = LS_XML_DEF-CVALUE(LS_FIND-OFFSET).
            ELSE.
              LS_ACCESS-ODP_PROV = LS_XML_DEF-CVALUE.
            ENDIF.
          ENDIF.

          " Extract P_HANA_VIEW attribute if present
          READ TABLE LT_XML_DEF INTO DATA(LS_XML_HANA)
            WITH KEY CNAME = 'P_HANA_VIEW'
            BINARY SEARCH.
          IF SY-SUBRC = 0.
            LS_ACCESS-HANA_VIEW = LS_XML_HANA-CVALUE.
          ENDIF.
        ENDIF.
      ENDIF.
    ENDIF.

    APPEND LS_ACCESS TO ET_DS_ACCESS.
  ENDLOOP.

  " ----- 3.x OLTPSources (RSOLTPSOURCE) -----
  DATA: LT_OLTP TYPE TABLE OF RSOLTPSOURCE,
        LS_OLTP TYPE RSOLTPSOURCE.

  SELECT *
    FROM RSOLTPSOURCE
    INTO TABLE LT_OLTP
    WHERE OBJVERS = IV_OBJVERS.

  LOOP AT LT_OLTP INTO LS_OLTP.
    CLEAR LS_ACCESS.
    LS_ACCESS-DATASOURCE = LS_OLTP-OLTPSOURCE.
    LS_ACCESS-LOGSYS     = LS_OLTP-LOGSYS.
    LS_ACCESS-DSVERS     = '3.x'.
    APPEND LS_ACCESS TO ET_DS_ACCESS.
  ENDLOOP.

  DESCRIBE TABLE ET_DS_ACCESS LINES DATA(LV_COUNT).
  LS_RETURN-TYPE    = 'S'.
  LS_RETURN-MESSAGE = |{ LV_COUNT } DataSources returned (7.x + 3.x)|.
  APPEND LS_RETURN TO ET_RETURN.

ENDFUNCTION.
