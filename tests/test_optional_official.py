from __future__ import annotations

import base64
import importlib
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from astrbot_plugin_context_enishi.channels.messages import event_meta, event_record
from astrbot_plugin_context_enishi.channels.transport import ChannelError
from astrbot_plugin_context_enishi.settings import MODE_DISABLED

from .conftest import Event, request, text_factory
from .test_main import Config
from .test_main import plugin_class as plugin_class


def official_rule():
    return dict(
        __template_key="qq_official",
        context=dict(image_mode="reference_only", group_flow_enabled=True),
        awareness=dict(enabled=True, inject_environment=True),
    )


def fake_gateway():
    return SimpleNamespace(
        account_id="account",
        account_path="/api/accounts/account",
        base_url="http://gateway.test",
        call=AsyncMock(),
    )


def plugin_for(service, plugin_class, config):
    plugin = plugin_class(service.context, Config(config))
    plugin.organizer.channels = service.channels
    plugin.organizer.text_factory = text_factory
    return plugin


def test_ordinary_defaults_do_not_enable_or_create_official_channel():
    schema = json.loads((Path(__file__).parents[1] / "_conf_schema.json").read_text())
    assert {row["__template_key"] for row in schema["channel_settings"]["default"]} == {
        "qq",
        "telegram",
    }
    assert schema["official_gateway"]["items"]["enabled"]["default"] is False
    assert "qq_official" in schema["channel_settings"]["templates"]


@pytest.mark.parametrize(
    "enabled,configured,transport",
    [
        (False, False, True),
        (False, True, True),
        (True, False, True),
        (True, True, False),
    ],
)
async def test_unavailable_official_integration_preserves_native_requests(
    service, plugin_class, enabled, configured, transport
):
    config = dict(official_gateway=dict(enabled=enabled), channel_settings=[])
    if configured:
        config["channel_settings"].append(official_rule())
    plugin = plugin_for(service, plugin_class, config)
    event = Event("qq_official", chat="official-group")
    event.message_obj.message_str = "native text"
    gateway = fake_gateway()
    if transport:
        event.bot.gateway = gateway
    assert not plugin.participates(event)
    if not enabled or not configured:
        assert plugin.settings.for_event(event).mode == MODE_DISABLED
        assert not plugin.settings.awareness_for_event(event).enabled
        assert not plugin.settings.flow_enabled(event)
    req = request(["native-image-pixels"])
    await plugin.prepare_media(event, req)
    assert req.image_urls == ["native-image-pixels"]
    assert req.system_prompt == "persona" and req.extra_user_content_parts == []
    assert event_record(event)["message_str"] == "native text"
    assert "source" not in event_meta(event)
    gateway.call.assert_not_called()
    event.bot.call_action.assert_not_called()
    with pytest.raises(ChannelError):
        plugin.awareness.sources.official(event)


def test_legacy_gateway_property_errors_do_not_break_optional_detection(
    service, plugin_class
):
    class MissingOptionalClient:
        @property
        def gateway(self):
            raise ModuleNotFoundError("no official SDK", name="botpy")

    plugin = plugin_for(
        service,
        plugin_class,
        dict(official_gateway=dict(enabled=True), channel_settings=[official_rule()]),
    )
    event = Event("qq_official")
    event.bot = MissingOptionalClient()
    assert not plugin.participates(event)


def test_opted_in_compatible_transport_is_selected_without_importing_an_sdk(
    service, plugin_class
):
    plugin = plugin_for(
        service,
        plugin_class,
        dict(official_gateway=dict(enabled=True), channel_settings=[official_rule()]),
    )
    event = Event("qq_official")
    event.bot.gateway = fake_gateway()
    assert plugin.participates(event)
    event.bot.gateway.call.assert_not_called()


@pytest.mark.parametrize("platform", ["aiocqhttp", "telegram"])
async def test_napcat_and_telegram_media_remain_independent_of_official_gateway(
    service, plugin_class, platform, image_bytes
):
    service.config["official_gateway"] = dict(enabled=True)
    plugin = plugin_for(service, plugin_class, service.config)
    if platform == "telegram":
        event = service.event
    else:
        event = Event(
            platform,
            chat="123",
            raw=dict(
                message_id="current",
                message=[
                    dict(
                        type="image",
                        data=dict(file="native-image"),
                    )
                ],
            ),
        )

        async def action(name, **params):
            if name == "get_msg":
                return dict(
                    group_id="123", message=event.message_obj.raw_message["message"]
                )
            if name == "get_image":
                return dict(base64=base64.b64encode(image_bytes).decode())
            raise AssertionError("Unexpected ordinary-channel action: " + name)

        event.bot.call_action.side_effect = action
    assert plugin.participates(event)
    images = await service.channels.current_images(event)
    assert images and all(
        not image.ref.uri.startswith("qqofficial://") for image in images
    )
    data, metadata = await service.channels.read_image(event, images[0].ref.uri)
    assert data == image_bytes and metadata["mime_type"] == "image/png"
    assert not service.chat_sources.has_official_gateway(event)


@pytest.mark.skipif(
    os.environ.get("ENISHI_TEST_NO_OFFICIAL") != "1",
    reason="Dedicated no-official environment",
)
def test_no_official_ci_really_blocks_optional_modules():
    assert getattr(sys, "_enishi_test_official_blocked", False)
    for module in (
        "botpy",
        "astrbot_plugin_qq_gateway",
        "astrbot_plugin_context_enishi.channels.official",
    ):
        assert module not in sys.modules
        with pytest.raises(ModuleNotFoundError):
            importlib.import_module(module)
