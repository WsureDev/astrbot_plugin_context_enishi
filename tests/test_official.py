from __future__ import annotations

import copy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiohttp import ContentTypeError

from astrbot_plugin_context_enishi.awareness.service import ChatAwareness
from astrbot_plugin_context_enishi.channels.content_refs import ContentRef
from astrbot_plugin_context_enishi.channels.messages import event_record
from astrbot_plugin_context_enishi.channels.native import ImageRef
from astrbot_plugin_context_enishi.channels.transport import ChannelError
from astrbot_plugin_context_enishi.settings import platform_name

from .conftest import Event, picture, request, runner, text_factory
from .flow_support import bound_run, flow_request, flow_service, saved_history

NOW = 2_000_000_000


def view(mid="current", archive_id=500, text="当前消息", image=True):
    images = []
    parts = []
    if image:
        images = [
            dict(
                index=0,
                messageId=mid,
                url="/api/accounts/archive-bot/assets/" + mid,
                origin="current",
                name="image.png",
                mime="image/png",
            )
        ]
        parts = [dict(type="Image", image=0)]
    return dict(
        archiveId=archive_id,
        record=dict(
            message_id=mid,
            timestamp=NOW - 1,
            sender=dict(user_id="OPAQUE-USER", nickname="群内昵称"),
            message_str=text,
            message=parts,
        ),
        images=images,
        contents=[],
        source="qq_gateway_archive",
        coverage="Observed official archive only",
        replies=[],
    )


class Gateway:
    account_id = "archive-bot"
    account_path = "/api/accounts/archive-bot"
    base_url = "http://gateway.test"

    def __init__(self):
        self.scope = dict(
            accountId=self.account_id, peerKind="group", peerId="SAME-OPAQUE-ID"
        )
        self.current = view()
        self.current["record"]["message"].extend(
            [
                dict(
                    type="Reply",
                    id="quoted",
                    sender_id="QUOTED-USER",
                    sender_nickname="引用者",
                ),
                dict(type="Json", content=dict(kind="json", index=0)),
            ]
        )
        self.current["contents"] = [
            dict(
                kind="json",
                index=0,
                messageId="current",
                data={"ark_type": "miniapp", "fields": {"title": "原始卡片"}},
            )
        ]
        self.current["replies"] = [view("quoted", 100, "引用原文")]
        self.window_rows = [
            view("quoted", 100, "未触发的发言"),
            view("middle", 300, "另一条群消息"),
        ]
        self.calls = []
        self.failure = None

    async def call(self, method, path, *, query):
        self.calls.append((method, path, query))
        if self.failure:
            raise self.failure
        assert method == "GET"
        assert query["peerKind"] == "group" and query["peerId"] == "SAME-OPAQUE-ID"
        endpoint = path.removeprefix(self.account_path + "/context/")
        result = {}
        if endpoint.startswith("messages/"):
            result = copy.deepcopy(self.current)
            if endpoint != "messages/" + self.current["record"]["message_id"]:
                result = view("quoted", 100, "引用原文")
        elif endpoint.startswith("archive/"):
            result = copy.deepcopy(self.current)
            if endpoint != "archive/" + str(self.current["archiveId"]):
                result = view("quoted", 100, "引用原文")
        elif endpoint == "history":
            result = dict(
                messages=[copy.deepcopy(self.current)],
                nextCursor=500,
                hasMore=True,
                source="qq_gateway_archive",
                coverage="observed",
            )
        elif endpoint == "window":
            entries = [
                dict(seq=item["archiveId"], message=copy.deepcopy(item))
                for item in self.window_rows
                if query["after"] < item["archiveId"] < query["before"]
            ]
            result = dict(
                records=entries,
                total=len(entries),
                omitted=0,
                source="qq_gateway_archive",
                coverage="observed",
            )
        elif endpoint == "people":
            result = dict(
                source="qq_gateway_archive",
                chat=dict(chat_id="SAME-OPAQUE-ID", name="", member_count=None),
                participants=[
                    dict(
                        user_id="OPAQUE-USER",
                        display_name="群内昵称",
                        role="admin",
                        last_spoke_at=NOW - 1,
                        observed_messages=2,
                    )
                ],
                membership_complete=False,
                complete=False,
                coverage="observed",
                total_known=1,
                has_more=False,
                order="recent",
            )
        elif endpoint == "avatar":
            result = dict(
                user_id=query["userId"],
                url="https://qlogo.test/provided.jpg",
                source="official_message_author",
                supplied_by_event=True,
                note="actual event URL",
            )
        elif endpoint == "member":
            result = dict(
                user_id=query["userId"],
                nickname="群内昵称",
                role="admin",
                source="observed_official_messages",
                complete=False,
            )
        return {**result, "scope": self.scope}


