"""Thin access to scoped TS archive projections; no official login or local history."""

from __future__ import annotations

import asyncio
from urllib.parse import quote

from ..settings import official_peer, reference_scope
from .content_refs import ContentRef
from .native import ImageRef, SourceImage, field
from .transport import ChannelError

CACHE_KEY = "_enishi_official_message"


class OfficialChannel:
    def __init__(self, transport, event):
        self.transport, self.event = transport, event
        self.gateway = getattr(transport.client(event), "gateway", None)
        if self.gateway is None or not callable(getattr(self.gateway, "call", None)):
            raise ChannelError(
                "官方历史与媒体需要 QQ 网关桥接；当前实例没有 gateway 传输"
            )
        self.peer_kind, self.peer_id = official_peer(event)
        self.query = dict(peerKind=self.peer_kind, peerId=self.peer_id)

    async def call(self, path, **query):
        try:
            result = await asyncio.wait_for(
                self.gateway.call(
                    "GET",
                    self.gateway.account_path + "/context/" + path,
                    query={**self.query, **query},
                ),
                self.transport.timeout,
            )
        except Exception as exc:
            hint = "官方归档查询失败"
            if getattr(exc, "status", None) == 404 or "HTTP 404" in str(exc):
                hint += "；请确认消息已采集，且 TS 网关已升级至 v0.3.0"
            raise ChannelError(hint + " (" + type(exc).__name__ + ")") from exc
        actual = result.get("scope", {})
        expected = dict(accountId=self.gateway.account_id, **self.query)
        if any(actual.get(key) != value for key, value in expected.items()):
            raise ChannelError("网关结果不属于当前账号、消息类型或会话")
        return result

    def image_ref(self, message_id, index, archive_id=0):
        if archive_id:
            return ImageRef(
                "qq_official",
                str(self.event.get_platform_id()),
                reference_scope(self.event),
                "archive",
                str(archive_id),
                message_id,
                index,
            )
        return ImageRef(
            "qq_official",
            str(self.event.get_platform_id()),
            reference_scope(self.event),
            "message",
            message_id,
            message_id,
            index,
        )

    def record(self, view):
        result = dict(view["record"])
        result["sender"] = dict(result.get("sender", {}))
        result["message"] = []
        locator = result.get("message_id") or "archived"
        for original in view["record"].get("message", []):
            part = dict(original)
            image = part.pop("image", None)
            content = part.pop("content", None)
            if image is not None:
                part["file"] = self.image_ref(
                    result.get("message_id") or "", int(image), view["archiveId"]
                ).uri
            if content is not None:
                part["id"] = ContentRef.for_message(
                    self.event,
                    content["kind"],
                    locator,
                    int(content["index"]),
                    view["archiveId"],
                ).uri
            result["message"].append(part)
        return result

    async def message(self, message_id):
        result = await self.call("messages/" + quote(str(message_id), safe=""))
        if str(field(self.event.message_obj, "message_id", "")) == str(message_id):
            self.event.set_extra(
                CACHE_KEY, dict(view=result, record=self.record(result))
            )
            self.event.set_extra("_enishi_official_error", None)
        return result

    async def current(self):
        cached = self.event.get_extra(CACHE_KEY)
        if cached is not None:
            return cached["view"]
        error = self.event.get_extra("_enishi_official_error")
        if error:
            raise ChannelError(error)
        return await self.message(str(field(self.event.message_obj, "message_id", "")))

    async def images(self):
        current = await self.current()
        output = []
        for view in [current, *current.get("replies", [])]:
            for image in view.get("images", []):
                origin = image["origin"]
                if view is not current:
                    origin = "reply"
                output.append(
                    SourceImage(
                        self.image_ref(
                            image["messageId"], int(image["index"]), view["archiveId"]
                        ),
                        self.absolute(image["url"]),
                        origin,
                    )
                )
        return output

    def absolute(self, url):
        if url.startswith(
            "/api/accounts/" + quote(self.gateway.account_id, safe="") + "/"
        ):
            return self.gateway.base_url.rstrip("/") + url
        if url.startswith(("https://", "http://")):
            return url
        raise ChannelError("网关未提供可用的媒体 URL")

    async def image_source(self, ref):
        if ref.kind == "avatar":
            result = await self.call("avatar", userId=ref.native_id)
            return self.absolute(result["url"])
        if ref.kind == "archive":
            view = await self.call("archive/" + ref.native_id)
        else:
            view = await self.message(ref.message_id or ref.native_id)
        images = view.get("images", [])
        selected = next(
            (image for image in images if image["index"] == ref.index), None
        )
        if selected is None:
            raise ChannelError("归档原消息中没有这个图片序号")
        return self.absolute(selected["url"])

    async def history(self, user_id, limit, cutoff, before_id):
        query = dict(limit=limit, since=cutoff)
        if user_id:
            query["senderId"] = user_id
        if before_id:
            if not str(before_id).isdigit() or int(before_id) <= 0:
                raise ValueError("官方群历史使用返回的本地递增游标，不是官方消息 ID")
            query["before"] = int(before_id)
        result = await self.call("history", **query)
        cursor = result.get("nextCursor")
        return dict(
            source=result["source"],
            messages=[self.record(view) for view in result["messages"]],
            pages=1,
            next_cursor=str(cursor or ""),
            scan_exhausted=not result["hasMore"],
            complete=False,
            coverage=result["coverage"],
        )

    async def window(self, cursor, trigger, options):
        limit = options["max_delta_messages"] or 500
        result = await self.call(
            "window",
            after=cursor,
            before=trigger,
            limit=min(limit, 1000),
            includeSelf=str(options["record_self_messages"]).lower(),
            includeEmpty=str(options["record_empty_messages"]).lower(),
        )
        return dict(
            records=[
                dict(seq=entry["seq"], record=self.record(entry["message"]))
                for entry in result["records"]
            ],
            missing=result["omitted"],
            total=result["total"],
            source=result["source"],
            coverage=result["coverage"],
        )

    async def content(self, ref):
        if ref.archive_id:
            view = await self.call("archive/" + str(ref.archive_id))
        else:
            view = await self.message(ref.message_id)
        selected = next(
            (
                part
                for part in view.get("contents", [])
                if part["kind"] == ref.kind and part["index"] == ref.index
            ),
            None,
        )
        if selected is None:
            raise ChannelError("归档原消息中没有这个类型或序号的组件")
        return dict(
            ok=True,
            source="qq_gateway_archive",
            id=ref.uri,
            message_id=view["record"].get("message_id"),
            type=ref.kind,
            index=ref.index,
            data=selected["data"],
            complete=False,
        )


