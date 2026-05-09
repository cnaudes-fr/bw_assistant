*&---------------------------------------------------------------------*
*& Function Module : ZAOSAPCON_GET_ADSO
*& Function Group  : ZAOSAPCON
*&
*& Purpose:
*&   Returns all active Advanced DSOs with their field structure.
*&   Reads RSOADSO.XML_UI (RAWSTRING) and decodes it via SMUM_XML_PARSE
*&   to extract the ADSO field list with types and key flags.
*&   This bypasses the RFC_READ_TABLE limitation on RAWSTRING columns.
*&
*& RFC-enabled: YES (Remote-Enabled Module)
*&---------------------------------------------------------------------*
FUNCTION ZAOSAPCON_GET_ADSO.
*"----------------------------------------------------------------------
*"*"Local interface:
*"  IMPORTING
*"     VALUE(IV_OBJVERS) TYPE  RSOBJVERS DEFAULT 'A'
*"     VALUE(IV_LANGU)   TYPE  SYLANGU   DEFAULT 'E'
*"  EXPORTING
*"     VALUE(ET_ADSO_HEADER) TYPE  ZAOSIS_TT_ADSO_HEADER
*"     VALUE(ET_ADSO_FIELDS) TYPE  ZAOSIS_TT_ADSO_FIELDS
*"     VALUE(ET_RETURN)      TYPE  ZAOSIS_TT_RETURN
*"----------------------------------------------------------------------

  DATA: LT_ADSO       TYPE TABLE OF RSOADSO,
        LS_ADSO       TYPE RSOADSO,
        LS_HEADER     TYPE TY_ADSO_HEADER,
        LS_FIELD      TYPE TY_ADSO_FIELD,
        LT_XML_DEF    TYPE TABLE OF SMUM_XMLTB,
        LS_XML        TYPE SMUM_XMLTB,
        LT_RETURN_XML TYPE TABLE OF BAPIRET2,
        LS_RETURN     TYPE TY_RETURN.

  FIELD-SYMBOLS: <FS_XML> TYPE SMUM_XMLTB.

  " Read all active ADSOs (RAWSTRING XML_UI is accessible here in ABAP)
  SELECT *
    FROM RSOADSO
    INTO TABLE LT_ADSO
    WHERE OBJVERS = IV_OBJVERS.

  IF SY-SUBRC <> 0.
    LS_RETURN-TYPE    = 'W'.
    LS_RETURN-MESSAGE = 'No ADSO objects found'.
    APPEND LS_RETURN TO ET_RETURN.
    RETURN.
  ENDIF.

  " Fetch English descriptions
  DATA: LT_DESCR TYPE TABLE OF RSOADSOT,
        LS_DESCR TYPE RSOADSOT.

  IF LT_ADSO[] IS NOT INITIAL.
    SELECT ADSONM, DESCRIPTION
      FROM RSOADSOT
      INTO TABLE LT_DESCR
      FOR ALL ENTRIES IN LT_ADSO
      WHERE ADSONM  = LT_ADSO-ADSONM
        AND TTYP    = 'EUSR'
        AND LANGU   = IV_LANGU
        AND OBJVERS = IV_OBJVERS.
    SORT LT_DESCR BY ADSONM.
  ENDIF.

  LOOP AT LT_ADSO INTO LS_ADSO.

    " --- Fill header record ---
    CLEAR LS_HEADER.
    LS_HEADER-ADSONM      = LS_ADSO-ADSONM.
    LS_HEADER-INFOAREA    = LS_ADSO-INFOAREA.
    LS_HEADER-HANAMODELFL = LS_ADSO-HANAMODELFL.
    LS_HEADER-OBJVERS     = LS_ADSO-OBJVERS.

    READ TABLE LT_DESCR INTO LS_DESCR
      WITH KEY ADSONM = LS_ADSO-ADSONM
      BINARY SEARCH.
    IF SY-SUBRC = 0.
      LS_HEADER-DESCRIPTION = LS_DESCR-DESCRIPTION.
    ENDIF.

    APPEND LS_HEADER TO ET_ADSO_HEADER.

    " --- Decode XML_UI to extract field structure ---
    CHECK LS_ADSO-XML_UI IS NOT INITIAL.

    CLEAR: LT_XML_DEF[], LT_RETURN_XML[].

    CALL FUNCTION 'SMUM_XML_PARSE'
      EXPORTING
        XML_INPUT = LS_ADSO-XML_UI
      TABLES
        XML_TABLE = LT_XML_DEF
        RETURN    = LT_RETURN_XML.

    IF SY-SUBRC <> 0 OR LT_RETURN_XML[] IS NOT INITIAL.
      READ TABLE LT_RETURN_XML INTO DATA(LS_XML_ERR) INDEX 1.
      LS_RETURN-TYPE    = 'W'.
      LS_RETURN-MESSAGE = |ADSO { LS_ADSO-ADSONM }: XML_UI parse failed - { LS_XML_ERR-MESSAGE }|.
      APPEND LS_RETURN TO ET_RETURN.
      CONTINUE.
    ENDIF.

    " Parse the XML_TABLE to extract field definitions.
    " XML structure from SMUM_XML_PARSE for ADSO:
    " <adso name="...">
    "   <fields>
    "     <field name="..." type="KEY|DATA|NAVIGATION" datatype="..." len="..." />
    "   </fields>
    " </adso>
    "
    " We traverse the element list looking for 'field' elements and their attributes.

    DATA: LV_IN_FIELD     TYPE FLAG VALUE ABAP_FALSE,
          LV_FIELD_NAME   TYPE FIELDNM,
          LV_FIELD_TYPE   TYPE CHAR10,
          LV_DATATYPE     TYPE DATATYPE_D,
          LV_INTLEN       TYPE INTLEN,
          LV_CONVEXIT     TYPE CONVEXIT,
          LV_KEYFLAG      TYPE FLAG.

    LOOP AT LT_XML_DEF ASSIGNING <FS_XML>.
      CASE <FS_XML>-CTYPE.

        WHEN 'S'.  " Start tag
          IF <FS_XML>-CNAME = 'field'.
            LV_IN_FIELD   = ABAP_TRUE.
            CLEAR: LV_FIELD_NAME, LV_FIELD_TYPE, LV_DATATYPE,
                   LV_INTLEN, LV_CONVEXIT, LV_KEYFLAG.
          ELSEIF <FS_XML>-CNAME = 'fields' OR <FS_XML>-CNAME = 'adso'.
            CLEAR LV_IN_FIELD.
          ENDIF.

        WHEN 'A'.  " Attribute of current element
          IF LV_IN_FIELD = ABAP_TRUE.
            CASE <FS_XML>-CNAME.
              WHEN 'name'     . LV_FIELD_NAME = <FS_XML>-CVALUE.
              WHEN 'type'     . LV_FIELD_TYPE = <FS_XML>-CVALUE.
              WHEN 'datatype' . LV_DATATYPE   = <FS_XML>-CVALUE.
              WHEN 'intlen'   . LV_INTLEN     = <FS_XML>-CVALUE.
              WHEN 'convexit' . LV_CONVEXIT   = <FS_XML>-CVALUE.
              WHEN 'keyflag'  .
                IF <FS_XML>-CVALUE = 'X' OR <FS_XML>-CVALUE = '1'.
                  LV_KEYFLAG = ABAP_TRUE.
                ENDIF.
            ENDCASE.
          ENDIF.

        WHEN 'E'.  " End tag
          IF <FS_XML>-CNAME = 'field' AND LV_IN_FIELD = ABAP_TRUE.
            " Emit field record
            CLEAR LS_FIELD.
            LS_FIELD-ADSONM     = LS_ADSO-ADSONM.
            LS_FIELD-FIELDNAME  = LV_FIELD_NAME.
            LS_FIELD-FIELD_TYPE = LV_FIELD_TYPE.
            LS_FIELD-DATATYPE   = LV_DATATYPE.
            LS_FIELD-INTLEN     = LV_INTLEN.
            LS_FIELD-CONVEXIT   = LV_CONVEXIT.
            LS_FIELD-KEYFLAG    = LV_KEYFLAG.
            APPEND LS_FIELD TO ET_ADSO_FIELDS.
            CLEAR LV_IN_FIELD.
          ENDIF.

      ENDCASE.
    ENDLOOP.

  ENDLOOP.

  DESCRIBE TABLE ET_ADSO_HEADER LINES DATA(LV_COUNT).
  LS_RETURN-TYPE    = 'S'.
  LS_RETURN-MESSAGE = |{ LV_COUNT } ADSO objects returned|.
  APPEND LS_RETURN TO ET_RETURN.

ENDFUNCTION.
