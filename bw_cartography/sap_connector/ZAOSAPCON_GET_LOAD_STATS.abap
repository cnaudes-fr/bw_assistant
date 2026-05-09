*&=====================================================================*
*& Function Module : ZAOSAPCON_GET_LOAD_STATS
*& Function Group  : ZAOSAPCON
*&
*& Purpose:
*&   Returns the last load execution status for every active DTP flow.
*&   This replicates the INIT_LOAD_STAT_TABLES / GET_FLOW_LOADING_DETAILS
*&   logic from the original report.
*&
*&   The core DTP query uses:
*&   - MAX() GROUP BY (last process per DTA/source pair)
*&   - Multi-level JOINs (RSPMPROCESS → RSPMREQUEST → RSBKDTP → RSPMXREFPROCVIEW)
*&   - CASE WHEN status mapping
*&   These cannot be done with RFC_READ_TABLE.
*&
*& RFC-enabled: YES
*&=====================================================================*
FUNCTION ZAOSAPCON_GET_LOAD_STATS.
*"----------------------------------------------------------------------
*"*"Local interface:
*"  IMPORTING
*"     VALUE(IV_INCLUDE_3X) TYPE  FLAG DEFAULT 'X'
*"  EXPORTING
*"     VALUE(ET_LOAD_STATS) TYPE  TT_LOAD_STAT
*"     VALUE(ET_MSG)        TYPE  TT_MSG
*"----------------------------------------------------------------------

  DATA: LS_MSG      TYPE TY_MSG,
        LV_ERR      TYPE REF TO CX_SY_NATIVE_SQL_ERROR,
        LV_ERR_TEXT TYPE STRING.