def fallback_images(event):
    """Keep current native IDs usable while archive enrichment is unavailable."""
    message_id = str(field(event.message_obj, "message_id", "") or "")
    images = []
    if not message_id:
        return images
    for part in field(event.message_obj, "message", []) or []:
        kind = field(part, "type", "")
        if str(field(kind, "value", kind)).lower() not in {
            "image",
            "componenttype.image",
        }:
            continue
        ref = ImageRef(
            "qq_official",
            str(event.get_platform_id()),
            reference_scope(event),
            "message",
            message_id,
            message_id,
            len(images),
        )
        images.append(
            SourceImage(ref, str(field(part, "url") or field(part, "file") or ""))
        )
    return images


def event_record(event):
    cached = event.get_extra(CACHE_KEY)
    if cached is not None:
        result = dict(cached["record"])
        result["sender"] = dict(result.get("sender", {}))
        result["message"] = [dict(part) for part in result.get("message", [])]
        return result
    from .message_components import component, framework_components
    from .messages import _record

    obj = event.message_obj
    raw = field(obj, "raw_message", {})
    payload = field(raw, "raw_data", raw)
    author = field(payload, "author", {})
    sender = field(obj, "sender", {})
    mid = field(obj, "message_id") or field(payload, "id")
    parts = framework_components(field(obj, "message", []), event, mid)
    parts.extend(
        component("Image", file=image.ref.uri) for image in fallback_images(event)
    )
    return _record(
        mid,
        field(obj, "timestamp") or field(payload, "timestamp"),
        field(author, "member_openid")
        or field(author, "user_openid")
        or field(sender, "user_id")
        or event.get_sender_id(),
        field(author, "member_nickname")
        or field(author, "username")
        or field(sender, "nickname"),
        field(obj, "message_str") or field(payload, "content"),
        parts,
    )
