"""Recursive descending flow scanner for SAP BW.

Traverses the lineage tree *downward toward sources* from a given HCPR or
ADSO root.  The result is a nested dict that can be serialised to JSON and
handed to Claude or a DBT code-generator.

Tree structure produced
-----------------------
For an HCPR root:
  {name, type, description, infoarea,
   components: [
     {name, type, tlogo, link_to_parent,   # link_to_parent: UNION|JOIN
      sources: [...],                        # if the component is an ADSO
      components: [...]}                     # if the component is another HCPR
   ]}

For an ADSO/ODSO/CUBE root:
  {name, type, description, infoarea,
   sources: [
     {name, type, link_type,                # link_type: LOADING|VIRTUAL
      transformation_id,
      field_mapping: [{source_field, target_field, rule, ?code}],
      sources: [...]}                        # recursive
   ]}

Leaf nodes (DataSources, HANA views, characteristics …) will have an empty
sources list once no further incoming flows are found in the system.

Cycle detection
---------------
`visited` is propagated as an immutable frozenset so that sibling branches
are independent (a node can appear in two different branches of the same HCPR
without being flagged as cyclic, as long as it is not its own ancestor).
"""
from __future__ import annotations

MAX_DEPTH = 20  # hard stop to prevent runaway recursion


# ──────────────────────────────────────────────────────────────────────────────
# Index builders
# ──────────────────────────────────────────────────────────────────────────────

def build_indexes(objects, obj_fields, flows, mapping_7x, mapping_3x_up):
    """Convert raw API lists into fast-lookup dicts.

    Parameters (all can be ObjectRecord/FlowRecord dataclass instances or plain dicts)
    ----------
    objects       : list returned by bw_apis.get_objects()  – first element
    obj_fields    : list returned by bw_apis.get_objects()  – second element
    flows         : list returned by bw_apis.get_flows()
    mapping_7x    : list returned by bw_apis.get_mapping()  – first element
    mapping_3x_up : list returned by bw_apis.get_mapping()  – third element
    """
    # Object index: name → object (dataclass or dict)
    obj_index = {}
    for obj in objects:
        name = _attr(obj, "OBJNM")
        if name:
            obj_index[name] = obj

    # Fields / component list: parent_name → [field_dict, ...]
    fields_by_parent: dict[str, list] = {}
    for f in obj_fields:
        parent = f.get("PARENT_NM", "")
        fields_by_parent.setdefault(parent, []).append(f)

    # Flows indexed by target: OBJ_TGT → [flow, ...]
    flows_by_target: dict[str, list] = {}
    for flow in flows:
        tgt = _attr(flow, "OBJ_TGT")
        if tgt:
            flows_by_target.setdefault(tgt, []).append(flow)

    # 7.x mapping indexed by TRANID
    map_by_tranid: dict[str, list] = {}
    for m in mapping_7x:
        tid = m.get("TRANID", "")
        if tid:
            map_by_tranid.setdefault(tid, []).append(m)

    # 3.x update-rule mapping indexed by UPDID
    map_by_updid: dict[str, list] = {}
    for m in mapping_3x_up:
        uid = m.get("UPDID", "")
        if uid:
            map_by_updid.setdefault(uid, []).append(m)

    return obj_index, fields_by_parent, flows_by_target, map_by_tranid, map_by_updid


# ──────────────────────────────────────────────────────────────────────────────
# Public entry point
# ──────────────────────────────────────────────────────────────────────────────

def scan_descending(
    root_name: str,
    obj_index: dict,
    fields_by_parent: dict,
    flows_by_target: dict,
    map_by_tranid: dict,
    map_by_updid: dict,
    visited: frozenset | None = None,
    depth: int = 0,
) -> dict:
    """Recursively build the descending lineage tree for *root_name*."""
    if visited is None:
        visited = frozenset()

    if depth > MAX_DEPTH:
        return {"name": root_name, "type": "MAX_DEPTH_REACHED", "sources": []}

    if root_name in visited:
        return {"name": root_name, "type": "CYCLIC_REF", "sources": []}

    visited = visited | {root_name}

    obj = obj_index.get(root_name, {})
    obj_type = _attr(obj, "OBJTYP") or "UNKNOWN"

    node = {
        "name": root_name,
        "type": obj_type,
        "description": _attr(obj, "OBJDESC"),
        "infoarea": _attr(obj, "INFOAREA"),
    }

    if obj_type == "HCPR":
        node["components"] = _expand_hcpr(
            root_name, obj_index, fields_by_parent, flows_by_target,
            map_by_tranid, map_by_updid, visited, depth,
        )
    else:
        node["sources"] = _expand_sources(
            root_name, obj_index, fields_by_parent, flows_by_target,
            map_by_tranid, map_by_updid, visited, depth,
        )

    return node


