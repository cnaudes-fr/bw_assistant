*&=====================================================================*
*& Function Module : ZAOSAPCON_GET_OBJECTS
*& Function Group  : ZAOSAPCON
*&
*& Purpose:
*&   Returns the complete BW object inventory in a single RFC call.
*&   Covers all object types from the original SCAN_OBJECTS form:
*&   InfoCubes, MultiProviders, Classic/Advanced DSOs, Composite Providers,
*&   InfoSources, DataSources (7.x + 3.x), Master Data / InfoObjects,
*&   Aggregation Levels, Open ODS Views, Open Hub Destinations,
*&   BEx Queries, APD Processes, Logical Files, Z/Y DDIC Tables.
*&
*&   Additionally returns:
*&   - ET_OBJ_FIELDS: ADSO field structure decoded from XML_UI,
*&                    HCPR component list
*&   These require SMUM_XML_PARSE and cannot be retrieved by RFC_READ_TABLE.
*&
*& RFC-enabled: YES
*&=====================================================================*
FUNCTION ZAOSAPCON_GET_OBJECTS.
*"----------------------------------------------------------------------
*"*"Local interface:
*"  IMPORTING
*"     VALUE(IV_LANGU)      TYPE  SYLANGU   DEFAULT 'E'
*"     VALUE(IV_DATE_FROM)  TYPE  SYDATUM   OPTIONAL
*"     VALUE(IV_DATE_TO)    TYPE  SYDATUM   OPTIONAL
*"  EXPORTING
*"     VALUE(ET_OBJECTS)    TYPE  TT_OBJECT
*"     VALUE(ET_OBJ_FIELDS) TYPE  TT_OBJ_FIELD
*"     VALUE(ET_MSG)        TYPE  TT_MSG
*"----------------------------------------------------------------------

  DATA: LS_OBJ     TYPE TY_OBJECT,
        LS_FIELD   TYPE TY_OBJ_FIELD,
        LS_MSG     TYPE TY_MSG,
        LV_TOTAL   TYPE I.

  " Date range for TIMESTMP filter (yyyymmddhhmmss format)
  DATA: LV_TS_FROM(14) TYPE C,
        LV_TS_TO(14)   TYPE C.

  IF IV_DATE_FROM IS SUPPLIED AND IV_DATE_FROM IS NOT INITIAL.
    LV_TS_FROM = IV_DATE_FROM && '000000'.
  ENDIF.
  IF IV_DATE_TO IS SUPPLIED AND IV_DATE_TO IS NOT INITIAL.
    LV_TS_TO = IV_DATE_TO && '235959'.
  ENDIF.

*----------------------------------------------------------------------*
* 1. InfoCubes / MultiProviders / VirtualProviders / HybridProviders
*----------------------------------------------------------------------*
  SELECT C~INFOCUBE AS OBJNM,
         CASE C~CUBETYPE
           WHEN 'B' THEN 'CUBE'
           WHEN 'M' THEN 'MULT'
           WHEN 'V' THEN 'VIRT'
           WHEN 'H' THEN 'HYBD'
           ELSE C~CUBETYPE
         END AS OBJTYP,
         C~OBJSTAT,
         C~INFOAREA,
         C~HANAMODELFL AS EXT_HANA,
         T~TXTLG AS OBJDESC
    FROM RSDCUBE AS C
    LEFT OUTER JOIN RSDCUBET AS T
      ON C~INFOCUBE = T~INFOCUBE AND C~OBJVERS = T~OBJVERS AND T~LANGU = @IV_LANGU
    INTO TABLE @DATA(LT_CUBES)
    WHERE C~OBJVERS = 'A'
      AND ( @LV_TS_FROM = '' OR C~TIMESTMP >= @LV_TS_FROM )
      AND ( @LV_TS_TO   = '' OR C~TIMESTMP <= @LV_TS_TO   ).

  LOOP AT LT_CUBES INTO DATA(LS_CUBE).
    MOVE-CORRESPONDING LS_CUBE TO LS_OBJ.
    INSERT LS_OBJ INTO TABLE ET_OBJECTS.
  ENDLOOP.