*======================================================================*
* Part 1 — DTP-based load statistics (7.x / ADSO / CUBE targets)
*======================================================================*

  TRY.
    EXEC SQL.
      SET CONNECTION DEFAULT
    ENDEXEC.
  CATCH CX_SY_NATIVE_SQL_ERROR INTO LV_ERR.
    LV_ERR_TEXT = LV_ERR->GET_TEXT( ).
    LS_MSG-MSGTYPE = 'E'. LS_MSG-MSGTEXT = |EXEC SQL connection: { LV_ERR_TEXT }|.
    APPEND LS_MSG TO ET_MSG. RETURN.
  ENDTRY.

  TRY.
    EXEC SQL PERFORMING _COLLECT_LOAD_STAT.
      SELECT PROC.UNIQUE_TARGET_TLOGO    AS DTA_TYPE,
             PROC.UNIQUE_TARGET_DTA      AS DTA,
             DTP.SRC                     AS SRC,
             DTP.SRCTLOGO                AS SRCTP,
             DTP.UPDMODE,
             CASE PROC.PROCESS_STATUS
               WHEN 'R' THEN 'ERROR'
               WHEN 'G' THEN 'SUCCESS'
               WHEN 'W' THEN 'WAITING'
               WHEN 'Y' THEN 'RUNNING'
               ELSE PROC.PROCESS_STATUS
             END AS LOAD_STATUS,
             CASE ACT.PROCESS_STATUS
               WHEN 'R' THEN 'ERROR'
               WHEN 'G' THEN 'SUCCESS'
               WHEN 'W' THEN 'WAITING'
               WHEN 'Y' THEN 'RUNNING'
               ELSE ''
             END AS ACT_STATUS,
             COALESCE(REQ.RECORDS, 0)     AS RECORDS_LOADED,
             COALESCE(REQ_ACT.RECORDS, 0) AS RECORDS_ACTIVATED,
             PROC.PROCESS_TSN
        INTO :WA_LOAD_STAT
        FROM RSPMPROCESS AS PROC
        INNER JOIN (
          SELECT MAX(P2.PROCESS_TSN) AS LAST_TSN,
                 P2.UNIQUE_TARGET_DTA,
                 DTP2.SRCTLOGO, DTP2.SRC
            FROM RSPMPROCESS AS P2
            LEFT JOIN RSBKDTP AS DTP2 ON P2.PROCESS_ID = DTP2.DTP AND DTP2.OBJVERS = 'A'
           GROUP BY P2.UNIQUE_TARGET_DTA, DTP2.SRCTLOGO, DTP2.SRC
        ) AS FILTER ON FILTER.LAST_TSN = PROC.PROCESS_TSN
        LEFT JOIN RSPMREQUEST     AS REQ     ON PROC.PROCESS_TSN = REQ.REQUEST_TSN
        LEFT JOIN RSBKDTP         AS DTP     ON PROC.PROCESS_ID = DTP.DTP AND DTP.OBJVERS = 'A'
        LEFT JOIN RSPMXREFPROCVIEW AS ACT    ON ACT.SRC_REQUEST_TSN = PROC.PROCESS_TSN
                                            AND ACT.OPERATION_TYPE = 'C'
                                            AND ACT.PROCESS_TYPE   = 'ADSO_ACT'
        LEFT JOIN RSPMREQUEST     AS REQ_ACT ON REQ_ACT.REQUEST_TSN = ACT.TGT_REQUEST_TSN
                                            AND REQ_ACT.STORAGE     = 'AT'
       WHERE REQ.REQUEST_STATUS <> 'D'
         AND PROC.PROCESS_TYPE = 'DTP_LOAD'
       ORDER BY PROC.UNIQUE_TARGET_TLOGO,
                DTP.SRCTLOGO, DTP.SRC,
                PROC.PROCESS_TSN DESC,
                ACT.TGT_REQUEST_TSN DESC
    ENDEXEC.
  CATCH CX_SY_NATIVE_SQL_ERROR INTO LV_ERR.
    LV_ERR_TEXT = LV_ERR->GET_TEXT( ).
    LS_MSG-MSGTYPE = 'W'.
    LS_MSG-MSGTEXT = |DTP load stats SQL failed: { LV_ERR_TEXT }|.
    APPEND LS_MSG TO ET_MSG.
  ENDTRY.

  " Decode timestamps and source logsys from PROCESS_TSN / SRC field
  FIELD-SYMBOLS: <FS_STAT> TYPE TY_LOAD_STAT.
  LOOP AT ET_LOAD_STATS ASSIGNING <FS_STAT>.
    DATA: LV_TMSTP TYPE TIMESTAMP.
    IF <FS_STAT>-PROCESS_TSN IS NOT INITIAL AND STRLEN( <FS_STAT>-PROCESS_TSN ) >= 14.
      LV_TMSTP = <FS_STAT>-PROCESS_TSN(14).
      CONVERT TIME STAMP LV_TMSTP TIME ZONE SY-ZONLO
        INTO DATE <FS_STAT>-DATE_END TIME <FS_STAT>-TIME_END.
      <FS_STAT>-TIMESTAMP_END = LV_TMSTP.
    ENDIF.

    IF <FS_STAT>-SRCTP = 'RSDS' AND <FS_STAT>-SRC IS NOT INITIAL.
      <FS_STAT>-OLTPSOURCE = <FS_STAT>-SRC(30).
      CONDENSE <FS_STAT>-OLTPSOURCE NO-GAPS.
      <FS_STAT>-LOGSYS = <FS_STAT>-SRC+30(10).
      CONDENSE <FS_STAT>-LOGSYS NO-GAPS.
    ENDIF.
  ENDLOOP.

