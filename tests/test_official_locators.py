from unittest.mock import AsyncMock

from astrbot_plugin_context_enishi.channels.native import ImageRef

from .test_official import official as official


async def test_archived_media_without_native_receipt_remains_retrievable(
    official, image_bytes
):
    service, event, gateway = official.service, official.event, official.gateway
    gateway.current["record"]["message_id"] = None
    record = service.chat_sources.official(event).record(gateway.current)
    assert record["message_id"] is None
    image_id = record["message"][0]["file"]
    ref = ImageRef.parse(image_id, event)
    assert ref.kind == "archive" and ref.native_id == "500"
    assert ref.message_id == ""
    service.channels.bytes_from_source = AsyncMock(return_value=image_bytes)
    data, _ = await service.channels.read_image(event, image_id)
    assert data == image_bytes
    rich = next(part["id"] for part in record["message"] if part["type"] == "Json")
    result = await service.chat_sources.message_content(event, rich)
    assert result["message_id"] is None
    assert result["data"]["fields"]["title"] == "原始卡片"