*----------------------------------------------------------------------*
* 2. Classic DSOs
*----------------------------------------------------------------------*
  SELECT O~ODSOBJECT AS OBJNM,
         'ODSO' AS OBJTYP,
         'ACT' AS OBJSTAT,
         O~INFOAREA,
         O~HANAMODELFL AS EXT_HANA,
         T~TXTLG AS OBJDESC
    FROM RSDODSO AS O
    LEFT OUTER JOIN RSDODSOT AS T
      ON O~ODSOBJECT = T~ODSOBJECT AND O~OBJVERS = T~OBJVERS AND T~LANGU = @IV_LANGU
    INTO TABLE @DATA(LT_ODSO)
    WHERE O~OBJVERS = 'A'
      AND ( @LV_TS_FROM = '' OR O~TIMESTMP >= @LV_TS_FROM )
      AND ( @LV_TS_TO   = '' OR O~TIMESTMP <= @LV_TS_TO   ).

  LOOP AT LT_ODSO INTO DATA(LS_ODSO).
    MOVE-CORRESPONDING LS_ODSO TO LS_OBJ.
    INSERT LS_OBJ INTO TABLE ET_OBJECTS.
  ENDLOOP.

*----------------------------------------------------------------------*
* 3. Advanced DSOs — header only (fields decoded separately below)
*    NOTE: XML_UI is RAWSTRING → cannot use RFC_READ_TABLE from Python
*          This FM reads it directly in ABAP and decodes with SMUM_XML_PARSE
*----------------------------------------------------------------------*
  SELECT A~ADSONM AS OBJNM,
         'ADSO' AS OBJTYP,
         'ACT' AS OBJSTAT,
         A~INFOAREA,
         A~HANAMODELFL AS EXT_HANA,
         T~DESCRIPTION AS OBJDESC,
         A~XML_UI
    FROM RSOADSO AS A
    LEFT OUTER JOIN RSOADSOT AS T
      ON A~ADSONM = T~ADSONM AND T~TTYP = 'EUSR' AND T~LANGU = @IV_LANGU
    INTO TABLE @DATA(LT_ADSO)
    WHERE A~OBJVERS = 'A'
      AND ( @LV_TS_FROM = '' OR A~TIMESTMP >= @LV_TS_FROM )
      AND ( @LV_TS_TO   = '' OR A~TIMESTMP <= @LV_TS_TO   ).

  LOOP AT LT_ADSO INTO DATA(LS_ADSO).
    CLEAR LS_OBJ.
    LS_OBJ-OBJNM    = LS_ADSO-ADSONM.
    LS_OBJ-OBJTYP   = 'ADSO'.
    LS_OBJ-OBJSTAT  = 'ACT'.
    LS_OBJ-INFOAREA = LS_ADSO-INFOAREA.
    LS_OBJ-EXT_HANA = LS_ADSO-HANAMODELFL.
    LS_OBJ-OBJDESC  = LS_ADSO-DESCRIPTION.
    INSERT LS_OBJ INTO TABLE ET_OBJECTS.

    " ---- Decode XML_UI to extract ADSO field structure ----
    CHECK LS_ADSO-XML_UI IS NOT INITIAL.

    DATA: LT_XML TYPE TABLE OF SMUM_XMLTB,
          LT_RET TYPE TABLE OF BAPIRET2.

    CLEAR: LT_XML[], LT_RET[].
    CALL FUNCTION 'SMUM_XML_PARSE'
      EXPORTING  XML_INPUT = LS_ADSO-XML_UI
      TABLES     XML_TABLE = LT_XML  RETURN = LT_RET.

    IF SY-SUBRC <> 0.
      LS_MSG-MSGTYPE = 'W'.
      LS_MSG-MSGTEXT = |ADSO { LS_ADSO-ADSONM }: XML_UI parse failed|.
      APPEND LS_MSG TO ET_MSG.
      CONTINUE.
    ENDIF.

    DATA: LV_IN_FIELD  TYPE FLAG,
          LV_FLD_NM    TYPE FIELDNM,
          LV_FLD_ROLE  TYPE CHAR15,
          LV_DATATP    TYPE DATATYPE_D,
          LV_INTLEN    TYPE INTLEN,
          LV_CONVEX    TYPE CONVEXIT,
          LV_KEYFLAG   TYPE FLAG.

    LOOP AT LT_XML INTO DATA(LS_XML).
      CASE LS_XML-CTYPE.
        WHEN 'S'.
          IF LS_XML-CNAME = 'field'.
            LV_IN_FIELD = ABAP_TRUE.
            CLEAR: LV_FLD_NM, LV_FLD_ROLE, LV_DATATP, LV_INTLEN, LV_CONVEX, LV_KEYFLAG.
          ENDIF.
        WHEN 'A'.
          IF LV_IN_FIELD = ABAP_TRUE.
            CASE LS_XML-CNAME.
              WHEN 'name'     . LV_FLD_NM   = LS_XML-CVALUE.
              WHEN 'type'     . LV_FLD_ROLE = LS_XML-CVALUE.
              WHEN 'datatype' . LV_DATATP   = LS_XML-CVALUE.
              WHEN 'intlen'   . LV_INTLEN   = LS_XML-CVALUE.
              WHEN 'convexit' . LV_CONVEX   = LS_XML-CVALUE.
              WHEN 'keyflag'  .
                IF LS_XML-CVALUE = 'X' OR LS_XML-CVALUE = '1'.
                  LV_KEYFLAG = ABAP_TRUE.
                ENDIF.
            ENDCASE.
          ENDIF.
        WHEN 'E'.
          IF LS_XML-CNAME = 'field' AND LV_IN_FIELD = ABAP_TRUE.
            CLEAR LS_FIELD.
            LS_FIELD-PARENT_NM   = LS_ADSO-ADSONM.
            LS_FIELD-PARENT_TYPE = 'ADSO'.
            LS_FIELD-FIELDNAME   = LV_FLD_NM.
            LS_FIELD-FIELD_ROLE  = LV_FLD_ROLE.
            LS_FIELD-DATATYPE    = LV_DATATP.
            LS_FIELD-INTLEN      = LV_INTLEN.
            LS_FIELD-CONVEXIT    = LV_CONVEX.
            LS_FIELD-KEYFLAG     = LV_KEYFLAG.
            APPEND LS_FIELD TO ET_OBJ_FIELDS.
            CLEAR LV_IN_FIELD.
          ENDIF.
      ENDCASE.
    ENDLOOP.
  ENDLOOP.

