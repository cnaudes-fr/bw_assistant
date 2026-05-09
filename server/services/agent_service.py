"""
AgentService — wraps agent.py (Claude-powered BW analyst) for the FastAPI routes.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bw_cartography" / "src"))

logger = logging.getLogger(__name__)


def _load_config() -> dict:
    path = ROOT / "bw_cartography" / "config" / "config.yaml"
    with open(path) as f:
        return yaml.safe_load(f)


def ask(question: str, conversation_history: list[dict] | None = None) -> dict:
    """
    Send a question to the BW Agent (Claude + SAP tools).

    Parameters
    ----------
    question             : the user's natural-language question
    conversation_history : optional prior messages for multi-turn conversations

    Returns
    -------
    dict with keys:
        answer   : Claude's response text
        history  : updated conversation history for the next turn
    """
    try:
        # Import here to avoid loading anthropic SDK at server startup
        # if the user only uses cartography features
        from agent import BWAgent
        config = _load_config()
        agent  = BWAgent(config)

        history = conversation_history or []
        answer, updated_history = agent.ask(question, history)

        return {
            "answer":  answer,
            "history": updated_history,
        }
    except ImportError as e:
        raise RuntimeError(
            f"BW Agent dependencies not available: {e}. "
            "Make sure anthropic SDK is installed."
        )
    except Exception as e:
        logger.error("agent_service.ask failed: %s", e)
        raise