# ──────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ──────────────────────────────────────────────────────────────────────────────

def _expand_hcpr(hcpr_name, obj_index, fields_by_parent, flows_by_target,
                 map_by_tranid, map_by_updid, visited, depth):
    """Expand the components of a Composite Provider."""
    components = [
        f for f in fields_by_parent.get(hcpr_name, [])
        if f.get("FIELD_ROLE") == "COMPONENT"
    ]
    result = []
    for comp in components:
        comp_name = comp.get("COMP_OBJNM", "")
        tlogo = comp.get("COMP_OBJTP", "")
        # DATATYPE carries LS_COMP-COMPTYPE: U=Union, J=Join, blank→Union
        comptype_raw = comp.get("DATATYPE", "")
        link_to_parent = (
            "JOIN" if comptype_raw == "J"
            else "UNION"
        )

        child = scan_descending(
            comp_name, obj_index, fields_by_parent, flows_by_target,
            map_by_tranid, map_by_updid, visited, depth + 1,
        )
        child["link_to_parent"] = link_to_parent
        child["tlogo"] = tlogo
        result.append(child)
    return result


def _expand_sources(obj_name, obj_index, fields_by_parent, flows_by_target,
                    map_by_tranid, map_by_updid, visited, depth):
    """Expand the incoming flows (sources) for an ADSO / ODSO / CUBE / etc."""
    result = []
    for flow in flows_by_target.get(obj_name, []):
        src_name = _attr(flow, "OBJNM_SRC")
        trans_id = _attr(flow, "TRFNID")
        upd_id = _attr(flow, "UPDID")
        link_type = _attr(flow, "LINK_TYPE") or "LOADING"

        if trans_id and trans_id in map_by_tranid:
            mapping = _summarise_mapping_7x(map_by_tranid[trans_id])
        elif upd_id and upd_id in map_by_updid:
            mapping = _summarise_mapping_3x(map_by_updid[upd_id])
        else:
            mapping = []

        child = scan_descending(
            src_name, obj_index, fields_by_parent, flows_by_target,
            map_by_tranid, map_by_updid, visited, depth + 1,
        )
        child["link_type"] = link_type
        child["transformation_id"] = trans_id
        child["field_mapping"] = mapping
        result.append(child)
    return result


def _summarise_mapping_7x(rows: list) -> list:
    """Compact the 7.x field mapping rows into a deduplicated list."""
    seen: set = set()
    out = []
    for m in rows:
        src = m.get("PARAMNM", "")
        tgt = m.get("FIELDNM", "")
        rule = m.get("RULETYPE", "DIRECT")
        key = (src, tgt)
        if key in seen:
            continue
        seen.add(key)
        entry: dict = {"source_field": src, "target_field": tgt, "rule": rule}
        code = m.get("CODEID", "")
        if code:
            entry["code"] = code
        out.append(entry)
    return out


def _summarise_mapping_3x(rows: list) -> list:
    """Compact the 3.x update-rule mapping rows."""
    seen: set = set()
    out = []
    for m in rows:
        src = m.get("CSIOBJNM", "")
        tgt = m.get("ICIOBJNM", "")
        rule = m.get("RULETYPE", "DIRECT")
        key = (src, tgt)
        if key in seen:
            continue
        seen.add(key)
        out.append({"source_field": src, "target_field": tgt, "rule": rule})
    return out


def _attr(obj, key: str) -> str:
    """Get an attribute from either a dataclass instance or a plain dict."""
    if isinstance(obj, dict):
        return obj.get(key, "") or ""
    return getattr(obj, key, "") or ""
