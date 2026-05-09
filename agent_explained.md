# BW Agent — Code Walkthrough

This document is a fully annotated, human-readable version of `agent.py`.
It explains every section, the design choices, and how to extend the agent.

---

## Table of contents

1. [Overview](#1-overview)
2. [Imports and dependencies](#2-imports-and-dependencies)
3. [Config loader](#3-config-loader)
4. [Tool result helpers](#4-tool-result-helpers)
5. [BWAgent class](#5-bwagent-class)
   - 5.1 [Constructor](#51-constructor)
   - 5.2 [Lifecycle (connect / disconnect)](#52-lifecycle-connect--disconnect)
   - 5.3 [Tool: ping_system](#53-tool-ping_system)
   - 5.4 [Tool: list_object_types](#54-tool-list_object_types)
   - 5.5 [Tool: scan_bw_objects](#55-tool-scan_bw_objects)
   - 5.6 [Tool: query_table](#56-tool-query_table)
   - 5.7 [Tool: call_rfc_function](#57-tool-call_rfc_function)
   - 5.8 [Tool: call_odata](#58-tool-call_odata)
   - 5.9 [Tool: call_custom_connector](#59-tool-call_custom_connector)
   - 5.10 [System prompt](#510-system-prompt)
   - 5.11 [chat() — the core loop](#511-chat----the-core-loop)
6. [Interactive REPL](#6-interactive-repl)
7. [Entry point (main)](#7-entry-point-main)
8. [Full source](#8-full-source)

---

## 1. Overview

The BW Agent is a **conversational AI** backed by Claude (`claude-opus-4-6`) that can query a SAP BW system.
The user types questions in plain English; Claude decides which tool(s) to call; the results are returned from SAP and fed back to Claude, which formulates a human-readable answer.

```
User question
     │
     ▼
Claude (claude-opus-4-6)  ◄──────────────────────┐
     │ decides which tool to call                 │
     ▼                                            │
Tool function (Python)                            │
     │ calls SAP via RFC / OData / BTP            │
     ▼                                            │
SAP BW system ──── returns data ─────────────────►┘
     │
     ▼
Claude formulates final answer
     │
     ▼
User sees response
```

**Three SAP backends** are supported, in priority order:

| Priority | Backend | When used |
|---|---|---|
| 1 | Custom ABAP connector (`ZBC_BW_CONN_*`) | When installed — richer pre-joined data |
| 2 | RFC / pyrfc (`RFC_READ_TABLE`, any FM) | Direct table reads |
| 3 | OData / BTP (REST) | When RFC is not available |

---

## 2. Imports and dependencies

```python
import anthropic
from anthropic import beta_tool
```

- `anthropic` — the official Anthropic Python SDK.
- `beta_tool` — a decorator that turns a regular Python method into a Claude tool.
  It auto-generates the JSON schema from the method's type hints and docstring.

```python
from sap_connector.connector import SAPConnector
from bw_tools.definitions import BW_OBJECT_TYPES, list_object_types_summary
from bw_tools.table_scanner import BWTableScanner
from bw_tools.custom_connector import BWCustomConnector
```

Local modules (all in this project):

| Module | Purpose |
|---|---|
| `SAPConnector` | Facade — selects RFC / OData / BTP per operation |
| `BW_OBJECT_TYPES` | Catalogue of 17 BW object types with table names and safe fields |
| `BWTableScanner` | Scan any BW object type via `RFC_READ_TABLE` |
| `BWCustomConnector` | Wrap the `ZBC_BW_CONN_*` custom ABAP FMs |

---

## 3. Config loader

```python
def load_config(config_path: str = "config/config.yaml") -> dict:
    path = Path(config_path)
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)
```

Reads `config/config.yaml` and returns it as a Python dict.
The path is resolved relative to the script's location so it works regardless of the working directory.

```python
def setup_logging(config: dict) -> None:
    ...
    logging.basicConfig(level=level, format="...", handlers=handlers)
```

Configures Python's standard `logging` module. By default logs go to stderr; if `logging.file` is set in the config, a second handler writes to that file.

---

## 4. Tool result helpers

```python
def _json_result(data: Any, label: str = "") -> str:
    return prefix + json.dumps(data, ensure_ascii=False, default=str)
```

Claude's tools must return strings. `_json_result` serialises any Python object to a JSON string.
`default=str` handles SAP-specific types (Decimal, date, time) that are not JSON-serialisable by default.

```python
def _truncate(rows: list[dict], max_rows: int, label: str) -> str:
    result = {"count": total, "rows": truncated}
    if total > max_rows:
        result["warning"] = f"Result truncated to {max_rows} of {total} rows."
    return _json_result(result, label)
```

Wraps a list of rows in a JSON envelope that includes:
- `count` — total rows before truncation (Claude can report this to the user)
- `rows` — the actual data
- `warning` — present when data was cut off, so Claude can mention it

---

## 5. BWAgent class

### 5.1 Constructor

```python
class BWAgent:
    def __init__(self, config: dict):
        self._config = config
        agent_cfg = config.get("agent", {})
        self._lang = agent_cfg.get("language", "E")
        self._default_max_rows = agent_cfg.get("default_max_rows", 500)
        self._model = agent_cfg.get("model", "claude-opus-4-6")
        self._max_tokens = agent_cfg.get("max_tokens", 16000)

        self._connector = SAPConnector(config["sap"])
        self._scanner: BWTableScanner | None = None
        self._custom: BWCustomConnector | None = None
        self._connected = False
```

Key attributes:

| Attribute | Type | Purpose |
|---|---|---|
| `_connector` | `SAPConnector` | SAP backend facade (RFC + OData + BTP) |
| `_scanner` | `BWTableScanner` | RFC-based BW metadata scanner |
| `_custom` | `BWCustomConnector` | ZBC_BW_CONN_* wrapper |
| `_lang` | str | Language for text descriptions (default `"E"` for English) |
| `_model` | str | Claude model ID |
| `_default_max_rows` | int | Row limit applied when the caller passes `max_rows=0` |

`_scanner` and `_custom` are `None` until `connect()` is called — they need an active SAP connection.

---

### 5.2 Lifecycle (connect / disconnect)

```python
def connect(self) -> None:
    self._connector.connect()
    self._scanner = BWTableScanner(self._connector, default_lang=self._lang)
    self._custom  = BWCustomConnector(self._connector)
    self._connected = True

def disconnect(self) -> None:
    self._connector.disconnect()
    self._connected = False

def __enter__(self) -> "BWAgent":
    self.connect()
    return self

def __exit__(self, *_) -> None:
    self.disconnect()
```

Implements the **context manager** protocol so the agent can be used with `with`:

```python
with BWAgent(config) as agent:
    response = agent.chat("List all ADSOs")
```

This guarantees the SAP connection is always closed, even if an exception is raised.

---

### 5.3 Tool: ping_system

```python
@beta_tool
def ping_system(self) -> str:
    """
    Test connectivity to the SAP BW system.
    Returns the connection status for all enabled backends (RFC, OData, BTP)
    and whether the custom ZBC_BW_CONNECTOR function group is installed.
    """
```

**Purpose:** Health check. Called at startup and whenever the user asks "is the system connected?".

**What it does:**
1. Calls `_connector.status()` — returns a dict with `rfc_connected`, `odata_connected`, `btp_connected`
2. Calls `_connector.ping()` — sends a test call to each enabled backend
3. Checks if the custom connector is available (`ZBC_BW_CONN_PING`)

**Example output Claude receives:**
```json
{
  "connection_status": {"rfc_connected": true, "odata_connected": false, "btp_connected": false},
  "ping_results": {"rfc": "OK"},
  "custom_connector_installed": true
}
```

---

### 5.4 Tool: list_object_types

```python
@beta_tool
def list_object_types(self) -> str:
    """
    List all BW object types the agent knows how to scan.
    Returns a catalogue of object type codes, their labels, the underlying
    SAP table, and a short description.
    """
    return _json_result(list_object_types_summary())
```

**Purpose:** Discovery. Lets Claude (and the user) see all 17 supported object types without having to know them in advance.

**Returns:** A list of `{code, label, main_table, description}` dicts, one per type.

**Supported types quick reference:**

| Code | Label | SAP Table |
|---|---|---|
| CUBE | InfoCube / MultiProvider | RSDCUBE |
| ADSO | Advanced DSO (aDSO) | RSOADSO |
| HCPR | CompositeProvider | RSOHCPR |
| ODSO | Classic DSO | RSDODSO |
| TRAN | Transformation | RSTRAN |
| DTP | Data Transfer Process | RSBKDTP |
| RSDS | DataSource (7.x) | RSDS |
| OLTP | DataSource (3.x) | RSOLTPSOURCE |
| ISFS | InfoSource | RSIS |
| QRY | BEx Query | RSRREPDIR |
| IOBJ | InfoObject | RSDCHABAS |
| PRCH | Process Chain | RSPCCHAIN |
| DEST | Open Hub Destination | RSBOHDEST |
| OOVI | Open ODS View | RSFBP |
| SPO  | Semantically Partitioned Object (BW 7.x) | RSSPART |
| AGGL | Aggregation Level | RSPLS_ALVL |
| AREA | InfoArea | RSDAREA |
| SRCS | Source System | RSBASIDOC |

---

### 5.5 Tool: scan_bw_objects

```python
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
```

**Purpose:** The main metadata query tool. Used for the majority of BW inventory questions.

**Parameters:**

| Parameter | Type | Example | Notes |
|---|---|---|---|
| `object_type` | str | `"ADSO"` | Any code from `list_object_types` |
| `name_filter` | str | `"ZFCO*,ZFSD*"` | Comma-separated, supports `*` wildcard |
| `date_from` | str | `"2024-01-01"` | ISO format, optional |
| `date_to` | str | `"2024-12-31"` | ISO format, optional |
| `max_rows` | int | `100` | `0` = use agent default |
| `use_custom_connector` | bool | `true` | Try ZBC FMs first for CUBE/ADSO/HCPR/ODSO |

**Decision logic:**

```
object_type in {CUBE, ADSO, HCPR, ODSO}
AND use_custom_connector = True
AND ZBC_BW_CONN_* is installed?
    YES → call ZBC_BW_CONN_GET_OBJECTS, filter in Python
    NO  → call BWTableScanner.scan() via RFC_READ_TABLE
```

The custom connector path returns richer pre-joined data (descriptions included) but covers only the four main InfoProvider types. For everything else (TRAN, DTP, QRY, etc.) `BWTableScanner` is used directly.

**Name filter conversion:**  
`"ZFCO*,ZFSD*"` → `WHERE OBJNM LIKE 'ZFCO%' OR OBJNM LIKE 'ZFSD%'`

---

### 5.6 Tool: query_table

```python
@beta_tool
def query_table(
    self,
    table_name: str,
    fields: str = "",
    where_clauses: str = "",
    max_rows: int = 200,
) -> str:
```

**Purpose:** Escape hatch for tables not covered by `scan_bw_objects`. Also useful for cross-checks.

**Parameters:**

| Parameter | Type | Example | Notes |
|---|---|---|---|
| `table_name` | str | `"RSDCUBE"` | SAP transparent table name |
| `fields` | str | `"INFOCUBE,CUBETYPE"` | Comma-separated; empty = all safe fields |
| `where_clauses` | str | `"OBJVERS EQ 'A';CUBETYPE EQ 'INFOCUBE'"` | Semicolon-separated; each clause ≤ 72 chars |
| `max_rows` | int | `200` | Hard limit |

> ⚠️ **Important:** Do not include BLOB, RAWSTRING, or STRING columns.
> `RFC_READ_TABLE` cannot transport them and will return an ABAP runtime error.
> `scan_bw_objects` handles this automatically via the `safe_fields` lists in `definitions.py`.

---

### 5.7 Tool: call_rfc_function

```python
@beta_tool
def call_rfc_function(
    self,
    function_module: str,
    parameters: str = "{}",
) -> str:
```

**Purpose:** Call any RFC-enabled function module by name. Covers standard SAP FMs not otherwise surfaced.

**Parameters:**

| Parameter | Type | Example |
|---|---|---|
| `function_module` | str | `"RSDS_DATASOURCE_SINGLE_GET"` |
| `parameters` | str | `'{"IV_DATASOURCE": "0MATERIAL", "IV_LOGSYS": "SAPDEV"}'` |

Parameters are a **JSON string** (not a dict) because Claude tool parameters must be primitive types.
The agent parses the JSON before passing it to the RFC call.

**Example calls Claude might make:**
```json
{ "function_module": "RFC_PING" }
{ "function_module": "RSDS_DATASOURCE_SINGLE_GET",
  "parameters": "{\"IV_DATASOURCE\": \"2LIS_11_VAHDR\", \"IV_LOGSYS\": \"SAPDEV\"}" }
```

---

### 5.8 Tool: call_odata

```python
@beta_tool
def call_odata(
    self,
    service_key: str,
    entity_set: str,
    filter_expr: str = "",
    select_fields: str = "",
    top: int = 100,
) -> str:
```

**Purpose:** Query SAP OData services (SAP Gateway) or BTP REST APIs.

**Parameters:**

| Parameter | Type | Example | Notes |
|---|---|---|---|
| `service_key` | str | `"metadata"` | Key from config or full path |
| `entity_set` | str | `"InfoProviders"` | OData EntitySet name |
| `filter_expr` | str | `"TechnicalName eq 'ZFCO_C01'"` | OData `$filter` |
| `select_fields` | str | `"TechnicalName,Description"` | OData `$select` |
| `top` | int | `50` | OData `$top` |

This tool is the primary entry point when the SAP system is accessible via REST (no RFC SDK installed) or when the user wants to query a specific OData service.

---

### Note on Open ODS Views and HANA Calculation Views

**Open ODS Views (`OOVI`)** are already supported via `RSFBP`. An Open ODS View is a virtual provider that can point to a HANA calculation view, a database table, a CDS view, or an external HANA view — the `RSFBPSOURCE` / `RSFBPSEMANTICS` extra tables record that mapping. Use `scan_bw_objects(object_type="OOVI")` and then `query_table("RSFBPSEMANTICS", ...)` to see which HANA objects each view references.

**Native HANA Calculation Views** (the `_SYS_BIC` schema objects) **cannot** be read via `RFC_READ_TABLE` because they live in the HANA catalog, not in ABAP transparent tables. The original Cartography ABAP program used an `EXEC SQL` statement against `"_SYS_REPO"."ACTIVE_OBJECT"` to list them:

```sql
SELECT PACKAGE_ID, OBJECT_NAME, OBJECT_SUFFIX, ACTIVATED_AT, ACTIVATED_BY
FROM "_SYS_REPO"."ACTIVE_OBJECT"
WHERE OBJECT_SUFFIX = 'calculationview' OR OBJECT_SUFFIX = 'analyticview'
```

To scan native HANA views from Python you need either:
1. A direct HANA DB connection (`hdbcli` / `sqlalchemy-hana`) — query `_SYS_REPO.ACTIVE_OBJECT` or `_SYS_BIC` catalog tables directly.
2. The `call_rfc_function` tool with a custom ABAP wrapper FM that executes the native SQL and returns the result as an RFC table parameter.

---

### 5.9 Tool: call_custom_connector

```python
@beta_tool
def call_custom_connector(
    self,
    method: str,
    parameters: str = "{}",
) -> str:
```

**Purpose:** Direct access to the `ZBC_BW_CONN_*` custom ABAP function group from the Cartography project.

**Available methods:**

| Method | ABAP FM | Returns |
|---|---|---|
| `ping` | `ZBC_BW_CONN_PING` | System info (release, client, etc.) |
| `get_objects` | `ZBC_BW_CONN_GET_OBJECTS` | Full object inventory + field structure |
| `get_flows` | `ZBC_BW_CONN_GET_FLOWS` | Complete data flow graph (all edges) |
| `get_mapping` | `ZBC_BW_CONN_GET_MAPPING` | Field-level transformation mappings |
| `get_load_stats` | `ZBC_BW_CONN_GET_LOAD_STATS` | Recent DTP/IP load history |

**Optional parameters by method:**

```json
// get_objects
{"lang": "E", "date_from": "20240101", "date_to": "20241231"}

// get_load_stats
{"include_3x": true}
```

If the FMs are not installed, the tool returns a clear message and suggests alternatives.

---

### 5.10 System prompt

```python
def _build_system_prompt(self) -> str:
```

The system prompt is **generated dynamically** at runtime so it reflects the actual connection state:

- Which backends are connected
- Whether the custom connector is installed
- The list of available tools with one-line descriptions
- Behaviour rules that guide Claude's decision-making

**Why dynamic?** If the agent is started with only OData enabled (no RFC), Claude should know this and not attempt to call `call_rfc_function`. Building the prompt at chat time rather than at class definition time ensures Claude always has accurate context.

**Behaviour rules embedded in the prompt:**
1. Always ping at the start of a session
2. Use `list_object_types` when the user asks what types exist
3. Prefer `scan_bw_objects` over `query_table` for standard objects
4. Apply name filters when the user mentions a specific object
5. Report counts and summaries first, details on request
6. Mention truncation when it occurs
7. Never invent data

---

### 5.11 chat() — the core loop

```python
def chat(self, user_message: str, history: list[dict] | None = None) -> str:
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

    parts = [block.text for block in final_message.content if block.type == "text"]
    return "\n".join(parts).strip()
```

**Key elements:**

| Element | Explanation |
|---|---|
| `tool_runner` | SDK helper that runs the tool-calling loop automatically — calls Claude, executes tools, feeds results back, repeats until done |
| `thinking={"type": "adaptive"}` | Enables Claude's internal reasoning chain. Claude decides whether and how much to think before answering. Improves accuracy on complex multi-step queries. |
| `for message in runner` | Iterates through each step (initial response, tool calls, tool results, final answer). We only use the last message. |
| `history` | The full prior conversation is passed every time so Claude has context across turns. |
| Text extraction | Only `text` blocks are extracted from the final response. `thinking` blocks are internal and not shown to the user. |

**Tool runner loop (what happens under the hood):**

```
Claude receives user message
       ↓
Claude returns tool_use block → SDK calls the Python method → returns result string
       ↓
Claude receives tool result
       ↓
(may call more tools...)
       ↓
Claude returns text block → chat() returns the text to the user
```

---

## 6. Interactive REPL

```python
def run_interactive(agent: BWAgent) -> None:
    history: list[dict] = []

    while True:
        user_input = input("You › ").strip()
        if user_input.lower() in ("exit", "quit", "q"):
            break

        response = agent.chat(user_input, history=history)
        print(f"\nAgent › {response}\n")

        history.append({"role": "user", "content": user_input})
        history.append({"role": "assistant", "content": response})
```

A simple stdin/stdout loop. Conversation history is accumulated in `history` and passed to every `chat()` call, giving Claude full context across the session.

> **Note on history growth:** In a long session, `history` can grow large and consume tokens.
> For production use, consider summarising or pruning old turns.

---

## 7. Entry point (main)

```python
def main() -> None:
    parser = argparse.ArgumentParser(...)
    parser.add_argument("--config", default="config/config.yaml")
    parser.add_argument("--once", metavar="QUESTION", default=None)
    args = parser.parse_args()

    config = load_config(str(config_path))
    setup_logging(config)

    with BWAgent(config) as agent:
        if args.once:
            print(agent.chat(args.once))
        else:
            run_interactive(agent)
```

Two modes:

| Mode | Command | Use case |
|---|---|---|
| Interactive | `python agent.py` | Conversational session |
| Single query | `python agent.py --once "..."` | Scripting / pipeline integration |

The `with BWAgent(config) as agent:` block ensures the SAP connection is always closed cleanly.

---

## 8. Full source

The complete source is in [agent.py](agent.py). The supporting modules are:

| File | Purpose |
|---|---|
| [sap_connector/connector.py](sap_connector/connector.py) | SAP backend facade |
| [sap_connector/rfc_client.py](sap_connector/rfc_client.py) | pyrfc wrapper |
| [sap_connector/odata_client.py](sap_connector/odata_client.py) | SAP Gateway OData client |
| [sap_connector/btp_client.py](sap_connector/btp_client.py) | BTP OAuth2 client |
| [bw_tools/definitions.py](bw_tools/definitions.py) | BW object type catalogue |
| [bw_tools/table_scanner.py](bw_tools/table_scanner.py) | RFC-based scanner |
| [bw_tools/custom_connector.py](bw_tools/custom_connector.py) | ZBC_BW_CONN_* wrappers |
| [config/config.yaml](config/config.yaml) | Connection and agent settings |
