*&---------------------------------------------------------------------*
*& Function Module : ZAOSAPCON_GET_HCPR
*& Function Group  : ZAOSAPCON
*&
*& Purpose:
*&   Returns all active Composite Providers (HCPR) with their component
*&   list. Parses RSOHCPR-XML_UI via SMUM_XML_PARSE to extract 'entity'
*&   elements — each encodes a component as OBJECTNAME.TLOGO in CVALUE.
*&   HANA calculation views are handled separately.
*&
*& RFC-enabled: YES
*&---------------------------------------------------------------------*
FUNCTION ZAOSAPCON_GET_HCPR.
*"----------------------------------------------------------------------
*"*"Local interface:
*"  IMPORTING
*"     VALUE(IV_OBJVERS) TYPE  RSOBJVERS DEFAULT 'A'
*"     VALUE(IV_LANGU)   TYPE  SYLANGU   DEFAULT 'E'
*"  EXPORTING
*"     VALUE(ET_HCPR_HEADER)     TYPE  ZAOSIS_TT_ADSO_HEADER
*"     VALUE(ET_HCPR_COMPONENTS) TYPE  TT_HCPR_COMPONENT
*"     VALUE(ET_RETURN)          TYPE  ZAOSIS_TT_RETURN
*"----------------------------------------------------------------------

  DATA: LT_HCPR       TYPE TABLE OF RSOHCPR,
        LS_HCPR       TYPE RSOHCPR,
        LS_HEADER     TYPE TY_ADSO_HEADER,
        LS_COMPONENT  TYPE TY_HCPR_COMPONENT,
        LT_XML_DEF    TYPE TABLE OF SMUM_XMLTB,
        LT_RETURN_XML TYPE TABLE OF BAPIRET2,
        LS_RETURN     TYPE TY_RETURN,
        LV_POS        TYPE I.

  " Read all active HCPR headers
  SELECT *
    FROM RSOHCPR
    INTO TABLE LT_HCPR
    WHERE OBJVERS = IV_OBJVERS.

  IF SY-SUBRC <> 0.
    LS_RETURN-TYPE    = 'W'.
    LS_RETURN-MESSAGE = 'No Composite Providers found'.
    APPEND LS_RETURN TO ET_RETURN.
    RETURN.
  ENDIF.

  " Fetch descriptions
  DATA: LT_DESCR TYPE TABLE OF RSOHCPRT,
        LS_DESCR TYPE RSOHCPRT.

  IF LT_HCPR[] IS NOT INITIAL.
    SELECT HCPRNM, DESCRIPTION
      FROM RSOHCPRT
      INTO TABLE LT_DESCR
      FOR ALL ENTRIES IN LT_HCPR
      WHERE HCPRNM  = LT_HCPR-HCPRNM
        AND COLNAME = ''
        AND LANGU   = IV_LANGU.
    SORT LT_DESCR BY HCPRNM.
  ENDIF.

  LOOP AT LT_HCPR INTO LS_HCPR.

    " Fill header
    CLEAR LS_HEADER.
    LS_HEADER-ADSONM      = LS_HCPR-HCPRNM.
    LS_HEADER-INFOAREA    = LS_HCPR-INFOAREA.
    LS_HEADER-HANAMODELFL = LS_HCPR-HANAMODELFL.
    LS_HEADER-OBJVERS     = LS_HCPR-OBJVERS.

    READ TABLE LT_DESCR INTO LS_DESCR
      WITH KEY HCPRNM = LS_HCPR-HCPRNM
      BINARY SEARCH.
    IF SY-SUBRC = 0.
      LS_HEADER-DESCRIPTION = LS_DESCR-DESCRIPTION.
    ENDIF.
    APPEND LS_HEADER TO ET_HCPR_HEADER.

    " Parse XML_UI to extract component entities
    CHECK LS_HCPR-XML_UI IS NOT INITIAL.

    CLEAR: LT_XML_DEF[], LT_RETURN_XML[].
    CALL FUNCTION 'SMUM_XML_PARSE'
      EXPORTING
        XML_INPUT = LS_HCPR-XML_UI
      TABLES
        XML_TABLE = LT_XML_DEF
        RETURN    = LT_RETURN_XML.

    IF SY-SUBRC <> 0.
      LS_RETURN-TYPE    = 'W'.
      LS_RETURN-MESSAGE = |HCPR { LS_HCPR-HCPRNM }: XML_UI parse failed|.
      APPEND LS_RETURN TO ET_RETURN.
      CONTINUE.
    ENDIF.

    LOOP AT LT_XML_DEF INTO DATA(LS_XML_DEF).
      CHECK LS_XML_DEF-CNAME = 'entity'.

      CLEAR: LS_COMPONENT, LV_POS.
      LS_COMPONENT-HCPRNM = LS_HCPR-HCPRNM.

      " CVALUE format: OBJECTNAME.TLOGO  (e.g. MY_ADSO.ADSO)
      " For HANA views: some/path/VIEWNAME.calculationview
      FIND FIRST OCCURRENCE OF '.calculationview' IN LS_XML_DEF-CVALUE
        MATCH OFFSET LV_POS.

      IF SY-SUBRC = 0 AND LV_POS > 0.
        " HANA calculation view — extract last segment of path as name
        DATA(LV_PATH) = LS_XML_DEF-CVALUE(LV_POS).
        SPLIT LV_PATH AT '/' INTO TABLE DATA(LT_SPLIT).
        DATA(LV_LINES) = LINES( LT_SPLIT ).
        IF LV_LINES > 0.
          READ TABLE LT_SPLIT INDEX LV_LINES INTO DATA(LV_VIEW_NAME).
          LS_COMPONENT-COMP_NAME  = LV_VIEW_NAME.
          LS_COMPONENT-COMP_OBJTP = 'VIEW'.
        ENDIF.
      ELSE.
        " Standard BW object: extract name (before dot) and type (after dot)
        FIND FIRST OCCURRENCE OF '.' IN LS_XML_DEF-CVALUE
          MATCH OFFSET LV_POS.
        IF SY-SUBRC = 0 AND LV_POS > 0.
          LS_COMPONENT-COMP_NAME  = LS_XML_DEF-CVALUE(LV_POS).
          DATA(LV_TYPE_START) = LV_POS + 1.
          DATA(LV_CVALUE_LEN) = STRLEN( LS_XML_DEF-CVALUE ).
          IF LV_TYPE_START < LV_CVALUE_LEN.
            DATA(LV_TYPE_LEN) = LV_CVALUE_LEN - LV_TYPE_START.
            LS_COMPONENT-COMP_OBJTP = LS_XML_DEF-CVALUE+LV_TYPE_START(LV_TYPE_LEN).
          ENDIF.
        ELSE.
          LS_COMPONENT-COMP_NAME = LS_XML_DEF-CVALUE.
        ENDIF.
      ENDIF.

      CHECK LS_COMPONENT-COMP_NAME IS NOT INITIAL.
      APPEND LS_COMPONENT TO ET_HCPR_COMPONENTS.

    ENDLOOP.

  ENDLOOP.

  DESCRIBE TABLE ET_HCPR_HEADER LINES DATA(LV_COUNT).
  LS_RETURN-TYPE    = 'S'.
  LS_RETURN-MESSAGE = |{ LV_COUNT } Composite Providers returned|.
  APPEND LS_RETURN TO ET_RETURN.

ENDFUNCTION.
