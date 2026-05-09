*&=====================================================================*
*& Function Module : ZAOSAPCON_GET_MAPPING
*& Function Group  : ZAOSAPCON
*&
*& Purpose:
*&   Returns field-level mapping for both:
*&   - 7.x Transformations (ET_MAP_7X)  — the complex multi-JOIN HANA SQL
*&     from GET_MAPPING_TRANSFO, faithfully translated to Open SQL
*&   - 3.x Update Rules (ET_MAP_3X_TS + ET_MAP_3X_UP) — from GET_MAPPING_3X
*&
*&   These queries use JOINs, UNION, CASE WHEN and window functions that
*&   are IMPOSSIBLE to replicate with RFC_READ_TABLE from Python.
*&   This FM is the only way to get the full mapping in one RFC call.
*&
*& RFC-enabled: YES
*&=====================================================================*
FUNCTION ZAOSAPCON_GET_MAPPING.
*"----------------------------------------------------------------------
*"*"Local interface:
*"  EXPORTING
*"     VALUE(ET_MAP_7X)     TYPE  TT_MAP_7X
*"     VALUE(ET_MAP_3X_TS)  TYPE  TT_MAP_3X_TS
*"     VALUE(ET_MAP_3X_UP)  TYPE  TT_MAP_3X_UP
*"     VALUE(ET_MSG)        TYPE  TT_MSG
*"----------------------------------------------------------------------

  DATA: LS_MSG      TYPE TY_MSG,
        LV_ERR      TYPE REF TO CX_SY_NATIVE_SQL_ERROR,
        LV_ERR_TEXT TYPE STRING.