*======================================================================*
* Part 2 — 3.x / classic update-rule load statistics
*======================================================================*
  IF IV_INCLUDE_3X = ABAP_TRUE.

    SELECT LOG~STATUS AS LOAD_STATUS,
           LOG~DTA, LOG~DTA_TYPE,
           LOG~ISOURCE AS SRC, LOG~LOGSYS,
           LOG~OLTPSOURCE, LOG~UPDMODE,
           LOG~ANZ_RECS AS RECORDS_LOADED,
           LOG~INSERT_RECS AS RECORDS_ACTIVATED,
           LOG~DATUM_ANF AS DATE_START, LOG~ZEIT_ANF AS TIME_START,
           LOG~DATUM_VERB AS DATE_END,  LOG~ZEIT_VERB AS TIME_END,
           LOG~TIMESTAMP_ANF AS TIMESTAMP_START,
           LOG~TIMESTAMP_VERB AS TIMESTAMP_END
      FROM RSSTATMANPART AS LOG
      INTO TABLE @DATA(LT_3X)
      WHERE LOG~DTA IS NOT INITIAL.

    SORT LT_3X BY DTA LOGSYS ISOURCE OLTPSOURCE TIMESTAMP_VERB DESCENDING.
    DELETE ADJACENT DUPLICATES FROM LT_3X COMPARING DTA LOGSYS ISOURCE OLTPSOURCE.

    LOOP AT LT_3X INTO DATA(LS_3X).
      DATA: LS_STAT TYPE TY_LOAD_STAT.
      CLEAR LS_STAT.
      LS_STAT-DTA              = LS_3X-DTA.
      LS_STAT-DTA_TYPE         = LS_3X-DTA_TYPE.
      LS_STAT-SRC              = LS_3X-SRC.
      LS_STAT-LOGSYS           = LS_3X-LOGSYS.
      LS_STAT-OLTPSOURCE       = LS_3X-OLTPSOURCE.
      LS_STAT-UPDMODE          = LS_3X-UPDMODE.
      LS_STAT-RECORDS_LOADED   = LS_3X-RECORDS_LOADED.
      LS_STAT-RECORDS_ACTIVATED = LS_3X-RECORDS_ACTIVATED.
      LS_STAT-DATE_START       = LS_3X-DATE_START.
      LS_STAT-TIME_START       = LS_3X-TIME_START.
      LS_STAT-DATE_END         = LS_3X-DATE_END.
      LS_STAT-TIME_END         = LS_3X-TIME_END.
      LS_STAT-TIMESTAMP_START  = LS_3X-TIMESTAMP_START.
      LS_STAT-TIMESTAMP_END    = LS_3X-TIMESTAMP_END.

      LS_STAT-LOAD_STATUS = SWITCH #( LS_3X-LOAD_STATUS
        WHEN 'G' THEN 'SUCCESS'
        WHEN 'R' THEN 'ERROR'
        WHEN 'A' THEN 'RUNNING'
        WHEN 'W' THEN 'WAITING'
        ELSE LS_3X-LOAD_STATUS ).

      APPEND LS_STAT TO ET_LOAD_STATS.
    ENDLOOP.
  ENDIF.

  DELETE ADJACENT DUPLICATES FROM ET_LOAD_STATS COMPARING ALL FIELDS.

  LS_MSG-MSGTYPE = 'S'.
  LS_MSG-MSGTEXT = |{ lines( ET_LOAD_STATS ) } load stat records returned|.
  APPEND LS_MSG TO ET_MSG.

ENDFUNCTION.

FORM _COLLECT_LOAD_STAT.
  DATA: LV_TS TYPE TIMESTAMP.
  IF WA_LOAD_STAT-PROCESS_TSN IS NOT INITIAL AND STRLEN( WA_LOAD_STAT-PROCESS_TSN ) >= 14.
    LV_TS = WA_LOAD_STAT-PROCESS_TSN(14).
    CONVERT TIME STAMP LV_TS TIME ZONE SY-ZONLO
      INTO DATE WA_LOAD_STAT-DATE_END TIME WA_LOAD_STAT-TIME_END.
    WA_LOAD_STAT-TIMESTAMP_END = LV_TS.
  ENDIF.
  APPEND WA_LOAD_STAT TO ET_LOAD_STATS.
ENDFORM.
