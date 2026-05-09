#!/usr/bin/env python3
"""CLI bridge for the bw_agentic_ai Eclipse plugin.

Commands
--------
  list-objects
      Print a JSON array of all ADSO and Composite Provider objects.

  scan-descending <OBJECT_NAME>
      Print a JSON tree of the full descending (toward sources) data lineage
      for the given HCPR or ADSO, including field mapping per transformation.
      Requires the ZAOSAPCON ABAP function group installed in the system.
"""
import sys
import json
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

import yaml
from bw_cartography.connection.rfc_client import RFCClient
from bw_cartography.acquisition import bw_apis
from bw_cartography.acquisition.table_reader import read_advanced_dsos, read_composite_providers
from bw_cartography.scanner.flow_scanner import build_indexes, scan_descending


def _load_config():
    config_path = os.path.join(os.path.dirname(__file__), "config", "config.yaml")
    with open(config_path) as f:
        return yaml.safe_load(f)


def _connect(config):
    rfc = RFCClient(config["sap"]["rfc"])
    rfc.connect()
    return rfc


# ──────────────────────────────────────────────────────────────────────────────
# Command: list-objects
# ──────────────────────────────────────────────────────────────────────────────

def cmd_list_objects():
    config = _load_config()
    rfc = _connect(config)
    try:
        result = []
        if bw_apis.is_available(rfc):
            objects, _ = bw_apis.get_objects(rfc, lang="E")
            for obj in objects:
                if getattr(obj, "OBJTYP", "") in ("ADSO", "HCPR"):
                    result.append({
                        "name": getattr(obj, "OBJNM", ""),
                        "type": getattr(obj, "OBJTYP", ""),
                        "description": getattr(obj, "OBJDESC", "") or "",
                        "infoarea": getattr(obj, "INFOAREA", "") or "",
                    })
        else:
            rows = read_advanced_dsos(rfc) + read_composite_providers(rfc)
            for obj in rows:
                result.append({
                    "name": obj.get("OBJNM", ""),
                    "type": obj.get("OBJTYP", ""),
                    "description": obj.get("OBJDESC", ""),
                    "infoarea": obj.get("INFOAREA", ""),
                })
        print(json.dumps(result, ensure_ascii=False))
    finally:
        rfc.disconnect()


# ──────────────────────────────────────────────────────────────────────────────
# Command: scan-descending
# ──────────────────────────────────────────────────────────────────────────────

def cmd_scan_descending(object_name: str):
    """Recursively build the descending lineage tree for the given object."""
    config = _load_config()
    rfc = _connect(config)
    try:
        if not bw_apis.is_available(rfc):
            raise RuntimeError(
                "ZAOSAPCON is not installed on this system. "
                "Please deploy the ABAP function group before using scan-descending."
            )

        objects, obj_fields = bw_apis.get_objects(rfc, lang="E")
        flows = bw_apis.get_flows(rfc)
        mapping_7x, _mapping_3x_ts, mapping_3x_up = bw_apis.get_mapping(rfc)

        obj_index, fields_by_parent, flows_by_target, map_by_tranid, map_by_updid = \
            build_indexes(objects, obj_fields, flows, mapping_7x, mapping_3x_up)

        tree = scan_descending(
            object_name,
            obj_index, fields_by_parent, flows_by_target,
            map_by_tranid, map_by_updid,
        )
        print(json.dumps(tree, ensure_ascii=False))
    finally:
        rfc.disconnect()


# ──────────────────────────────────────────────────────────────────────────────
# Entry point
# ──────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        if cmd == "list-objects":
            cmd_list_objects()
        elif cmd == "scan-descending" and len(sys.argv) > 2:
            cmd_scan_descending(sys.argv[2])
        else:
            print(json.dumps({"error": f"Unknown command or missing argument: {cmd}"}),
                  file=sys.stderr)
            sys.exit(1)
    except Exception as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        sys.exit(1)
