# BW Agent

A Claude-powered conversational agent for querying SAP BW metadata. It uses the Anthropic SDK tool-runner pattern with adaptive thinking and exposes SAP as a set of tools (RFC, OData, BTP, custom ABAP connector).

---

## Architecture

```
agent.py                  ← Claude agent (tool definitions, chat loop)
├── sap_connector/        ← SAP backend layer
│   ├── connector.py      ← Facade — selects backend per operation
│   ├── rfc_client.py     ← pyrfc wrapper (RFC_READ_TABLE, any FM)
│   ├── odata_client.py   ← SAP Gateway OData (Basic auth + CSRF)
│   └── btp_client.py     ← SAP BTP OAuth2 client_credentials
└── bw_tools/             ← BW metadata layer
    ├── definitions.py    ← Object type catalogue (17 types, safe_fields)
    ├── table_scanner.py  ← RFC-based scanner with name/date filters
    └── custom_connector.py ← ZBC_BW_CONN_* FM wrappers (Cartography)
```

### Connection priority

1. **Custom ABAP connector** (`ZBC_BW_CONN_*`) — pre-joined metadata in a single RFC call. Used when installed (probed once at startup via `ZBC_BW_CONN_PING`).
2. **RFC** (`pyrfc` + `RFC_READ_TABLE`) — direct table reads for any object type.
3. **OData** (SAP Gateway) — REST alternative; used by `call_odata` tool.
4. **BTP** (OAuth2) — cloud API endpoint; used by `call_odata` tool with `service_key="btp"`.

---

## Installation

### 1. Python dependencies

```bash
pip install -r requirements.txt
```

### 2. SAP RFC SDK (optional — for RFC/BAPI access)

`pyrfc` requires the SAP NetWeaver RFC SDK (nwrfcsdk) to be installed on the machine. See [PyRFC documentation](https://github.com/SAP/PyRFC) for platform-specific instructions.

Once the SDK is installed:

```bash
pip install pyrfc
```

If `pyrfc` is not installed, the agent falls back to OData/BTP for all operations. RFC tools will return an error message indicating that RFC is unavailable.

### 3. Anthropic API key

```bash
export ANTHROPIC_API_KEY=sk-ant-...
```

---

## Configuration

Copy and edit `config/config.yaml`:

```yaml
rfc:
  enabled: true
  ashost: "your-bw-host.domain.com"
  sysnr: "00"
  client: "100"
  user: "RFC_USER"
  passwd: ""          # or set SAP_RFC_PASSWORD env var

odata:
  enabled: false
  base_url: "https://your-bw-host/sap/opu/odata/sap"
  user: "ODATA_USER"
  passwd: ""          # or set SAP_ODATA_PASSWORD env var

btp:
  enabled: false
  token_url: "https://your-subaccount.authentication.eu10.hana.ondemand.com/oauth/token"
  api_base_url: "https://your-service.cfapps.eu10.hana.ondemand.com"
  client_id: ""       # or set SAP_BTP_CLIENT_ID env var
  client_secret: ""   # or set SAP_BTP_CLIENT_SECRET env var

custom_connector:
  enabled: true       # set to false to skip ZBC_BW_CONN_PING probe

agent:
  model: "claude-opus-4-6"
  language: "E"
  default_max_rows: 200
```

### Environment variable overrides

| Variable              | Overrides              |
|-----------------------|------------------------|
| `SAP_RFC_PASSWORD`    | `rfc.passwd`           |
| `SAP_ODATA_PASSWORD`  | `odata.passwd`         |
| `SAP_BTP_CLIENT_ID`   | `btp.client_id`        |
| `SAP_BTP_CLIENT_SECRET` | `btp.client_secret`  |

---

## Usage

### Interactive chat

```bash
python agent.py
python agent.py --config /path/to/config.yaml
```

### Single question (non-interactive)

```bash
python agent.py --once "List all ADSOs whose name starts with ZFCO"
python agent.py --once "How many active InfoCubes are there?"
python agent.py --once "Show me the data flow for ADSO ZFCO_ORDERS"
```

---

## Available agent tools

| Tool | Description |
|---|---|
| `ping_system` | Check connectivity for all configured backends |
| `list_object_types` | Show all supported BW object types with their SAP tables |
| `scan_bw_objects` | Scan BW metadata by object type with name/date filters |
| `query_table` | Raw RFC_READ_TABLE query on any SAP table |
| `call_rfc_function` | Call any RFC function module with arbitrary parameters |
| `call_odata` | Query an OData or BTP service endpoint |
| `call_custom_connector` | Call a ZBC_BW_CONN_* function directly |

### Supported object types

| Code | Label | SAP Table |
|---|---|---|
| CUBE | InfoCube / MultiProvider | RSDCUBE |
| ODSO | Classic DSO | RSDODSO |
| ADSO | Advanced DSO (aDSO) | RSOADSO |
| HCPR | CompositeProvider | RSOHCPR |
| OOVI | Open ODS View | RSFBP |
| SPO  | Semantically Partitioned Object (BW 7.x) | RSSPART |
| AGGL | Aggregation Level | RSPLS_ALVL |
| TRAN | Transformation | RSTRAN |
| DTP | Data Transfer Process | RSBKDTP |
| UPDR | Update Rules (3.x) | RSUPDINFO |
| RSDS | DataSource (7.x) | RSDS |
| OLTP | DataSource (3.x) | RSOLTPSOURCE |
| ISFS | InfoSource | RSIS |
| QRY | BEx Query | RSRREPDIR |
| DEST | Open Hub Destination | RSBOHDEST |
| IOBJ | InfoObject | RSDCHABAS |
| PRCH | Process Chain | RSPCCHAIN |
| AREA | InfoArea | RSDAREA |
| SRCS | Source System | RSBASIDOC |

---

## Custom ABAP connector (ZBC_BW_CONN_*)

If the Cartography project function group is installed on the BW system, the agent automatically uses it for richer metadata queries:

| FM | Method | Returns |
|---|---|---|
| `ZBC_BW_CONN_PING` | `ping()` | System info |
| `ZBC_BW_CONN_GET_OBJECTS` | `get_objects()` | Full object inventory + field structure |
| `ZBC_BW_CONN_GET_FLOWS` | `get_flows()` | Complete data flow graph |
| `ZBC_BW_CONN_GET_MAPPING` | `get_mapping()` | Field-level transformation mappings |
| `ZBC_BW_CONN_GET_LOAD_STATS` | `get_load_stats()` | Recent load history |

The agent probes availability with `ZBC_BW_CONN_PING` once at startup and caches the result. If not available, it falls back to `RFC_READ_TABLE` scans transparently.

---

## Example conversation

```
You: What InfoProviders exist in the ZFCO area?

Agent: I'll scan for InfoCubes, ADSOs and CompositeProviders filtered to the ZFCO area.
[calls scan_bw_objects(object_type="ADSO", name_filter="ZFCO*")]
[calls scan_bw_objects(object_type="CUBE", name_filter="ZFCO*")]
[calls scan_bw_objects(object_type="HCPR", name_filter="ZFCO*")]

Found 12 objects in the ZFCO namespace:
- ADSO ZFCO_ORDERS — Sales Orders (active)
- ADSO ZFCO_INVOICE — Invoice Data (active)
...

You: Show me the transformation chain feeding ZFCO_ORDERS

Agent: [calls call_custom_connector(method="get_flows")]
The data flow for ZFCO_ORDERS is:
  DataSource 2LIS_11_VAHDR (ERP) → DTP → Transformation → ADSO ZFCO_ORDERS
```
