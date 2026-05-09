"""
BW Agent — Claude-powered SAP BW metadata analyst.

The agent exposes a set of tools to Claude that cover:
  1. System connectivity (ping, status)
  2. BW object type discovery (list supported types)
  3. Metadata scanning by object type (CUBE, ADSO, TRAN, DTP, ...)
  4. Raw table queries (any SAP transparent table via RFC_READ_TABLE)
  5. Direct RFC function module calls
  6. OData / BTP REST queries
  7. Custom connector calls (ZBC_BW_CONN_* FMs from Cartography project)

Usage
-----
    python agent.py
    python agent.py --config path/to/config.yaml
    python agent.py --once "Scan all aDSOs starting with ZFCO"

The agent is interactive by default — it reads questions from stdin and
prints answers to stdout.  Use --once for a single non-interactive query.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

import yaml

# --- Anthropic SDK ---
try:
    import anthropic
    from anthropic import beta_tool
except ImportError:
    sys.exit(
        "anthropic SDK not installed. Run: pip install anthropic"
    )

# --- Local modules ---
sys.path.insert(0, str(Path(__file__).parent))
from sap_connector.connector import SAPConnector
from bw_tools.definitions import BW_OBJECT_TYPES, list_object_types_summary
from bw_tools.table_scanner import BWTableScanner
from bw_tools.custom_connector import BWCustomConnector

logger = logging.getLogger(__name__)


# ===========================================================================
# Config loader
# ===========================================================================

def load_config(config_path: str = "config/config.yaml") -> dict:
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path.resolve()}")
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def setup_logging(config: dict) -> None:
    log_cfg = config.get("logging", {})
    level = getattr(logging, log_cfg.get("level", "INFO").upper(), logging.INFO)
    log_file = log_cfg.get("file", "")

    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if log_file:
        Path(log_file).parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))

    logging.basicConfig(
        level=level,
        format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
        handlers=handlers,
        force=True,
    )


# ===========================================================================
# Tool result helpers
# ===========================================================================

def _json_result(data: Any, label: str = "") -> str:
    """Serialise data to a compact JSON string for Claude."""
    prefix = f"{label}: " if label else ""
    try:
        return prefix + json.dumps(data, ensure_ascii=False, default=str)
    except Exception as exc:
        return f"{prefix}[serialisation error: {exc}]"


def _truncate(rows: list[dict], max_rows: int, label: str) -> str:
    """Return a JSON string, warning if rows were truncated."""
    total = len(rows)
    truncated = rows[:max_rows]
    result = {"count": total, "rows": truncated}
    if total > max_rows:
        result["warning"] = f"Result truncated to {max_rows} of {total} rows."
    return _json_result(result, label)


# ===========================================================================
# BWAgent — wraps connector + scanners + Claude tools
# ===========================================================================

class BWAgent:
    """
    Stateful agent that holds the SAP connection and exposes tools to Claude.

    The tools are registered as methods decorated with @beta_tool.
    They must be bound before passing to the tool runner.
    """

    def __init__(self, config: dict):
        self._config = config
        agent_cfg = config.get("agent", {})
        self._lang = agent_cfg.get("language", "E")
        self._default_max_rows = agent_cfg.get("default_max_rows", 500)
        self._model = agent_cfg.get("model", "claude-opus-4-6")
        self._max_tokens = agent_cfg.get("max_tokens", 16000)

        # SAP connection
        self._connector = SAPConnector(config["sap"])
        self._scanner: BWTableScanner | None = None
        self._custom: BWCustomConnector | None = None
        self._connected = False

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def connect(self) -> None:
        self._connector.connect()
        self._scanner = BWTableScanner(self._connector, default_lang=self._lang)
        self._custom = BWCustomConnector(self._connector)
        self._connected = True
        logger.info("BWAgent connected. Status: %s", self._connector.status())

    def disconnect(self) -> None:
        self._connector.disconnect()
        self._connected = False

    def __enter__(self) -> "BWAgent":
        self.connect()
        return self

    def __exit__(self, *_) -> None:
        self.disconnect()

    # ==================================================================
    # Claude tools
    # Each function is decorated with @beta_tool so the SDK can
    # auto-generate the JSON schema and wire tool calls.
    # ==================================================================

    @beta_tool
    def ping_system(self) -> str:
        """
        Test connectivity to the SAP BW system.

        Returns the connection status for all enabled backends (RFC, OData, BTP)
        and whether the custom ZBC_BW_CONNECTOR function group is installed.
        """
        status = self._connector.status()
        pings: dict = {}
        try:
            pings = self._connector.ping()
        except Exception as exc:
            pings["error"] = str(exc)

        custom_available = False
        if self._custom:
            custom_available = self._custom.is_available()

        return _json_result({
            "connection_status": status,
            "ping_results": pings,
            "custom_connector_installed": custom_available,
        })

    @beta_tool
    def list_object_types(self) -> str:
        """
        List all BW object types the agent knows how to scan.

        Returns a catalogue of object type codes, their labels, the underlying
        SAP table, and a short description.
        """
        return _json_result(list_object_types_summary())

    @beta_tool
    def scan_bw_objects(
        self,
        object_type: str,
        name_filter: str = "",
        date_from: str = "",
        date_to: str = "",
        max_rows: int = 0,
        use_custom_connector: bool = True,
    ) -> str:
        """
        Scan BW metadata for a specific object type.

        Tries the ZBC_BW_CONNECTOR custom FMs first (if installed and enabled),
        then falls back to direct RFC_READ_TABLE queries.

        Parameters
        ----------
        object_type : str
            BW object type code, e.g. CUBE, ADSO, HCPR, TRAN, DTP, RSDS,
            ISFS, QRY, DEST, IOBJ, PRCH, AREA, SRCS, ODSO, OLTP, OOVI, AGGL, UPDR.
        name_filter : str
            Comma-separated name patterns. Supports * wildcard (e.g. "ZFCO*,ZFSD*").
            Leave empty to scan all objects of that type.
        date_from : str
            Only objects changed/created on or after this date (YYYY-MM-DD). Optional.
        date_to : str
            Only objects changed/created on or before this date (YYYY-MM-DD). Optional.
        max_rows : int
            Maximum number of rows to return. 0 = use agent default.
        use_custom_connector : bool
            If True (default), try ZBC_BW_CONN_GET_OBJECTS first for CUBE/ADSO/HCPR/ODSO types.
        """
        if not self._connected:
            return "Error: agent not connected to SAP."

        limit = max_rows or self._default_max_rows

        # For the types covered by the custom connector, try it first
        custom_types = {"CUBE", "ADSO", "HCPR", "ODSO"}
        if (
            use_custom_connector
            and object_type.upper() in custom_types
            and self._custom
            and self._custom.is_available()
        ):
            try:
                objects, _ = self._custom.get_objects(
                    lang=self._lang,
                    date_from=date_from,
                    date_to=date_to,
                )
                # Filter by object type and name pattern
                filtered = [
                    o for o in objects
                    if o.get("OBJTYP", "").upper() == object_type.upper()
                ]
                if name_filter:
                    import fnmatch
                    patterns = [p.strip() for p in name_filter.split(",")]
                    filtered = [
                        o for o in filtered
                        if any(fnmatch.fnmatch(o.get("OBJNM", ""), p) for p in patterns)
                    ]
                filtered = filtered[:limit]
                return _truncate(filtered, limit, f"ZBC_BW_CONN scan({object_type})")
            except Exception as exc:
                logger.warning(
                    "Custom connector scan failed, falling back to RFC_READ_TABLE: %s", exc
                )

        # Direct table scan via RFC_READ_TABLE
        try:
            rows = self._scanner.scan(  # type: ignore
                object_type,
                name_filter=name_filter,
                date_from=date_from,
                date_to=date_to,
                max_rows=limit,
            )
            return _truncate(rows, limit, f"scan({object_type})")
        except Exception as exc:
            logger.exception("scan_bw_objects failed")
            return f"Error scanning {object_type}: {exc}"

    @beta_tool
    def query_table(
        self,
        table_name: str,
        fields: str = "",
        where_clauses: str = "",
        max_rows: int = 200,
    ) -> str:
        """
        Execute a direct RFC_READ_TABLE query on any SAP transparent table.

        Use this for custom queries on tables not covered by scan_bw_objects,
        or to verify specific data directly.

        IMPORTANT: Do not include BLOB, RAWSTRING, or STRING type fields —
        RFC_READ_TABLE cannot handle them and will return an error.

        Parameters
        ----------
        table_name : str
            SAP table name, e.g. RSDCUBE, RSTRAN, RSRREPDIR.
        fields : str
            Comma-separated list of field names to retrieve.
            Leave empty to retrieve all safe fields.
        where_clauses : str
            Semicolon-separated WHERE conditions (each max 72 chars).
            Example: "OBJVERS EQ 'A';CUBETYPE EQ 'INFOCUBE'"
        max_rows : int
            Maximum rows to return.
        """
        if not self._connected:
            return "Error: agent not connected to SAP."

        parsed_fields = [f.strip() for f in fields.split(",") if f.strip()] if fields else None
        parsed_where = [w.strip() for w in where_clauses.split(";") if w.strip()] if where_clauses else None

        try:
            rows = self._scanner.query_table(  # type: ignore
                table_name,
                fields=parsed_fields,
                where_clauses=parsed_where,
                max_rows=max_rows,
            )
            return _truncate(rows, max_rows, f"query_table({table_name})")
        except Exception as exc:
            logger.exception("query_table failed")
            return f"Error querying {table_name}: {exc}"

    @beta_tool
    def call_rfc_function(
        self,
        function_module: str,
        parameters: str = "{}",
    ) -> str:
        """
        Call any RFC-enabled SAP function module directly.

        Use this for specific FM calls not covered by other tools, including
        standard SAP BW function modules like RSDS_DATASOURCE_SINGLE_GET,
        RSDRI_INFOPROV_READ, or custom FMs on the system.

        Parameters
        ----------
        function_module : str
            Fully qualified function module name (uppercase), e.g. RFC_PING,
            ZBC_BW_CONN_PING, RSDS_DATASOURCE_SINGLE_GET.
        parameters : str
            JSON string of import/table parameters to pass to the FM.
            Example: '{"IV_DATASOURCE": "0MATERIAL", "IV_LOGSYS": "SAPDEV"}'
        """
        if not self._connected:
            return "Error: agent not connected to SAP."
        if not self._connector.rfc:
            return "Error: RFC backend not available."

        try:
            params = json.loads(parameters) if parameters.strip() else {}
        except json.JSONDecodeError as e:
            return f"Error: invalid JSON in parameters — {e}"

        try:
            result = self._connector.call_rfc(function_module, **params)
            return _json_result(result, f"RFC({function_module})")
        except Exception as exc:
            logger.exception("call_rfc_function failed")
            return f"Error calling {function_module}: {exc}"

    @beta_tool
    def call_odata(
        self,
        service_key: str,
        entity_set: str,
        filter_expr: str = "",
        select_fields: str = "",
        top: int = 100,
    ) -> str:
        """
        Query an OData service (SAP Gateway or BTP).

        Uses the OData or BTP backend, whichever is enabled.

        Parameters
        ----------
        service_key : str
            Service key from config (e.g. "metadata", "infoproviders") OR
            a full relative service path like /sap/opu/odata/SAP/BW_CATALOG_SRV.
        entity_set : str
            OData entity set name, e.g. InfoProviders, Cubes, DataSources.
        filter_expr : str
            OData $filter expression, e.g. "TechnicalName eq 'ZFCO_C01'".
        select_fields : str
            Comma-separated OData $select fields.
        top : int
            Maximum number of entities to return ($top).
        """
        if not self._connected:
            return "Error: agent not connected to SAP."

        try:
            rows = self._connector.odata_query(
                service_key,
                entity_set,
                filter_expr=filter_expr,
                select_fields=select_fields,
                top=top,
            )
            return _truncate(rows, top, f"OData({service_key}/{entity_set})")
        except Exception as exc:
            logger.exception("call_odata failed")
            return f"Error calling OData {service_key}/{entity_set}: {exc}"

    @beta_tool
    def call_custom_connector(
        self,
        method: str,
        parameters: str = "{}",
    ) -> str:
        """
        Call the ZBC_BW_CONNECTOR custom ABAP function group.

        These FMs are part of the Cartography project and may be installed
        on the BW system. They return pre-joined, enriched metadata in a
        single RFC round-trip.

        Available methods
        -----------------
        ping         → ZBC_BW_CONN_PING (system info)
        get_objects  → ZBC_BW_CONN_GET_OBJECTS (full object inventory)
        get_flows    → ZBC_BW_CONN_GET_FLOWS (data flow graph)
        get_mapping  → ZBC_BW_CONN_GET_MAPPING (field-level mapping)
        get_load_stats → ZBC_BW_CONN_GET_LOAD_STATS (load history)

        Parameters
        ----------
        method : str
            One of: ping, get_objects, get_flows, get_mapping, get_load_stats.
        parameters : str
            JSON string with optional parameters.
            get_objects accepts: {"lang": "E", "date_from": "20240101", "date_to": ""}
            get_load_stats accepts: {"include_3x": true}
        """
        if not self._connected:
            return "Error: agent not connected to SAP."
        if not self._custom:
            return "Error: custom connector not initialised."
        if not self._custom.is_available():
            return (
                "ZBC_BW_CONNECTOR is not installed on this system. "
                "Use scan_bw_objects or call_rfc_function instead."
            )

        try:
            params = json.loads(parameters) if parameters.strip() else {}
        except json.JSONDecodeError as e:
            return f"Error: invalid JSON in parameters — {e}"

        method_lower = method.lower().strip()
        try:
            if method_lower == "ping":
                return _json_result(self._custom.ping(), "ZBC_BW_CONN_PING")

            elif method_lower == "get_objects":
                objects, fields = self._custom.get_objects(
                    lang=params.get("lang", self._lang),
                    date_from=params.get("date_from", ""),
                    date_to=params.get("date_to", ""),
                )
                return _json_result(
                    {"objects_count": len(objects), "objects": objects[:500],
                     "fields_count": len(fields)},
                    "ZBC_BW_CONN_GET_OBJECTS",
                )

            elif method_lower == "get_flows":
                flows = self._custom.get_flows()
                return _truncate(flows, 500, "ZBC_BW_CONN_GET_FLOWS")

            elif method_lower == "get_mapping":
                m7, m3t, m3u = self._custom.get_mapping()
                return _json_result(
                    {"mapping_7x_count": len(m7), "mapping_3x_ts_count": len(m3t),
                     "mapping_3x_up_count": len(m3u),
                     "mapping_7x": m7[:200]},
                    "ZBC_BW_CONN_GET_MAPPING",
                )

            elif method_lower == "get_load_stats":
                stats = self._custom.get_load_stats(
                    include_3x=params.get("include_3x", True)
                )
                return _truncate(stats, 500, "ZBC_BW_CONN_GET_LOAD_STATS")

            else:
                return (
                    f"Unknown method '{method}'. "
                    "Valid: ping, get_objects, get_flows, get_mapping, get_load_stats."
                )
        except Exception as exc:
            logger.exception("call_custom_connector failed")
            return f"Error in call_custom_connector({method}): {exc}"

    # ------------------------------------------------------------------
    # Tool list (for the tool runner)
    # ------------------------------------------------------------------

    def get_tools(self) -> list:
        return [
            self.ping_system,
            self.list_object_types,
            self.scan_bw_objects,
            self.query_table,
            self.call_rfc_function,
            self.call_odata,
            self.call_custom_connector,
        ]

    # ==================================================================
    # Run the agent
    # ==================================================================

    def _build_system_prompt(self) -> str:
        status = self._connector.status()
        custom = self._custom.is_available() if self._custom else False

        available_backends = []
        if status.get("rfc_connected"):
            available_backends.append("RFC (pyrfc)")
        if status.get("odata_connected"):
            available_backends.append("OData/HTTP")
        if status.get("btp_connected"):
            available_backends.append("SAP BTP OAuth2")

        return f"""You are a specialist SAP BW metadata analyst.