@pytest.fixture
def official(service, monkeypatch):
    service.config["official_gateway"] = {"enabled": True}
    monkeypatch.setattr(
        "astrbot_plugin_context_enishi.awareness.participants.time.time", lambda: NOW
    )
    service.config["channel_settings"].append(
        dict(
            __template_key="qq_official",
            context=dict(
                image_mode="reference_only",
                caption_provider_id="vision",
                group_flow_enabled=True,
            ),
            awareness=dict(enabled=True, inject_environment=True),
        )
    )
    gateway = Gateway()
    event = Event(
        "qq_official",
        account="native-instance",
        chat="SAME-OPAQUE-ID",
        raw=SimpleNamespace(
            raw_data=dict(
                id="current",
                group_openid="SAME-OPAQUE-ID",
                author=dict(member_openid="OPAQUE-USER"),
            )
        ),
    )
    event.bot.gateway = gateway
    event.message_obj.message_id = "current"
    event.message_obj.timestamp = NOW - 1
    event.message_obj.self_id = "BOT-OPEN-ID"
    event.message_obj.message_str = "当前消息"
    event.get_sender_id = lambda: "OPAQUE-USER"
    event.set_extra(
        "qq_gateway",
        dict(account_id=gateway.account_id, event_type="GROUP_MESSAGE_CREATE"),
    )
    return SimpleNamespace(event=event, gateway=gateway, service=service)


async def test_official_history_images_and_rich_content_use_ts_without_onebot(official):
    event, service, gateway = official.event, official.service, official.gateway
    result = await service.chat_sources.message(event, "current")
    assert result["source"] == "qq_gateway_archive" and not result["complete"]
    image_id = result["message"][0]["file"]
    assert image_id.startswith("qqofficial://native-instance/group%3ASAME-OPAQUE-ID/")
    rich = next(part["id"] for part in result["message"] if part["type"] == "Json")
    detail = await service.chat_sources.message_content(event, rich)
    assert detail["data"]["fields"]["title"] == "原始卡片"
    images = await service.channels.current_images(event)
    assert [image.origin for image in images] == ["current", "reply"]
    assert images[1].ref.message_id == "quoted"
    history = await service.chat_sources.user_history(event, "OPAQUE-USER", 3, 1, "123")
    assert history["next_cursor"] == "500" and not history["scan_exhausted"]
    assert gateway.calls[-1][2]["before"] == 123
    assert gateway.calls[-1][2]["senderId"] == "OPAQUE-USER"
    assert event_record(event)["sender"]["nickname"] == "群内昵称"
    event.bot.call_action.assert_not_called()


async def test_official_environment_reports_observed_members_without_inventing_group_size(
    official,
):
    awareness = ChatAwareness(
        official.service.context, official.service.settings, lambda event: True
    )
    result = await awareness.environment(official.event)
    assert result["bot_id"] == "BOT-OPEN-ID"
    assert result["current_speaker"]["user_id"] == "OPAQUE-USER"
    assert result["reply_to"]["user_id"] == "QUOTED-USER"
    assert result["chat"]["member_count"] is None and not result["membership_complete"]
    assert result["participants"][0]["role"] == "admin"
    assert "群内昵称" in await awareness.request_hint(official.event)
    official.event.bot.call_action.assert_not_called()


async def test_official_image_and_opaque_member_avatar_resolve_to_downloadable_sources(
    official, image_bytes
):
    service, event = official.service, official.event
    service.channels.bytes_from_source = AsyncMock(return_value=image_bytes)
    images = await service.channels.current_images(event)
    path, metadata = await service.channels.fetch_image(event, images[0].ref.uri)
    assert path.is_file() and metadata["mime_type"] == "image/png"
    assert (
        service.channels.bytes_from_source.call_args.args[0]
        == "http://gateway.test/api/accounts/archive-bot/assets/current"
    )
    avatar = await service.chat_sources.user_avatar(event, "OPAQUE-USER")
    assert avatar.kind == "avatar"
    data, metadata = await service.channels.read_image(event, avatar.uri)
    assert data == image_bytes
    assert (
        service.channels.bytes_from_source.call_args.args[0]
        == "https://qlogo.test/provided.jpg"
    )
    assert event.get_extra("_enishi_official_avatar")["supplied_by_event"]
    service.channels.release_transfers(event)
    assert not path.exists()


