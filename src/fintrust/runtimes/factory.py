from __future__ import annotations

from functools import lru_cache

from fintrust.config import get_settings
from fintrust.runtimes.adk_runtime import AdkRuntime
from fintrust.runtimes.base import InvestigationRuntime
from fintrust.runtimes.langgraph_runtime import LangGraphRuntime


@lru_cache
def get_runtime(name: str) -> InvestigationRuntime:
    if name == "langgraph":
        return LangGraphRuntime(get_settings().checkpoint_db_path)
    if name == "adk":
        return AdkRuntime(get_settings().adk_session_db_path)
    raise ValueError(f"Unknown runtime: {name}")
