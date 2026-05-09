# ZAOSAPCON — SAP RFC Connector for BW Cartography

## Why this connector exists

`RFC_READ_TABLE` has three hard limitations that block the BW cartography:

| Limitation | Affected data | Impact |
|---|---|---|
| Cannot read RAWSTRING / BLOB fields | `RSOADSO.XML_UI` (ADSO structure) | No field-level inventory for ADSOs |
| Cannot run JOIN / UNION / window SQL | Transformation mapping, load stats | Mapping and monitoring data unavailable |
| Cannot call BW kernel APIs | `RSDS_DATASOURCE_SINGLE_GET`, `RSO_COMPOSITE_PROVIDER_GET` | No ODP/HANA view resolution |

This function group solves all three by running the logic inside ABAP where there are no restrictions.

---

## Function Modules

| FM | Data returned | Why Z-FM is needed |
|---|---|---|
| `ZAOSAPCON_PING` | Version, system info, auth check | Connectivity handshake |
| `ZAOSAPCON_GET_OBJECTS` | Full object inventory + ADSO fields + HCPR components | `RSOADSO.XML_UI` is RAWSTRING; `RSO_COMPOSITE_PROVIDER_GET` is a kernel API |
| `ZAOSAPCON_GET_FLOWS` | All source→target data flow edges | Filtering, dedup, ghost-flow exclusion in ABAP |
| `ZAOSAPCON_GET_MAPPING` | 7.x + 3.x field-level mapping | Window functions (`ROW_NUMBER OVER PARTITION BY`), multi-level UNION — impossible with RFC_READ_TABLE |
| `ZAOSAPCON_GET_LOAD_STATS` | Last DTP run status per flow | Complex JOIN across 6 tables with subquery — impossible with RFC_READ_TABLE |

---

## Installation

### Step 1 — Create Function Group

In **SE80** (or via **ABAP Development Tools** in Eclipse):

```
Object type : Function Group
Name        : ZAOSAPCON
Short text  : BW Cartography RFC Connector
Package     : $TMP (dev) or your Z-package (transport)
```

Copy the full content of `ZAOSAPCON_TOP.abap` into the **TOP include** of the function group (auto-named `LZAOSAPCONTOP`).

### Step 2 — Create each Function Module

For each FM file, create the FM in **SE37**:

| FM Name | Processing type | Remote-enabled |
|---|---|---|
| `ZAOSAPCON_PING` | Remote-Enabled Module | ✓ |
| `ZAOSAPCON_GET_OBJECTS` | Remote-Enabled Module | ✓ |
| `ZAOSAPCON_GET_FLOWS` | Remote-Enabled Module | ✓ |
| `ZAOSAPCON_GET_MAPPING` | Remote-Enabled Module | ✓ |
| `ZAOSAPCON_GET_LOAD_STATS` | Remote-Enabled Module | ✓ |

Copy source code from each `.abap` file.
The helper FORMs (`LOAD_DATASOURCES`, `ENRICH_HISTORY`, `_COLLECT_*`) belong in the **function group include** — place them in a new include `LZAOSAPCONF01`.

### Step 3 — Authorize the RFC user

The Python application's RFC user needs:

```
Auth object : S_RFC
  RFC_TYPE  : FUGR
  RFC_NAME  : ZAOSAPCON
  ACTVT     : 16 (Execute)

Auth object : S_TABU_DIS (for underlying table reads)
  DICBERCLS : &NC&   (or specific classes for BW tables)
  ACTVT     : 03 (Display)
```

### Step 4 — Transport

Create a transport request and assign all objects:
- Function group `ZAOSAPCON`
- All 5 FMs

Transport sequence: DEV → QAT → PRD (standard TR procedure).

---

## Python Usage

```python
from bw_cartography.connection.rfc_client import RFCClient

with RFCClient(config["sap"]["rfc"]) as rfc:

    # 1. Verify connector is installed
    ping = rfc.call("ZAOSAPCON_PING")
    print(ping["EV_VERSION"], ping["EV_OK"])

    # 2. Get all objects (single call replaces 10+ RFC_READ_TABLE calls)
    result = rfc.call("ZAOSAPCON_GET_OBJECTS", IV_LANGU="E")
    objects    = list(result["ET_OBJECTS"])     # list of dicts
    obj_fields = list(result["ET_OBJ_FIELDS"])  # ADSO fields + HCPR components

    # 3. Get flow graph
    result = rfc.call("ZAOSAPCON_GET_FLOWS")
    flows = list(result["ET_FLOWS"])

    # 4. Get field mapping
    result = rfc.call("ZAOSAPCON_GET_MAPPING")
    mapping_7x    = list(result["ET_MAP_7X"])
    mapping_3x_ts = list(result["ET_MAP_3X_TS"])
    mapping_3x_up = list(result["ET_MAP_3X_UP"])

    # 5. Get load statistics
    result = rfc.call("ZAOSAPCON_GET_LOAD_STATS", IV_INCLUDE_3X="X")
    load_stats = list(result["ET_LOAD_STATS"])
```

---

## Graceful degradation

The Python `bw_apis.py` module checks for connector presence at startup via `ZAOSAPCON_PING`. If the FM is not installed, it falls back to `RFC_READ_TABLE` for the data it can still access (no BLOB, no complex joins).

---

## Naming convention

If your SAP landscape uses a different Z-prefix (e.g., `ZAOSIS_`, `ZBW_`), do a global search-replace on `ZAOSAPCON` before installation.