*======================================================================*
* Part 1 — 7.x Transformation field mapping
* Original: GET_MAPPING_TRANSFO (uses EXEC SQL with window function)
*
* The EXEC SQL uses ROW_NUMBER() OVER (PARTITION BY TRANID, RULEID)
* which is a HANA window function.  We keep EXEC SQL for full fidelity.
*======================================================================*

  TRY.
    EXEC SQL.
      SET CONNECTION DEFAULT
    ENDEXEC.
  CATCH CX_SY_NATIVE_SQL_ERROR INTO LV_ERR.
    LV_ERR_TEXT = LV_ERR->GET_TEXT( ).
    LS_MSG-MSGTYPE = 'E'. LS_MSG-MSGTEXT = |EXEC SQL connection failed: { LV_ERR_TEXT }|.
    APPEND LS_MSG TO ET_MSG. RETURN.
  ENDTRY.

  TRY.
    EXEC SQL PERFORMING _COLLECT_MAP_7X.
      SELECT TRANID,
             RULEID,
             ROW_NUMBER() OVER (PARTITION BY TRANID, RULEID ORDER BY TRANID, RULEID) AS LINENB,
             SOURCENAME,
             SOURCETYPE,
             TARGETTYPE,
             TARGETNAME,
             STARTROUTINE,
             COALESCE(TAD_START.OBJ_NAME, CODE_STARTROUTINE)  AS CODE_STARTROUTINE,
             ENDROUTINE,
             COALESCE(TAD_END.OBJ_NAME,   CODE_ENDROUTINE)    AS CODE_ENDROUTINE,
             EXPERT,
             COALESCE(TAD_EXP.OBJ_NAME,   CODE_EXPERT)        AS CODE_EXPERT,
             SEQNR,
             GROUPID,
             GROUPTYPE,
             RULETYPE,
             CASE WHEN AMDP <> '' THEN AMDP
                  WHEN COALESCE(TAD_START.OBJ_NAME, TAD_END.OBJ_NAME,
                                TAD_EXP.OBJ_NAME, TAD_FIELD.OBJ_NAME, '') <> '' THEN 'X'
                  ELSE '' END AS AMDP,
             ABAP,
             PARAMNM,
             FIELDNM,
             FIELDTYPE,
             READ_SOURCE,
             COALESCE(TAD_FIELD.OBJ_NAME, CODEID) AS CODEID
        INTO :WA_MAP_7X
        FROM (
          SELECT DISTINCT
                 TRAN.TRANID,        RULE.RULEID,
                 TRAN.SOURCENAME,    TRAN.SOURCETYPE,
                 TRAN.TARGETTYPE,    TRAN.TARGETNAME,
                 CASE WHEN TRAN.STARTROUTINE <> '' THEN 'X' ELSE '' END AS STARTROUTINE,
                 CASE WHEN TRAN.ENDROUTINE   <> '' THEN 'X' ELSE '' END AS ENDROUTINE,
                 CASE WHEN TRAN.EXPERT       <> '' THEN 'X' ELSE '' END AS EXPERT,
                 TRAN.STARTROUTINE AS CODE_STARTROUTINE,
                 TRAN.ENDROUTINE   AS CODE_ENDROUTINE,
                 TRAN.EXPERT       AS CODE_EXPERT,
                 RULE.SEQNR,        RULE.GROUPID,  RULE.GROUPTYPE,
                 RULE.RULETYPE,     RULE.AMDP,     RULE.ABAP,
                 FT.PARAMNM,        FT.FIELDNM,    FT.FIELDTYPE,
                 COALESCE(RADSO.ADSONM, RODSO.ODSOBJECT, '') AS READ_SOURCE,
                 COALESCE(PROUT.CODEID, '') AS CODEID
            FROM RSTRAN AS TRAN
            INNER JOIN RSTRANRULE    AS RULE  ON TRAN.TRANID = RULE.TRANID  AND TRAN.OBJVERS = RULE.OBJVERS
            INNER JOIN RSTRANFIELD   AS FT    ON RULE.TRANID = FT.TRANID    AND RULE.RULEID  = FT.RULEID    AND RULE.OBJVERS = FT.OBJVERS
            LEFT  JOIN RSTRANSTEPROUT AS PROUT ON RULE.TRANID = PROUT.TRANID AND TRAN.OBJVERS = PROUT.OBJVERS AND PROUT.RULEID = RULE.RULEID
            LEFT  JOIN RSTRANSTEPADSO AS RADSO ON RULE.TRANID = RADSO.TRANID AND RULE.OBJVERS = RADSO.OBJVERS AND RULE.RULEID  = RADSO.RULEID
            LEFT  JOIN RSTRANSTEPODSO AS RODSO ON RULE.TRANID = RODSO.TRANID AND RULE.OBJVERS = RODSO.OBJVERS AND RULE.RULEID  = RODSO.RULEID
           WHERE TRAN.OBJVERS = 'A'
             AND ( RULE.RULETYPE = 'DIRECT' AND FT.PARAMTYPE = 1
                OR RULE.RULETYPE IN ('START','END') AND FT.PARAMTYPE = 0 )

          UNION

          SELECT TRAN.TRANID,         RULE.RULEID,
                 TRAN.SOURCENAME,     TRAN.SOURCETYPE,
                 TRAN.TARGETTYPE,     TRAN.TARGETNAME,
                 CASE WHEN TRAN.STARTROUTINE <> '' THEN 'X' ELSE '' END,
                 CASE WHEN TRAN.ENDROUTINE   <> '' THEN 'X' ELSE '' END,
                 CASE WHEN TRAN.EXPERT       <> '' THEN 'X' ELSE '' END,
                 TRAN.STARTROUTINE, TRAN.ENDROUTINE, TRAN.EXPERT,
                 RULE.SEQNR, RULE.GROUPID, RULE.GROUPTYPE,
                 RULE.RULETYPE, RULE.AMDP, RULE.ABAP,
                 CASE WHEN RULE.RULETYPE = 'DIRECT' THEN FT.PARAMNM  ELSE FS.FIELDNM END,
                 CASE WHEN RULE.RULETYPE = 'DIRECT' THEN FT.FIELDNM  ELSE FT.FIELDNM END,
                 FT.FIELDTYPE,
                 COALESCE(RADSO.ADSONM, RODSO.ODSOBJECT, ''),
                 COALESCE(PROUT.CODEID, '')
            FROM RSTRAN AS TRAN
            INNER JOIN RSTRANRULE    AS RULE  ON TRAN.TRANID   = RULE.TRANID   AND TRAN.OBJVERS  = RULE.OBJVERS
            INNER JOIN RSTRANFIELD   AS FT    ON RULE.TRANID   = FT.TRANID     AND RULE.RULEID   = FT.RULEID    AND RULE.OBJVERS = FT.OBJVERS
            LEFT  JOIN RSTRANFIELD   AS FS    ON RULE.TRANID   = FS.TRANID     AND RULE.RULEID   = FS.RULEID    AND RULE.OBJVERS = FS.OBJVERS
            LEFT  JOIN RSTRANSTEPROUT AS PROUT ON RULE.TRANID  = PROUT.TRANID  AND TRAN.OBJVERS  = PROUT.OBJVERS AND PROUT.RULEID = RULE.RULEID
            LEFT  JOIN RSTRANSTEPADSO AS RADSO ON RULE.TRANID  = RADSO.TRANID  AND RULE.OBJVERS  = RADSO.OBJVERS AND RULE.RULEID  = RADSO.RULEID
            LEFT  JOIN RSTRANSTEPODSO AS RODSO ON RULE.TRANID  = RODSO.TRANID  AND RULE.OBJVERS  = RODSO.OBJVERS AND RULE.RULEID  = RODSO.RULEID
           WHERE TRAN.OBJVERS = 'A'
             AND FT.PARAMTYPE = 1 AND RULE.RULETYPE <> 'DIRECT'
             AND FS.PARAMTYPE = 0
        ) AS T
        LEFT JOIN TADIR AS TAD_START ON TAD_START.OBJ_NAME = CONCAT('/BIC/', T.CODE_STARTROUTINE) AND TAD_START.PGMID = 'R3TR' AND TAD_START.OBJECT = 'CLAS'
        LEFT JOIN TADIR AS TAD_END   ON TAD_END.OBJ_NAME   = CONCAT('/BIC/', T.CODE_ENDROUTINE)   AND TAD_END.PGMID   = 'R3TR' AND TAD_END.OBJECT   = 'CLAS'
        LEFT JOIN TADIR AS TAD_EXP   ON TAD_EXP.OBJ_NAME   = CONCAT('/BIC/', T.CODE_EXPERT)       AND TAD_EXP.PGMID   = 'R3TR' AND TAD_EXP.OBJECT   = 'CLAS'
        LEFT JOIN TADIR AS TAD_FIELD ON TAD_FIELD.OBJ_NAME  = CONCAT('/BIC/', T.CODEID)            AND TAD_FIELD.PGMID  = 'R3TR' AND TAD_FIELD.OBJECT  = 'CLAS'
       ORDER BY TRANID, RULEID
    ENDEXEC.
  CATCH CX_SY_NATIVE_SQL_ERROR INTO LV_ERR.
    LV_ERR_TEXT = LV_ERR->GET_TEXT( ).
    LS_MSG-MSGTYPE = 'W'. LS_MSG-MSGTEXT = |7x mapping SQL failed: { LV_ERR_TEXT }|.
    APPEND LS_MSG TO ET_MSG.
  ENDTRY.