*----------------------------------------------------------------------*
* 4. Composite Providers (HCPR) + component list parsed from XML_UI
*----------------------------------------------------------------------*
  SELECT H~HCPRNM AS OBJNM,
         'HCPR' AS OBJTYP,
         H~OBJSTAT,
         H~INFOAREA,
         H~HANAMODELFL AS EXT_HANA,
         T~DESCRIPTION AS OBJDESC,
         H~XML_UI
    FROM RSOHCPR AS H
    LEFT OUTER JOIN RSOHCPRT AS T
      ON H~HCPRNM = T~HCPRNM AND T~COLNAME = '' AND T~LANGU = @IV_LANGU
    INTO TABLE @DATA(LT_HCPR)
    WHERE H~OBJVERS = 'A'
      AND ( @LV_TS_FROM = '' OR H~TIMESTMP >= @LV_TS_FROM )
      AND ( @LV_TS_TO   = '' OR H~TIMESTMP <= @LV_TS_TO   ).

  LOOP AT LT_HCPR INTO DATA(LS_HCPR).
    CLEAR LS_OBJ.
    LS_OBJ-OBJNM    = LS_HCPR-HCPRNM.
    LS_OBJ-OBJTYP   = 'HCPR'.
    LS_OBJ-OBJSTAT  = LS_HCPR-OBJSTAT.
    LS_OBJ-INFOAREA = LS_HCPR-INFOAREA.
    LS_OBJ-EXT_HANA = LS_HCPR-HANAMODELFL.
    LS_OBJ-OBJDESC  = LS_HCPR-DESCRIPTION.
    INSERT LS_OBJ INTO TABLE ET_OBJECTS.

    " ---- Get HCPR component list by parsing XML_UI ----
    CHECK LS_HCPR-XML_UI IS NOT INITIAL.

    CLEAR: LT_XML[], LT_RET[].
    CALL FUNCTION 'SMUM_XML_PARSE'
      EXPORTING  XML_INPUT = LS_HCPR-XML_UI
      TABLES     XML_TABLE = LT_XML  RETURN = LT_RET.

    IF SY-SUBRC <> 0. CONTINUE. ENDIF.

    DATA: LV_POS TYPE I.
    LOOP AT LT_XML INTO DATA(LS_HXML).
      CHECK LS_HXML-CNAME = 'entity'.
      CLEAR: LS_FIELD, LV_POS.
      LS_FIELD-PARENT_NM   = LS_HCPR-HCPRNM.
      LS_FIELD-PARENT_TYPE = 'HCPR'.
      LS_FIELD-FIELD_ROLE  = 'COMPONENT'.

      FIND FIRST OCCURRENCE OF '.calculationview' IN LS_HXML-CVALUE MATCH OFFSET LV_POS.
      IF SY-SUBRC = 0 AND LV_POS > 0.
        DATA(LV_PATH) = LS_HXML-CVALUE(LV_POS).
        SPLIT LV_PATH AT '/' INTO TABLE DATA(LT_SPLIT).
        DATA(LV_LINES) = LINES( LT_SPLIT ).
        IF LV_LINES > 0.
          READ TABLE LT_SPLIT INDEX LV_LINES INTO DATA(LV_VIEW_NM).
          LS_FIELD-COMP_OBJNM = LV_VIEW_NM.
          LS_FIELD-COMP_OBJTP = 'VIEW'.
        ENDIF.
      ELSE.
        FIND FIRST OCCURRENCE OF '.' IN LS_HXML-CVALUE MATCH OFFSET LV_POS.
        IF SY-SUBRC = 0 AND LV_POS > 0.
          LS_FIELD-COMP_OBJNM = LS_HXML-CVALUE(LV_POS).
          DATA(LV_TS) = LV_POS + 1.
          DATA(LV_LEN) = STRLEN( LS_HXML-CVALUE ) - LV_TS.
          IF LV_LEN > 0. LS_FIELD-COMP_OBJTP = LS_HXML-CVALUE+LV_TS(LV_LEN). ENDIF.
        ELSE.
          LS_FIELD-COMP_OBJNM = LS_HXML-CVALUE.
        ENDIF.
      ENDIF.

      CHECK LS_FIELD-COMP_OBJNM IS NOT INITIAL.
      APPEND LS_FIELD TO ET_OBJ_FIELDS.
    ENDLOOP.
  ENDLOOP.

