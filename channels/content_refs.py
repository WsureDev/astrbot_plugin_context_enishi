"""Stateless, scoped references to native non-image message segments."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

from ..settings import platform_name, reference_scheme, reference_scope

CONTENT_TYPES = frozenset(
    {
        "json",
        "xml",
        "miniapp",
        "markdown",
        "music",
        "contact",
        "location",
        "file",
        "record",
        "video",
        "forward",
        "node",
        "onlinefile",
        "flashtransfer",
        "face",
        "mface",
        "poke",
        "dice",
        "rps",
    }
)
CONTENT_TYPE_ALIASES = {"nodes": "node", "forward_msg": "forward"}
CONTENT_READER = "get_channel_message_content"


def content_type(value):
    kind = str(value).lower()
    return CONTENT_TYPE_ALIASES.get(kind, kind)


@dataclass(frozen=True)
class ContentRef:
    account: str
    chat: str
    kind: str
    message_id: str
    index: int = 0
    platform: str = "qq"
    archive_id: int = 0

    @property
    def uri(self):
        path = "/".join(
            quote(value, safe="") for value in (self.chat, self.kind, self.message_id)
        )
        query = {"i": self.index}
        if self.archive_id:
            query["a"] = self.archive_id
        return f"{reference_scheme(self.platform)}://{quote(self.account, safe='')}/{path}?{urlencode(query)}"

    @classmethod
    def for_message(cls, event, kind, message_id, index, archive_id=0):
        return cls(
            str(event.get_platform_id()),
            reference_scope(event),
            kind,
            str(message_id),
            index,
            platform_name(event),
            archive_id,
        )

    @classmethod
    def parse(cls, value, event):
        if not isinstance(value, str) or not value:
            raise ValueError("请传入消息组件的完整 id")
        parsed = urlsplit(value)
        parts = [unquote(part) for part in parsed.path.lstrip("/").split("/")]
        platform = platform_name(event)
        if (
            platform not in {"qq", "qq_official"}
            or parsed.scheme != reference_scheme(platform)
            or len(parts) != 3
        ):
            raise ValueError("此工具需要 QQ 消息组件 id；图片仍使用读图工具")
        if unquote(parsed.netloc) != str(event.get_platform_id()) or parts[
            0
        ] != reference_scope(event):
            raise ValueError("消息组件不属于当前机器人或会话")
        query = parse_qs(parsed.query)
        indexes = query.get("i", [])
        archives = query.get("a", [])
        archive_id = 0
        if archives:
            if (
                platform != "qq_official"
                or len(archives) != 1
                or not archives[0].isdigit()
                or int(archives[0]) <= 0
            ):
                raise ValueError("消息组件归档定位无效")
            archive_id = int(archives[0])
        if (
            parts[1] not in CONTENT_TYPES
            or not parts[2]
            or len(indexes) != 1
            or not indexes[0].isdigit()
        ):
            raise ValueError("消息组件定位无效")
        return cls(
            unquote(parsed.netloc),
            parts[0],
            parts[1],
            parts[2],
            int(indexes[0]),
            platform,
            archive_id,
        )
