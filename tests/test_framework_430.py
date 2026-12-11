from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from astrbot_plugin_context_enishi import framework
from astrbot_plugin_context_enishi.capabilities.service import CapabilityService
from astrbot_plugin_context_enishi.context.runtime import RunnerIntegration
from astrbot_plugin_context_enishi.settings import MODE_REFERENCE_ONLY


def test_main_agent_resolves_split_module_without_hiding_dependency_errors(monkeypatch):
    module = SimpleNamespace()

    def imported(name):
        if name == "astrbot.core.astr_main_agent":
            raise ModuleNotFoundError(name=name)
        assert name == "astrbot.core.astr_agent_runtime.main_agent.persona"
        return module

    monkeypatch.setattr(framework.importlib, "import_module", imported)
    assert framework.main_agent_module("persona") is module

    def broken(name):
        raise ModuleNotFoundError(name="missing_dependency")

    monkeypatch.setattr(framework.importlib, "import_module", broken)
    with pytest.raises(ModuleNotFoundError) as error:
        framework.main_agent_module("persona")
    assert error.value.name == "missing_dependency"


async def test_close_removes_completed_tasks_before_queued_callbacks(monkeypatch):
    service = CapabilityService(SimpleNamespace(), {})
    service.persist = AsyncMock()
    completed = asyncio.get_running_loop().create_future()
    completed.set_result(None)
    service.tasks.add(completed)
    completed.add_done_callback(service.tasks.discard)
    gather = asyncio.gather
    calls = 0

    def bounded_gather(*tasks, **kwargs):
        nonlocal calls
        calls += 1
        if calls > 3:
            raise AssertionError("completed tasks caused a non-yielding shutdown loop")
        return gather(*tasks, **kwargs)

    monkeypatch.setattr(asyncio, "gather", bounded_gather)
    await service.close()
    assert not service.tasks
    service.persist.assert_awaited_once()


async def test_reference_only_caption_adapter_keeps_native_signature_and_config():
    @dataclass
    class Config:
        provider_settings: dict = field(
            default_factory=lambda: {
                "default_image_caption_provider_id": "captioner",
                "other": True,
            }
        )

    event = SimpleNamespace(unified_msg_origin="bot:GroupMessage:group")
    settings = SimpleNamespace(
        for_event=lambda event: SimpleNamespace(mode=MODE_REFERENCE_ONLY)
    )
    owner = SimpleNamespace(settings=settings, enabled_event=lambda event: True)
    integration = RunnerIntegration(owner)
    integration.active = True
    received = []

    async def prepare_request(
        event, plugin_context, config, provider, req, collected_input=None
    ):
        received.append((config, req, collected_input))
        return "prepared"

    module = SimpleNamespace(prepare_request=prepare_request)
    integration.defer_builtin_caption(module)
    original_config = Config()
    try:
        result = await module.prepare_request(
            event, object(), original_config, object(), "request", "input"
        )
        assert result == "prepared"
        adapted, req, collected = received[0]
        assert adapted.provider_settings["default_image_caption_provider_id"] == ""
        assert adapted.provider_settings["other"] is True
        assert (
            original_config.provider_settings["default_image_caption_provider_id"]
            == "captioner"
        )
        assert (req, collected) == ("request", "input")
    finally:
        for target, name, original, wrapper, local in reversed(integration.patches):
            setattr(target, name, original)