*----------------------------------------------------------------------*
* 5. InfoSources  (7.x + 3.x Transfer Structures via RSKSNEW)
*----------------------------------------------------------------------*
  SELECT I~ISOURCE AS OBJNM, 'ISFS' AS OBJTYP, 'ACT' AS OBJSTAT,
         I~APPLNM AS INFOAREA, T~TXTLG AS OBJDESC
    FROM RSIS AS I
    LEFT OUTER JOIN RSIST AS T ON I~ISOURCE = T~ISOURCE AND I~OBJVERS = T~OBJVERS AND T~LANGU = @IV_LANGU
    APPENDING TABLE @DATA(LT_ISFS)
    WHERE I~OBJVERS = 'A' AND ( @LV_TS_FROM = '' OR I~TIMESTMP >= @LV_TS_FROM ).

  SELECT I~ISOURCE AS OBJNM, 'TRCS' AS OBJTYP, 'ACT' AS OBJSTAT,
         I~INFOAREA, T~TXTLG AS OBJDESC
    FROM RSKSNEW AS I
    LEFT OUTER JOIN RSKSNEWT AS T ON I~ISOURCE = T~ISOURCE AND I~OBJVERS = T~OBJVERS AND T~LANGU = @IV_LANGU
    APPENDING TABLE @LT_ISFS
    WHERE I~OBJVERS = 'A' AND ( @LV_TS_FROM = '' OR I~TIMESTMP >= @LV_TS_FROM ).

  LOOP AT LT_ISFS INTO DATA(LS_IS).
    CLEAR LS_OBJ.
    LS_OBJ-OBJNM   = LS_IS-OBJNM.
    LS_OBJ-OBJTYP  = LS_IS-OBJTYP.
    LS_OBJ-OBJSTAT = LS_IS-OBJSTAT.
    LS_OBJ-INFOAREA = LS_IS-INFOAREA.
    LS_OBJ-OBJDESC  = LS_IS-OBJDESC.
    INSERT LS_OBJ INTO TABLE ET_OBJECTS.
  ENDLOOP.

