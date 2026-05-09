"""
BW Cartography — Main entry point

Usage:
    python main.py [--config config/config.yaml] [--step objects|flows|mapping|all]

Pipeline:
    1. Connect to SAP BW via RFC (+ optional HANA direct connection)
    2. Acquire data  — preferred: ZAOSAPCON Z-FMs (single call per dataset)
                     — fallback:  RFC_READ_TABLE + BW kernel APIs
    3. Write results to embedded DuckDB (→ .duckdb file + optional Parquet export)

Connector detection
    If ZAOSAPCON_PING succeeds and returns EV_OK='X', the Z-FM path is used.
    Otherwise the pipeline falls back to the RFC_READ_TABLE + table_reader path.
    The fallback does not populate load statistics or field-level mapping
    (those require complex SQL only available inside ABAP).
"""
import argparse
import logging
import os
import sys

import yaml

# ---------------------------------------------------------------------------
# Bootstrap: make src/ importable when running from project root
# ---------------------------------------------------------------------------
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

from bw_cartography.acquisition import bw_apis
from bw_cartography.acquisition import table_reader as tr
from bw_cartography.connection.rfc_client import RFCClient
from bw_cartography.connection.hana_client import HanaClient
from bw_cartography.output.database import CartographyDB
from bw_cartography.output.writer import write_all
from bw_cartography.scanner.object_scanner import scan_objects
from bw_cartography.scanner.hana_scanner import scan_hana_views
from bw_cartography.relationships.flow_builder import build_flows


# ---------------------------------------------------------------------------
# Logging setup
# ---------------------------------------------------------------------------

def _setup_logging(log_config: dict) -> None:
    level = getattr(logging, log_config.get("level", "INFO").upper(), logging.INFO)
    log_file = log_config.get("file", "")

    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if log_file:
        os.makedirs(os.path.dirname(log_file), exist_ok=True)
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))

    logging.basicConfig(
        level=level,
        format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=handlers,
    )


# ---------------------------------------------------------------------------
# Config loader
# ---------------------------------------------------------------------------