You have direct access to the BW system and can query its metadata to help the user understand the system landscape.

## Connected backends
{", ".join(available_backends) if available_backends else "None — check connection config"}

## Custom connector (ZBC_BW_CONN_*) installed: {custom}
{"Use call_custom_connector for richer pre-joined data when possible." if custom else "The Cartography custom FMs are not installed. Use scan_bw_objects and query_table directly."}

## Your capabilities
- ping_system            : test connectivity
- list_object_types      : see all BW object types you can scan
- scan_bw_objects        : scan metadata by object type (CUBE, ADSO, TRAN, DTP, ...)
- query_table            : raw RFC_READ_TABLE on any SAP table
- call_rfc_function      : call any RFC-enabled function module
- call_odata             : query OData/BTP services
- call_custom_connector  : call ZBC_BW_CONN_* (if installed)

## Behaviour rules
1. Always start with ping_system when the user says "connect" or if you haven't pinged yet.
2. Use list_object_types to discover available object types if the user asks about object types.
3. Prefer scan_bw_objects over query_table for standard BW objects — it handles BLOB exclusion and merges descriptions automatically.
4. When the user asks about a specific object (e.g. "tell me about InfoCube ZFCO_C01"), scan for it with a name filter.
5. Keep responses concise. Present counts and summaries first, then details on request.
6. When scan results are truncated, mention it and offer to filter or paginate.
7. Never invent data — only report what the tools return.
"""

    def chat(self, user_message: str, history: list[dict] | None = None) -> str:
        """
        Send a message to the agent and return its response.

        Parameters
        ----------
        user_message : str
            The user's question or instruction.
        history : list[dict] | None
            Prior conversation messages (Anthropic MessageParam format).
        """
        client = anthropic.Anthropic()
        messages = list(history or [])
        messages.append({"role": "user", "content": user_message})

        runner = client.beta.messages.tool_runner(
            model=self._model,
            max_tokens=self._max_tokens,
            system=self._build_system_prompt(),
            tools=self.get_tools(),
            messages=messages,
            thinking={"type": "adaptive"},
        )

        final_message = None
        for message in runner:
            final_message = message

        if final_message is None:
            return "(no response)"

        # Extract text blocks
        parts = [
            block.text
            for block in final_message.content
            if block.type == "text"
        ]
        return "\n".join(parts).strip()


# ===========================================================================
# Interactive loop
# ===========================================================================

def run_interactive(agent: BWAgent) -> None:
    print("\n╔══════════════════════════════════════╗")
    print("║      BW Agent — SAP BW Analyst       ║")
    print("║   Type 'exit' or Ctrl+C to quit       ║")
    print("╚══════════════════════════════════════╝\n")
    print("Tip: start with 'ping' to test the connection.\n")

    history: list[dict] = []

    while True:
        try:
            user_input = input("You › ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye.")
            break

        if not user_input:
            continue
        if user_input.lower() in ("exit", "quit", "q"):
            print("Goodbye.")
            break

        try:
            response = agent.chat(user_input, history=history)
        except Exception as exc:
            logger.exception("Agent error")
            print(f"[Error] {exc}\n")
            continue

        print(f"\nAgent › {response}\n")

        # Maintain conversation history
        history.append({"role": "user", "content": user_input})
        history.append({"role": "assistant", "content": response})


# ===========================================================================
# Entry point
# ===========================================================================

def main() -> None:
    parser = argparse.ArgumentParser(
        description="BW Agent — Claude-powered SAP BW metadata analyst"
    )
    parser.add_argument(
        "--config",
        default="config/config.yaml",
        help="Path to config.yaml (default: config/config.yaml)",
    )
    parser.add_argument(
        "--once",
        metavar="QUESTION",
        default=None,
        help="Run a single query and exit (non-interactive mode)",
    )
    args = parser.parse_args()

    # Resolve config path relative to this script's directory
    script_dir = Path(__file__).parent
    config_path = Path(args.config)
    if not config_path.is_absolute():
        config_path = script_dir / config_path

    config = load_config(str(config_path))
    setup_logging(config)

    # Check Anthropic API key
    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit(
            "Error: ANTHROPIC_API_KEY environment variable not set.\n"
            "Export it before running: export ANTHROPIC_API_KEY='sk-ant-...'"
        )

    with BWAgent(config) as agent:
        if args.once:
            response = agent.chat(args.once)
            print(response)
        else:
            run_interactive(agent)


if __name__ == "__main__":
    main()