*----------------------------------------------------------------------*
* 6. DataSources — 7.x (RSDS) with ODP/HANA link decoded from XML
*                  3.x (RSOLTPSOURCE)
*----------------------------------------------------------------------*
  PERFORM LOAD_DATASOURCES
    USING    IV_LANGU LV_TS_FROM
    CHANGING ET_OBJECTS ET_MSG.

*----------------------------------------------------------------------*
* 7. Master Data / InfoObjects
*----------------------------------------------------------------------*
  SELECT DISTINCT M~CHABASNM AS OBJNM,
         'IOBJ' AS OBJTYP, 'ACT' AS OBJSTAT,
         M~INFOAREA,
         M~DATATP, M~INTLEN, M~OUTPUTLEN, M~CONVEXIT, M~FVALEX, M~LOWERCASE,
         T~TXTLG AS OBJDESC
    FROM RSDCHABAS AS M
    LEFT OUTER JOIN RSDIOBJT AS T ON M~CHABASNM = T~IOBJNM AND M~OBJVERS = T~OBJVERS AND T~LANGU = @IV_LANGU
    LEFT OUTER JOIN RSDIOBJ AS IO ON IO~IOBJNM = M~CHABASNM AND IO~OBJVERS = M~OBJVERS
    INTO TABLE @DATA(LT_MD)
    WHERE M~OBJVERS = 'A'
      AND IO~IOBJTP NOT IN ( 'DPA', 'KYF' )
      AND ( @LV_TS_FROM = '' OR M~TIMESTMP >= @LV_TS_FROM ).

  LOOP AT LT_MD INTO DATA(LS_MD).
    CLEAR LS_OBJ.
    MOVE-CORRESPONDING LS_MD TO LS_OBJ.
    LS_OBJ-OBJNM   = LS_MD-CHABASNM.
    LS_OBJ-OBJDESC = LS_MD-TXTLG.
    INSERT LS_OBJ INTO TABLE ET_OBJECTS.
  ENDLOOP.

*----------------------------------------------------------------------*
* 8. Aggregation Levels
*----------------------------------------------------------------------*
  SELECT A~AGGRLEVEL AS OBJNM, 'AGGL' AS OBJTYP,
         A~OBJSTAT, A~INFOAREA, T~TXTLG AS OBJDESC
    FROM RSPLS_ALVL AS A
    LEFT OUTER JOIN RSPLS_ALVLT AS T ON A~AGGRLEVEL = T~AGGRLEVEL AND A~OBJVERS = T~OBJVERS AND T~LANGU = @IV_LANGU
    INTO TABLE @DATA(LT_AGGL)
    WHERE A~OBJVERS = 'A'.
  LOOP AT LT_AGGL INTO DATA(LS_AG). MOVE-CORRESPONDING LS_AG TO LS_OBJ. INSERT LS_OBJ INTO TABLE ET_OBJECTS. ENDLOOP.

*----------------------------------------------------------------------*
* 9. Open ODS Views
*----------------------------------------------------------------------*
  SELECT DISTINCT O~FBPNAME AS OBJNM, 'OOVI' AS OBJTYP,
         O~OBJSTAT, O~INFOAREA, T~TXTLG AS OBJDESC
    FROM RSFBP AS O
    LEFT OUTER JOIN RSFBPT AS T ON O~FBPNAME = T~FBPNAME AND O~OBJVERS = T~OBJVERS AND T~LANGU = @IV_LANGU
    INTO TABLE @DATA(LT_OOVI)
    WHERE O~OBJVERS = 'A'.
  LOOP AT LT_OOVI INTO DATA(LS_OV). MOVE-CORRESPONDING LS_OV TO LS_OBJ. INSERT LS_OBJ INTO TABLE ET_OBJECTS. ENDLOOP.