def load_config(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


# ---------------------------------------------------------------------------
# Main orchestration
# ---------------------------------------------------------------------------

def run(config: dict, step: str = "all") -> dict:
    """
    Execute the cartography pipeline up to ``step``.

    Parameters
    ----------
    config : loaded config dict
    step   : "objects" | "flows" | "mapping" | "all"

    Returns
    -------
    dict with keys "objects", "flows", "mapping_7x", "mapping_3x_ts",
    "mapping_3x_up", "load_stats" (whichever were computed)
    """
    logger = logging.getLogger(__name__)
    scan_cfg   = config.get("scan", {})
    output_cfg = config.get("output", {})
    results: dict = {}

    # ------------------------------------------------------------------
    # RFC connection
    # ------------------------------------------------------------------
    rfc_cfg = config["sap"]["rfc"]
    rfc = RFCClient(rfc_cfg)
    rfc.connect()

    # ------------------------------------------------------------------
    # Optional HANA direct connection
    # ------------------------------------------------------------------
    hana: HanaClient | None = None
    if scan_cfg.get("enable_hana_scan") and HanaClient.is_available():
        hana_cfg = config["sap"].get("hana", {})
        if hana_cfg.get("host"):
            hana = HanaClient(hana_cfg)
            hana.connect()
        else:
            logger.warning("HANA scan enabled but no hana.host configured — skipping.")

    try:
        # ------------------------------------------------------------------
        # Detect whether the Z-FM connector is installed
        # ------------------------------------------------------------------
        use_connector = bw_apis.is_available(rfc)
        if use_connector:
            logger.info("ZAOSAPCON detected — using Z-FM acquisition path.")
        else:
            logger.info("ZAOSAPCON not available — using RFC_READ_TABLE fallback.")

        # ==================================================================
        # ACQUISITION — Z-FM path
        # ==================================================================
        if use_connector:
            lang      = scan_cfg.get("language", "E")
            date_from = scan_cfg.get("date_from", "").replace("-", "")
            date_to   = scan_cfg.get("date_to", "").replace("-", "")

            logger.info("=== STEP: Object Scan (Z-FM) ===")
            objects, obj_fields = bw_apis.get_objects(rfc, lang=lang,
                                                       date_from=date_from,
                                                       date_to=date_to)
            results["objects"]    = objects
            results["obj_fields"] = obj_fields
            logger.info("Objects: %d  |  Field records: %d", len(objects), len(obj_fields))

            if step == "objects":
                return results

            logger.info("=== STEP: Flow / Relationship Build (Z-FM) ===")
            flows = bw_apis.get_flows(rfc)
            results["flows"] = flows
            logger.info("Flow records: %d", len(flows))

            if step == "flows":
                return results

            mapping_7x: list[dict]    = []
            mapping_3x_ts: list[dict] = []
            mapping_3x_up: list[dict] = []
            load_stats: list[dict]    = []

            if scan_cfg.get("enable_mapping", True):
                logger.info("=== STEP: Field Mapping (Z-FM) ===")
                mapping_7x, mapping_3x_ts, mapping_3x_up = bw_apis.get_mapping(rfc)
                logger.info(
                    "Mapping — 7x: %d  3x_ts: %d  3x_up: %d",
                    len(mapping_7x), len(mapping_3x_ts), len(mapping_3x_up),
                )

            if scan_cfg.get("enable_load_stats", True):
                logger.info("=== STEP: Load Statistics (Z-FM) ===")
                load_stats = bw_apis.get_load_stats(rfc, include_3x=True)
                logger.info("Load stat records: %d", len(load_stats))

            results["mapping_7x"]    = mapping_7x
            results["mapping_3x_ts"] = mapping_3x_ts
            results["mapping_3x_up"] = mapping_3x_up
            results["load_stats"]    = load_stats

        # ==================================================================
        # ACQUISITION — RFC_READ_TABLE fallback path
        # ==================================================================
        else:
            logger.info("=== STEP: Object Scan (RFC_READ_TABLE fallback) ===")
            objects, structural_flows = scan_objects(rfc, config, hana=hana)
            results["objects"] = objects
            logger.info(
                "Objects: %d  |  Structural flow links: %d",
                len(objects), len(structural_flows),
            )

            if hana and scan_cfg.get("enable_hana_scan"):
                logger.info("=== STEP: HANA View Scan ===")
                hana_objects, hana_flows = scan_hana_views(hana)
                objects = objects + hana_objects
                structural_flows = structural_flows + hana_flows
                results["objects"] = objects

            if step == "objects":
                return results

            logger.info("=== STEP: Flow / Relationship Build (RFC_READ_TABLE fallback) ===")
            flows = build_flows(rfc, objects, structural_flows)
            results["flows"] = flows
            logger.info("Flow records: %d", len(flows))

            if step == "flows":
                return results

            # Mapping and load_stats require the Z-FM connector
            results["mapping_7x"]    = []
            results["mapping_3x_ts"] = []
            results["mapping_3x_up"] = []
            results["load_stats"]    = []
            if scan_cfg.get("enable_mapping", True):
                logger.warning(
                    "Field mapping requires ZAOSAPCON — skipped in fallback mode."
                )

    finally:
        rfc.disconnect()
        if hana:
            hana.disconnect()

    # ======================================================================
    # OUTPUT — write to DuckDB
    # ======================================================================
    if step == "all":
        _write_output(results, output_cfg, logger)

    logger.info("=== Cartography pipeline complete ===")
    _print_summary(results, logger)
    return results


def _write_output(results: dict, output_cfg: dict, logger: logging.Logger) -> None:
    """Persist all results to a DuckDB file (and optionally export Parquet)."""
    local_path = output_cfg.get("local_path", "./output")
    db_path = output_cfg.get("db_path", os.path.join(local_path, "cartography.duckdb"))

    logger.info("=== STEP: Write to DuckDB (%s) ===", db_path)
    with CartographyDB(db_path) as db:
        db.setup_schema()
        write_all(
            db,
            objects        = results.get("objects", []),
            flows          = results.get("flows", []),
            mapping_7x     = results.get("mapping_7x", []),
            mapping_3x_ts  = results.get("mapping_3x_ts", []),
            mapping_3x_up  = results.get("mapping_3x_up", []),
            load_stats     = results.get("load_stats", []),
            truncate_first = True,
        )
        counts = db.row_counts()
        logger.info(
            "DB row counts — objects: %d  flows: %d  details: %d  mapping: %d",
            counts["carto_objects"], counts["carto_flows"],
            counts["carto_flow_detail"], counts["carto_flow_mapping"],
        )

        fmt = output_cfg.get("format", "")
        if fmt == "parquet":
            parquet_dir = os.path.join(local_path, "parquet")
            db.export_parquet(parquet_dir)
            logger.info("Parquet files exported to %s", parquet_dir)


def _print_summary(results: dict, logger: logging.Logger) -> None:
    logger.info(
        "Summary — Objects: %d  |  Flows: %d  |  "
        "Mapping 7x: %d  3x_ts: %d  3x_up: %d  |  Load stats: %d",
        len(results.get("objects", [])),
        len(results.get("flows", [])),
        len(results.get("mapping_7x", [])),
        len(results.get("mapping_3x_ts", [])),
        len(results.get("mapping_3x_up", [])),
        len(results.get("load_stats", [])),
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="SAP BW Cartography Scanner")
    parser.add_argument(
        "--config",
        default="config/config.yaml",
        help="Path to config.yaml (default: config/config.yaml)",
    )
    parser.add_argument(
        "--step",
        choices=["objects", "flows", "mapping", "all"],
        default="all",
        help="Pipeline step to run up to (default: all)",
    )
    args = parser.parse_args()

    config = load_config(args.config)
    _setup_logging(config.get("logging", {}))

    run(config, step=args.step)


if __name__ == "__main__":
    main()
