All files parse cleanly. Here's a summary of what was done:

bw_apis.py — complete rewrite replacing the old ZBC_CARTO_* stubs with proper wrappers for the actual ZBC_BW_CONNECTOR FMs:

ping() / is_available() → ZBC_BW_CONN_PING
get_objects() → ZBC_BW_CONN_GET_OBJECTS (returns list[ObjectRecord] + field dict list)
get_flows() → ZBC_BW_CONN_GET_FLOWS (returns list[FlowRecord])
get_mapping() → ZBC_BW_CONN_GET_MAPPING (returns 3 separate dict lists matching writer expectations)
get_load_stats() → ZBC_BW_CONN_GET_LOAD_STATS (normalises ABAP date/time/timestamp types via pyrfc)
main.py — two key additions:

Connector detection at startup — calls bw_apis.is_available() and routes to Z-FM path or RFC_READ_TABLE fallback accordingly
Output step — _write_output() opens a CartographyDB and calls write_all() to persist everything to the .duckdb file, with optional Parquet export if format: parquet in config
config/config.yaml — added db_path: ./output/cartography.duckdb under output.