*----------------------------------------------------------------------*
* 10. Open Hub Destinations
*----------------------------------------------------------------------*
  SELECT DISTINCT O~OHDEST AS OBJNM, 'DEST' AS OBJTYP,
         O~OBJSTAT, O~BWAPPL AS INFOAREA, T~TXTLG AS OBJDESC
    FROM RSBOHDEST AS O
    LEFT OUTER JOIN RSBOHDESTT AS T ON O~OHDEST = T~OHDEST AND O~OBJVERS = T~OBJVERS AND T~LANGU = @IV_LANGU
    INTO TABLE @DATA(LT_DEST)
    WHERE O~OBJVERS = 'A'.
  LOOP AT LT_DEST INTO DATA(LS_DT). MOVE-CORRESPONDING LS_DT TO LS_OBJ. INSERT LS_OBJ INTO TABLE ET_OBJECTS. ENDLOOP.

*----------------------------------------------------------------------*
* 11. BEx Queries
*----------------------------------------------------------------------*
  SELECT R~COMPID AS OBJNM, 'QRY ' AS OBJTYP,
         R~OBJSTAT, R~INFOCUBE, T~TXTLG AS OBJDESC
    FROM RSRREPDIR AS R
    LEFT OUTER JOIN RSZELTTXT AS T ON R~COMPUID = T~ELTUID AND T~OBJVERS = R~OBJVERS AND T~LANGU = @IV_LANGU
    INTO TABLE @DATA(LT_QRY)
    WHERE R~OBJVERS = 'A'.
  LOOP AT LT_QRY INTO DATA(LS_QR).
    CHECK LS_QR-COMPID(1) <> '!'.
    CLEAR LS_OBJ.
    LS_OBJ-OBJNM   = LS_QR-COMPID.
    LS_OBJ-OBJTYP  = 'QRY '.
    LS_OBJ-OBJSTAT = LS_QR-OBJSTAT.
    LS_OBJ-OBJDESC = LS_QR-TXTLG.
    INSERT LS_OBJ INTO TABLE ET_OBJECTS.
  ENDLOOP.

*----------------------------------------------------------------------*
* 12. Object history enrichment (created by/on, changed by/on)
*----------------------------------------------------------------------*
  PERFORM ENRICH_HISTORY CHANGING ET_OBJECTS.

*----------------------------------------------------------------------*
* Summary message
*----------------------------------------------------------------------*
  DESCRIBE TABLE ET_OBJECTS LINES LV_TOTAL.
  LS_MSG-MSGTYPE = 'S'.
  LS_MSG-MSGTEXT = |{ LV_TOTAL } BW objects returned|.
  APPEND LS_MSG TO ET_MSG.

ENDFUNCTION.

