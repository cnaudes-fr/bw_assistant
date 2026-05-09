# ZAOSAPCON — ABAP Function Group Installation Guide

## Purpose

This function group provides RFC-enabled read access to BW metadata including
BLOB / RAWSTRING fields that `RFC_READ_TABLE` cannot return.

## Function Modules

| FM | Purpose | Key BLOB decoded |
|---|---|---|
| `ZAOSAPCON_GET_ADSO` | ADSO headers + field structure | `RSOADSO.XML_UI` via `SMUM_XML_PARSE` |
| `ZAOSAPCON_GET_HCPR` | Composite Provider + components | `RSO_COMPOSITE_PROVIDER_GET` |
| `ZAOSAPCON_GET_DS`   | DataSources + ODP/HANA links | `RSDS_DATASOURCE_SINGLE_GET` + `SMUM_XML_PARSE` |

## Installation Steps

### 1. Create Function Group

In SE80 (or SE37):
- Create Function Group: `ZAOSAPCON`
- Copy the type definitions from `ZAOSAPCON_TOP.abap` into the TOP include of the function group

### 2. Create Each Function Module

For each `.abap` file:
- Create FM with the name matching the filename (e.g., `ZAOSAPCON_GET_ADSO`)
- Set **Processing Type**: `Remote-Enabled Module`
- Set **RFC Support**: `RFC`
- Copy the source code from the corresponding `.abap` file

### 3. Assign Authorization

The calling RFC user needs:
```
Authorization Object : S_RFC
Field RFC_TYPE       : FUGR
Field RFC_NAME       : ZAOSAPCON
Field ACTVT          : 16 (Execute)
```

### 4. Transport

Standard transport request. Target: all systems where the Python cartography will run against.

## Python Integration

The Python client in `src/bw_cartography/acquisition/bw_apis.py` automatically:
1. Checks whether each Z-FM exists on the target system (`_z_fm_available`)
2. Uses the Z-FM if available
3. Falls back to `RFC_READ_TABLE` (without BLOB data) if not installed

This means the Python application works in both states — with or without the Z-FMs installed.
