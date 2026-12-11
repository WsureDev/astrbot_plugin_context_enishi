import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from astrbot_plugin_context_enishi.context.group_flow.store import FlowStore


@pytest.mark.parametrize("separator", ["\u0085", "\u2028", "\u2029"])
def test_unicode_in_names_does_not_split_jsonl_records(separator):
    entry = {
        "seq": 1,
        "event_key": "native:message",
        "record": {"sender": {"nickname": f"before{separator}after"}},
    }
    text = json.dumps(entry, ensure_ascii=False) + "\n"
    store = FlowStore(Path("unused"))
    store._path = lambda scope: SimpleNamespace(
        is_file=lambda: True, read_text=lambda **kwargs: text
    )
    assert store._records("scope") == [entry]


def test_genuinely_invalid_json_still_fails_without_discarding_history():
    store = FlowStore(Path("unused"))
    store._path = lambda scope: SimpleNamespace(
        is_file=lambda: True, read_text=lambda **kwargs: '{"seq":1,"record":"broken\n'
    )
    with pytest.raises(json.JSONDecodeError):
        store._records("scope")