*&---------------------------------------------------------------------*
*& Helper: Load DataSources with decoded ODP XML
*&---------------------------------------------------------------------*
FORM LOAD_DATASOURCES
    USING    IV_LANGU    TYPE SYLANGU
             LV_TS_FROM  TYPE CHAR14
    CHANGING CT_OBJECTS  TYPE TT_OBJECT
             CT_MSG      TYPE TT_MSG.

  DATA: LS_OBJ         TYPE TY_OBJECT,
        LS_MSG         TYPE TY_MSG,
        LT_ACCESS_ATTR TYPE RSDS_T_ACCESSATTR,
        LS_ACCESS_ATTR TYPE RSDS_ACCESSATTR,
        LT_XML         TYPE TABLE OF SMUM_XMLTB,
        LT_RET         TYPE TABLE OF BAPIRET2.

  " 7.x DataSources
  SELECT D~DATASOURCE AS OBJNM, D~LOGSYS, 'RSDS' AS OBJTYP, 'ACT' AS OBJSTAT,
         D~APPLNM AS INFOAREA, T~TXTLG AS OBJDESC
    FROM RSDS AS D
    LEFT OUTER JOIN RSDST AS T ON D~DATASOURCE = T~DATASOURCE AND D~OBJVERS = T~OBJVERS
                               AND D~LOGSYS = T~LOGSYS AND T~LANGU = @IV_LANGU
    INTO TABLE @DATA(LT_RSDS)
    WHERE D~OBJVERS = 'A'
      AND ( @LV_TS_FROM = '' OR D~TIMESTMP >= @LV_TS_FROM ).

  LOOP AT LT_RSDS INTO DATA(LS_DS).
    CLEAR LS_OBJ.
    LS_OBJ-OBJNM      = LS_DS-OBJNM.
    LS_OBJ-OBJTYP     = 'RSDS'.
    LS_OBJ-OBJSTAT    = 'ACT'.
    LS_OBJ-INFOAREA   = LS_DS-INFOAREA.
    LS_OBJ-SOURCE_SYST = LS_DS-LOGSYS.
    LS_OBJ-OBJDESC    = LS_DS-OBJDESC.
    LS_OBJ-OBJ_VERS   = '7.x'.

    " Decode ODP / HANA view link from XML access attribute
    CLEAR: LT_ACCESS_ATTR[], LT_XML[], LT_RET[].
    CALL FUNCTION 'RSDS_DATASOURCE_SINGLE_GET'
      EXPORTING I_DATASOURCE = LS_DS-OBJNM  I_LOGSYS = LS_DS-LOGSYS
                I_OBJVERS = RS_C_OBJVERS-ACTIVE  I_OLD_DS = RS_C_TRUE  I_NEW_DS = RS_C_TRUE
      IMPORTING E_T_DSACCESSATTR = LT_ACCESS_ATTR
      EXCEPTIONS NOT_FOUND = 1 INTERNAL_ERROR = 2 OTHERS = 3.

    IF SY-SUBRC = 0 AND LT_ACCESS_ATTR[] IS NOT INITIAL.
      READ TABLE LT_ACCESS_ATTR INTO LS_ACCESS_ATTR INDEX 1.
      IF LS_ACCESS_ATTR-XML IS NOT INITIAL.
        CALL FUNCTION 'SMUM_XML_PARSE'
          EXPORTING XML_INPUT = LS_ACCESS_ATTR-XML
          TABLES    XML_TABLE = LT_XML  RETURN = LT_RET.
        IF SY-SUBRC = 0.
          SORT LT_XML BY CNAME.
          READ TABLE LT_XML INTO DATA(LS_X) WITH KEY CNAME = 'P_ODP' BINARY SEARCH.
          IF SY-SUBRC = 0 AND LS_X-CVALUE IS NOT INITIAL.
            FIND FIRST OCCURRENCE OF '$' IN LS_X-CVALUE RESULTS DATA(LV_FND).
            IF SY-SUBRC = 0.
              LS_OBJ-SOURCE_VIEW = LS_X-CVALUE(LV_FND-OFFSET).
            ELSE.
              LS_OBJ-SOURCE_VIEW = LS_X-CVALUE.
            ENDIF.
          ENDIF.
        ENDIF.
      ENDIF.
    ENDIF.

    INSERT LS_OBJ INTO TABLE CT_OBJECTS.
  ENDLOOP.

  " 3.x OLTPSources
  SELECT D~OLTPSOURCE AS OBJNM, D~LOGSYS, 'RSDS' AS OBJTYP, 'ACT' AS OBJSTAT,
         D~APPLNM AS INFOAREA, T~TXTSH AS OBJDESC
    FROM RSOLTPSOURCE AS D
    LEFT OUTER JOIN RSOLTPSOURCET AS T ON D~OLTPSOURCE = T~OLTPSOURCE AND D~LOGSYS = T~LOGSYS
                                       AND D~OBJVERS = T~OBJVERS AND T~LANGU = @IV_LANGU
    INTO TABLE @DATA(LT_OLTP)
    WHERE D~OBJVERS = 'A'
      AND ( @LV_TS_FROM = '' OR D~TIMESTMP >= @LV_TS_FROM ).

  LOOP AT LT_OLTP INTO DATA(LS_OT).
    CLEAR LS_OBJ.
    LS_OBJ-OBJNM       = LS_OT-OBJNM.
    LS_OBJ-OBJTYP      = 'RSDS'.
    LS_OBJ-OBJSTAT     = 'ACT'.
    LS_OBJ-INFOAREA    = LS_OT-INFOAREA.
    LS_OBJ-SOURCE_SYST = LS_OT-LOGSYS.
    LS_OBJ-OBJDESC     = LS_OT-OBJDESC.
    LS_OBJ-OBJ_VERS    = '3.x'.
    INSERT LS_OBJ INTO TABLE CT_OBJECTS.
  ENDLOOP.