*======================================================================*
* Part 2 — 3.x Transfer Structure mapping
*======================================================================*
  TRY.
    EXEC SQL PERFORMING _COLLECT_MAP_3X_TS.
      SELECT COALESCE(FM.LOGSYS, ISM.LOGSYS)         AS LOGSYS,
             COALESCE(FM.OLTPSOURCE, ISM.OLTPSOURCE) AS OLTPSOURCE,
             ISM.TRANSTRU, ISM.ISOURCE,
             COALESCE(FM.FIELDNM,   R.IOBJNM, '')    AS FIELDNM,
             COALESCE(FM.IOBJNM, COMF.IOBJNM, R.IOBJNM, '') AS IOBJNM,
             TS.ODSNAME, TS.STARTROUTINE, TS.GLBCODE,
             COALESCE(R.IOBJNM_TS,  '') AS IOBJNM_TS,
             COALESCE(R.FIXED_VALUE,'') AS FIXED_VALUE,
             COALESCE(R.CONVROUT_G, '') AS CONVROUT_G,
             COALESCE(R.CONVROUT_L, '') AS CONVROUT_L,
             COALESCE(R.FORMULA_ID, '') AS FORMULA_ID,
             COALESCE(R.CONVERSION, '') AS CONVERSION,
             ROW_NUMBER() OVER (
               PARTITION BY COALESCE(FM.LOGSYS,ISM.LOGSYS),
                            COALESCE(FM.OLTPSOURCE,ISM.OLTPSOURCE),
                            ISM.TRANSTRU, ISM.ISOURCE
               ORDER BY     COALESCE(FM.LOGSYS,ISM.LOGSYS),
                            COALESCE(FM.OLTPSOURCE,ISM.OLTPSOURCE),
                            ISM.TRANSTRU, ISM.ISOURCE
             ) AS LINEID
        INTO :WA_MAP_3X_TS
        FROM RSISOSMAP AS ISM
        LEFT JOIN RSTS         AS TS   ON ISM.TRANSTRU  = TS.TRANSTRU    AND ISM.OBJVERS = TS.OBJVERS
        LEFT JOIN RSISFIELD    AS COMF ON COMF.ISOURCE  = ISM.ISOURCE    AND COMF.OBJVERS = ISM.OBJVERS
        LEFT JOIN RSOSFIELDMAP AS FM   ON FM.OBJVERS    = ISM.OBJVERS    AND ISM.OLTPSOURCE = FM.OLTPSOURCE
                                      AND ISM.LOGSYS    = FM.LOGSYS      AND FM.IOBJNM = COMF.IOBJNM
        LEFT JOIN RSTSRULES    AS R    ON R.TRANSTRU    = TS.TRANSTRU    AND R.COMSTRU  = ISM.ISOURCE
                                      AND R.OBJVERS     = ISM.OBJVERS    AND R.IOBJNM = COALESCE(FM.IOBJNM, COMF.IOBJNM)
       WHERE ISM.OBJVERS = 'A'
         AND NOT TS.TRANSTRU IS NULL
         AND ( NOT FM.IOBJNM IS NULL OR NOT COMF.IOBJNM IS NULL OR NOT R.IOBJNM IS NULL )
    ENDEXEC.
  CATCH CX_SY_NATIVE_SQL_ERROR INTO LV_ERR.
    LV_ERR_TEXT = LV_ERR->GET_TEXT( ).
    LS_MSG-MSGTYPE = 'W'. LS_MSG-MSGTEXT = |3x TS mapping SQL failed: { LV_ERR_TEXT }|.
    APPEND LS_MSG TO ET_MSG.
  ENDTRY.