async def test_official_reference_only_policy_preserves_ids_while_removing_pixels(
    official,
):
    service, event = official.service, official.event
    req = request(["data:image/png;base64,PIXELS"])
    await service.policy.prepare_request(event, req)
    assert req.image_urls == []
    uri = (await service.channels.current_images(event))[0].ref.uri
    old = runner(
        event,
        req,
        [dict(role="user", content=[picture("data:image/png;base64,OLD", uri)])],
    )
    await service.policy.before_step(old)
    assert "qqofficial://" in str(old.run_context.messages)
    assert "base64,OLD" not in str(old.run_context.messages)


async def test_media_and_content_references_reject_account_and_peer_namespace_changes(
    official,
):
    service, event = official.service, official.event
    record = await service.chat_sources.message(event, "current")
    image = record["message"][0]["file"]
    rich = next(part["id"] for part in record["message"] if part["type"] == "Json")
    other = copy.copy(event)
    other.chat = ""
    other.get_sender_id = lambda: "SAME-OPAQUE-ID"
    other.extra = {"qq_gateway": dict(event_type="C2C_MESSAGE_CREATE")}
    other.message_obj = SimpleNamespace(raw_message={}, message_id="current")
    with pytest.raises(ValueError, match="another channel"):
        ImageRef.parse(image, other)
    with pytest.raises(ValueError, match="当前机器人或会话"):
        ContentRef.parse(rich, other)
    official.gateway.scope = {**official.gateway.scope, "accountId": "wrong-account"}
    with pytest.raises(ChannelError, match="不属于当前账号"):
        await service.chat_sources.message(event, "current")


@pytest.mark.parametrize(
    "failure",
    [
        RuntimeError("QQ gateway HTTP 404"),
        ContentTypeError(
            SimpleNamespace(real_url="http://gateway.test/missing"), (), status=404
        ),
    ],
)
async def test_gateway_unavailable_does_not_block_reference_only_preparation(
    official, failure
):
    official.gateway.failure = failure
    official.event.message_obj.message = [
        dict(type="image", file="https://images.test/current.png")
    ]
    req = request(["data:image/png;base64,PIXELS"])
    await official.service.policy.prepare_request(official.event, req)
    assert req.image_urls == []
    assert "v0.3.0" in official.event.get_extra("_enishi_official_error")
    assert "qqofficial://" in str(req.extra_user_content_parts)


async def test_official_cron_environment_does_not_fabricate_a_native_message(official):
    event = copy.copy(official.event)
    event.platform = "cron"
    event.context_obj = SimpleNamespace(
        get_platform_inst=lambda platform: SimpleNamespace(
            config={"type": "qq_gateway"}
        )
    )
    event.message_obj = SimpleNamespace(
        raw_message={}, message=[], message_id="scheduler-id", self_id="BOT-OPEN-ID"
    )
    event.extra = {}
    awareness = ChatAwareness(
        official.service.context, official.service.settings, lambda event: True
    )
    result = await awareness.environment(event)
    assert result["current_speaker"]["actor_type"] == "system"
    assert result["current_speaker"]["user_id"] is None
    assert event_record(event)["message_id"] is None
    assert await official.service.channels.current_images(event) == []
    assert all("/messages/" not in path for _, path, _ in official.gateway.calls)