ENDFORM.

*&---------------------------------------------------------------------*
*& Helper: Enrich objects with creation / change history
*&---------------------------------------------------------------------*
FORM ENRICH_HISTORY CHANGING CT_OBJECTS TYPE TT_OBJECT.

  DATA: LT_HIST TYPE TABLE OF RSOTLOGOHISTORY,
        LT_IDX  TYPE TABLE OF RSOTLOGOHISTORY.

  FIELD-SYMBOLS: <FS_OBJ> TYPE TY_OBJECT.

  DATA: LR_NM TYPE RANGE OF SOBJ_NAME,
        LS_NM LIKE LINE OF LR_NM.
  LS_NM-SIGN = 'I'. LS_NM-OPTION = 'EQ'.

  LOOP AT CT_OBJECTS ASSIGNING <FS_OBJ>.
    LS_NM-LOW = <FS_OBJ>-OBJNM.
    APPEND LS_NM TO LR_NM.
  ENDLOOP.
  DELETE ADJACENT DUPLICATES FROM LR_NM COMPARING LOW.

  CHECK LR_NM[] IS NOT INITIAL.

  SELECT OBJNAME, OBJVERSNO, VERSDATE, RESPUSER, TRKORR
    FROM RSOTLOGOHISTORY
    INTO TABLE @LT_HIST
    WHERE OBJNAME IN @LR_NM
    ORDER BY OBJNAME, OBJVERSNO.

  SELECT OBJNAME, MIN( OBJVERSNO ) AS FIRST_VER, MAX( OBJVERSNO ) AS LAST_VER
    FROM RSOTLOGOHISTORY
    INTO TABLE @LT_IDX
    WHERE OBJNAME IN @LR_NM
    GROUP BY OBJNAME.

  SORT: LT_HIST BY OBJNAME OBJVERSNO,
        LT_IDX  BY OBJNAME.

  LOOP AT CT_OBJECTS ASSIGNING <FS_OBJ>.
    READ TABLE LT_IDX INTO DATA(LS_IDX)
      WITH KEY OBJNAME = <FS_OBJ>-OBJNM BINARY SEARCH.
    IF SY-SUBRC <> 0. CONTINUE. ENDIF.

    READ TABLE LT_HIST INTO DATA(LS_H)
      WITH KEY OBJNAME = <FS_OBJ>-OBJNM OBJVERSNO = LS_IDX-FIRST_VER BINARY SEARCH.
    IF SY-SUBRC = 0.
      <FS_OBJ>-CREATEDON = LS_H-VERSDATE.
      <FS_OBJ>-CREATEDBY = LS_H-RESPUSER.
    ENDIF.

    READ TABLE LT_HIST INTO LS_H
      WITH KEY OBJNAME = <FS_OBJ>-OBJNM OBJVERSNO = LS_IDX-LAST_VER BINARY SEARCH.
    IF SY-SUBRC = 0.
      <FS_OBJ>-CH_ON    = LS_H-VERSDATE.
      <FS_OBJ>-CHANGEDBY = LS_H-RESPUSER.
      <FS_OBJ>-TRKORR   = LS_H-TRKORR.
    ENDIF.
  ENDLOOP.
ENDFORM.
