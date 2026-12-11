"""CI-only import boundary: ordinary channels must work with no official modules."""

import importlib.abc
import os
import sys


class NoOfficialImports(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        blocked = (
            "botpy",
            "astrbot_plugin_qq_gateway",
            "astrbot.core.platform.sources.qqofficial",
            "astrbot.core.platform.sources.qqofficial_webhook",
            "astrbot_plugin_context_enishi.channels.official",
        )
        if any(fullname == name or fullname.startswith(name + ".") for name in blocked):
            raise ModuleNotFoundError(
                "Official integration deliberately absent in CI", name=fullname
            )
        return None


if os.environ.get("ENISHI_TEST_NO_OFFICIAL") == "1":
    sys.meta_path.insert(0, NoOfficialImports())
    sys._enishi_test_official_blocked = True