*======================================================================*
* Part 3 — 3.x Update Rule mapping (data fields + key fields)
*======================================================================*
  TRY.
    EXEC SQL PERFORMING _COLLECT_MAP_3X_UP.
      SELECT UPDID, INFOCUBE, INFOTYPE, ISOURCE, EXPERTMODE, STARTROUTINE,
             RULENO, UPDTYPE, CALCTPDAT, RULETYPE,
             ICIOBJNM, CSIOBJNM, ROUTINE, CMIOBJNM, FORMULA_ID, CODEID
        INTO :WA_MAP_3X_UP
        FROM (
          -- Data field mapping
          SELECT UPD.UPDID, UPD.INFOCUBE, 'DATA' AS INFOTYPE,
                 UPD.ISOURCE, UPD.EXPERTMODE, UPD.STARTROUTINE,
                 UPM.RULENO, UPM.UPDTYPE, UPM.CALCTPDAT,
                 CASE UPM.CALCTPDAT
                   WHEN 1 THEN 'DIRECT'
                   WHEN 2 THEN 'FORMULA'
                   WHEN 3 THEN CASE WHEN UPM.ROUTINE = '' OR UPM.ROUTINE = '0000' THEN 'NOT MAPPED' ELSE 'ROUTINE' END
                   WHEN 5 THEN 'READ_ATTR'
                   ELSE 'OTHER' END AS RULETYPE,
                 UPM.ICIOBJNM, UPM.CSIOBJNM, UPM.ROUTINE,
                 UPM.CMIOBJNM, UPM.FORMULA_ID, COALESCE(ROUT.CODEID,'') AS CODEID
            FROM RSUPDINFO AS UPD
            INNER JOIN RSUPDDAT   AS UPM  ON UPD.UPDID = UPM.UPDID AND UPD.OBJVERS = UPM.OBJVERS
            LEFT  JOIN RSUPDROUT  AS ROUT ON UPD.UPDID = ROUT.UPDID AND UPD.OBJVERS = ROUT.OBJVERS AND ROUT.ROUTINE = UPM.ROUTINE
           WHERE UPD.OBJVERS = 'A'

          UNION

          -- Key field mapping
          SELECT UPD.UPDID, UPD.INFOCUBE, 'KEY' AS INFOTYPE,
                 UPD.ISOURCE, UPD.EXPERTMODE, UPD.STARTROUTINE,
                 UPM.RULENO,
                 CASE WHEN UPM.CSIOBJNM = '' THEN 'NOP' ELSE 'MOV' END AS UPDTYPE,
                 '' AS CALCTPDAT,
                 CASE WHEN UPM.ROUTINE <> '0000'                                  THEN 'ROUTINE'
                      WHEN UPM.FORMULA_ID <> ''                                   THEN 'FORMULA'
                      WHEN UPM.CSIOBJNM  = '' AND UPM.CMIOBJNM = ''
                       AND UPM.FORMULA_ID = ''                                    THEN 'NOT MAPPED'
                      WHEN UPM.CSIOBJNM <> ''                                     THEN 'DIRECT'
                      WHEN UPM.CMIOBJNM <> ''                                     THEN 'READ_ATTR'
                      ELSE 'OTHER' END AS RULETYPE,
                 UPM.ICIOBJNM, UPM.CSIOBJNM, UPM.ROUTINE,
                 UPM.CMIOBJNM, UPM.FORMULA_ID, COALESCE(ROUT.CODEID,'') AS CODEID
            FROM RSUPDINFO AS UPD
            INNER JOIN RSUPDKEY  AS UPM  ON UPD.UPDID = UPM.UPDID AND UPD.OBJVERS = UPM.OBJVERS
            LEFT  JOIN RSUPDROUT AS ROUT ON UPD.UPDID = ROUT.UPDID AND UPD.OBJVERS = ROUT.OBJVERS AND ROUT.ROUTINE = UPM.ROUTINE
           WHERE UPD.OBJVERS = 'A'
             AND RULENO = '0001'
        )
    ENDEXEC.
  CATCH CX_SY_NATIVE_SQL_ERROR INTO LV_ERR.
    LV_ERR_TEXT = LV_ERR->GET_TEXT( ).
    LS_MSG-MSGTYPE = 'W'. LS_MSG-MSGTEXT = |3x UP mapping SQL failed: { LV_ERR_TEXT }|.
    APPEND LS_MSG TO ET_MSG.
  ENDTRY.

  LS_MSG-MSGTYPE = 'S'.
  LS_MSG-MSGTEXT = |Mapping: { lines( ET_MAP_7X ) } 7x rules | { lines( ET_MAP_3X_TS ) } 3x TS | { lines( ET_MAP_3X_UP ) } 3x UP|.
  APPEND LS_MSG TO ET_MSG.

ENDFUNCTION.

*----------------------------------------------------------------------*
* EXEC SQL row collectors
*----------------------------------------------------------------------*
FORM _COLLECT_MAP_7X.    APPEND WA_MAP_7X    TO ET_MAP_7X.    ENDFORM.
FORM _COLLECT_MAP_3X_TS. APPEND WA_MAP_3X_TS TO ET_MAP_3X_TS. ENDFORM.
FORM _COLLECT_MAP_3X_UP. APPEND WA_MAP_3X_UP TO ET_MAP_3X_UP. ENDFORM.