async def test_official_flow_keeps_only_local_cursors_and_commits_after_history_save(
    official, tmp_path
):
    state = flow_service(tmp_path)
    state.config["official_gateway"] = {"enabled": True}
    state.config["channel_settings"].append(
        dict(__template_key="qq_official", context=dict(group_flow_enabled=True))
    )
    flow, event = state.flow, official.event
    req = flow_request()
    await flow.prepare(event, req, text_factory)
    dump = flow.store.dump(event.unified_msg_origin)
    assert dump["records"] == []
    assert (
        flow.store.external_cursor(event.unified_msg_origin, "conversation")["cursor"]
        == 0
    )
    assert "未触发的发言" in str(req.contexts) and "另一条群消息" in str(req.contexts)
    assert "skipped_count" not in str(req.contexts)
    run = bound_run(flow, event, req)
    state.manager.fail = True
    with pytest.raises(OSError):
        await state.manager.update_conversation(
            event.unified_msg_origin, "conversation", history=saved_history(req)
        )
    assert (
        flow.store.external_cursor(event.unified_msg_origin, "conversation")["cursor"]
        == 0
    )
    state.manager.fail = False
    await state.manager.update_conversation(
        event.unified_msg_origin, "conversation", history=saved_history(req)
    )
    assert (
        flow.store.external_cursor(event.unified_msg_origin, "conversation")["cursor"]
        == 500
    )
    assert run.finished
    assert all(method == "GET" for method, _, _ in official.gateway.calls)
    flow.terminate()


async def test_official_clear_invalidates_pending_generation_without_deleting_gateway_history(
    official, tmp_path
):
    state = flow_service(tmp_path)
    state.config["official_gateway"] = {"enabled": True}
    state.config["channel_settings"].append(
        dict(__template_key="qq_official", context=dict(group_flow_enabled=True))
    )
    flow, event = state.flow, official.event
    req = flow_request()
    await flow.prepare(event, req, text_factory)
    previous = flow.store.external_cursor(event.unified_msg_origin, "conversation")[
        "generation"
    ]
    await flow.clear(event)
    assert not flow.pending
    assert not flow.store.commit(
        event.unified_msg_origin, "conversation", 500, previous
    )
    assert (
        flow.store.external_cursor(event.unified_msg_origin, "conversation")["cursor"]
        == 500
    )
    assert len(official.gateway.window_rows) == 2
    assert all(method == "GET" for method, _, _ in official.gateway.calls)
    flow.terminate()


@pytest.mark.parametrize("command", ["new", "reset"])
async def test_official_conversation_boundary_excludes_older_archived_messages(
    official, tmp_path, command
):
    state = flow_service(tmp_path)
    state.config["official_gateway"] = {"enabled": True}
    state.config["channel_settings"].append(
        dict(__template_key="qq_official", context=dict(group_flow_enabled=True))
    )
    flow, event = state.flow, official.event
    await flow.prepare(event, flow_request(), text_factory)
    old_generation = flow.store.external_cursor(
        event.unified_msg_origin, "conversation"
    )["generation"]
    boundary = copy.copy(event)
    boundary.extra = {
        "qq_gateway": dict(event.get_extra("qq_gateway")),
        "_clean_ltm_session": True,
    }
    boundary.message_obj = copy.copy(event.message_obj)
    boundary.message_obj.message_id = "boundary"
    boundary.message_obj.message_str = "/" + command
    official.gateway.current = view("boundary", 900, "/" + command)
    state.manager.current[event.unified_msg_origin] = "next-conversation"
    await flow.boundary(boundary)
    assert not flow.pending
    assert not flow.store.commit(
        event.unified_msg_origin, "conversation", 500, old_generation
    )
    assert (
        flow.store.external_cursor(event.unified_msg_origin, "next-conversation")[
            "cursor"
        ]
        == 900
    )
    followup = copy.copy(boundary)
    followup.extra = {"qq_gateway": dict(event.get_extra("qq_gateway"))}
    followup.message_obj = copy.copy(event.message_obj)
    followup.message_obj.message_id = "followup"
    official.gateway.current = view("followup", 1000, "新的触发消息")
    official.gateway.window_rows = [
        view("older", 800, "边界之前的消息"),
        view("newer", 950, "边界之后的消息"),
    ]
    req = flow_request(cid="next-conversation")
    await flow.prepare(followup, req, text_factory)
    assert "边界之后的消息" in str(req.contexts)
    assert "边界之前的消息" not in str(req.contexts)
    flow.terminate()


@pytest.mark.parametrize("name", ["qq_official", "qq_official_webhook", "qq_gateway"])
def test_all_native_official_names_select_the_official_policy(name, official):
    official.event.platform = name
    assert platform_name(official.event) == "qq_official"
    assert (
        official.service.settings.for_event(official.event).caption_provider_id
        == "vision"
    )
