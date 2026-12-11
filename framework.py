"""Resolve the native modules split out of astr_main_agent in AstrBot 4.30."""

from __future__ import annotations

import importlib
import sys


def main_agent_module(part):
    legacy = getattr(sys.modules.get("astrbot.core"), "astr_main_agent", None)
    if legacy is not None:
        return legacy
    try:
        return importlib.import_module("astrbot.core.astr_main_agent")
    except ModuleNotFoundError as exc:
        if exc.name != "astrbot.core.astr_main_agent":
            raise
    return importlib.import_module("astrbot.core.astr_agent_runtime.main_agent." + part)


def tool_executor_class():
    try:
        from astrbot.core.astr_agent_runtime.tool_executor import FunctionToolExecutor
    except ModuleNotFoundError as exc:
        if exc.name not in {
            "astrbot.core.astr_agent_runtime",
            "astrbot.core.astr_agent_runtime.tool_executor",
        }:
            raise
        from astrbot.core.astr_agent_tool_exec import FunctionToolExecutor
    return FunctionToolExecutor


def computer_booter():
    try:
        from astrbot.core.astr_agent_runtime.computer.computer_client import get_booter
    except ModuleNotFoundError as exc:
        if exc.name not in {
            "astrbot",
            "astrbot.core",
            "astrbot.core.astr_agent_runtime",
            "astrbot.core.astr_agent_runtime.computer",
            "astrbot.core.astr_agent_runtime.computer.computer_client",
        }:
            raise
        from astrbot.core.computer.computer_client import get_booter
    return get_booter
