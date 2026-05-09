#!/bin/bash
# Start the BW Assistant FastAPI server
cd "$(dirname "$0")"

VENV="bw_cartography/.venv"

if [ ! -f "$VENV/bin/activate" ]; then
    echo "Virtual environment not found at $VENV"
    exit 1
fi

source "$VENV/bin/activate"
"$VENV/bin/pip" install -q fastapi "uvicorn[standard]" pydantic

export DYLD_LIBRARY_PATH=/usr/local/sap/nwrfcsdk/nwrfcsdk/lib
export PYTHONPATH=.

"$VENV/bin/uvicorn" server.main:app --reload --host 0.0.0.0 --port 8765
