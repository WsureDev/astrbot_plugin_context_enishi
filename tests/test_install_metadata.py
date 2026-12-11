"""Run native install validation and page discovery without booting AstrBot."""

from __future__ import annotations

import ast
import copy
import json
import logging
import os
import posixpath
import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Literal

import pytest
import yaml
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

ROOT = Path(__file__).resolve().parents[1]


def native_class(path, name, namespace, methods=None):
    source = ast.parse(path.read_text(encoding="utf-8"))
    node = next(
        item
        for item in source.body
        if isinstance(item, ast.ClassDef) and item.name == name
    )
    if methods is not None:
        node.bases = []
        node.decorator_list = []
        node.body = [
            item for item in node.body if getattr(item, "name", None) in methods
        ]
    tree = ast.Module(
        body=[*ast.parse("from __future__ import annotations").body, node],
        type_ignores=[],
    )
    exec(compile(ast.fix_missing_locations(tree), str(path), "exec"), namespace)
    return namespace[name]


def native_constant(path, name):
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name
            for target in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError(f"Native constant missing: {name}")


@pytest.fixture
def installer(monkeypatch):
    source = os.environ.get("ASTRBOT_SOURCE")
    if not source:
        pytest.skip("set ASTRBOT_SOURCE for native install validation")
    sdk = Path(source) / "astrbot"
    manager_path = sdk / "core/star/star_manager.py"
    if "ViewSpec.model_validate" not in manager_path.read_text(encoding="utf-8"):
        pytest.skip("this SDK predates strict view declaration validation")

    module = ModuleType("enishi_native_metadata_contract")
    monkeypatch.setitem(sys.modules, module.__name__, module)
    namespace = module.__dict__
    namespace.update(
        Path=Path,
        Literal=Literal,
        BaseModel=BaseModel,
        ConfigDict=ConfigDict,
        Field=Field,
        model_validator=model_validator,
        dataclass=dataclass,
        field=field,
        json=json,
        yaml=yaml,
        logger=logging.getLogger(__name__),
        SpecifierSet=SpecifierSet,
        InvalidSpecifier=InvalidSpecifier,
        PluginDependencyError=ValueError,
        posixpath=posixpath,
        # This plugin declares no inter-plugin services. Do not import Core or
        # initialize unrelated service registries for an installation check.
        discover_service_names=lambda path: [],
    )
    star = sdk / "core/star/star.py"
    updater = sdk / "core/star/updater.py"
    namespace["PLUGIN_METADATA_FILENAMES"] = native_constant(
        star, "PLUGIN_METADATA_FILENAMES"
    )
    namespace["PLUGIN_METADATA_REQUIRED_FIELDS"] = native_constant(
        updater, "PLUGIN_METADATA_REQUIRED_FIELDS"
    )
    native_class(star, "StarMetadata", namespace)
    view_type = native_class(
        sdk / "core/message/interactive_ui.py", "ViewSpec", namespace
    )
    views_module = ModuleType("astrbot.core.message.interactive_ui")
    views_module.ViewSpec = view_type
    monkeypatch.setitem(sys.modules, views_module.__name__, views_module)
    native_class(updater, "_PluginUpdater", namespace, {"validate_plugin_metadata"})
    manager = native_class(
        manager_path,
        "PluginManager",
        namespace,
        {"_load_plugin_metadata", "_load_plugin_i18n"},
    )

    page_source = sdk / "dashboard/services/plugin_page_service.py"
    for name in ("PLUGIN_PAGE_ROOT_DIR_NAMES", "PLUGIN_PAGE_ENTRY_FILE_NAME"):
        namespace[name] = native_constant(page_source, name)
    native_class(page_source, "PluginPage", namespace)

    async def isdir(path):
        return Path(path).is_dir()

    async def isfile(path):
        return Path(path).is_file()

    namespace["aio_ospath"] = SimpleNamespace(isdir=isdir, isfile=isfile)
    service = native_class(
        page_source,
        "PluginPageService",
        namespace,
        {
            "normalize_plugin_page_name",
            "get_plugin_root_dir",
            "resolve_plugin_pages_root",
            "discover_plugin_pages",
        },
    )
    pages = service()
    pages.plugin_manager = SimpleNamespace(plugin_store_path=ROOT.parent)
    return manager._load_plugin_metadata, pages


def test_previous_entry_file_declaration_reproduces_install_failure(
    installer, tmp_path
):
    load, _ = installer
    metadata = copy.deepcopy(yaml.safe_load((ROOT / "metadata.yaml").read_text()))
    metadata["pages"][0]["entry_file"] = "index.html"
    (tmp_path / "metadata.yaml").write_text(yaml.safe_dump(metadata), encoding="utf-8")
    with pytest.raises(ValidationError, match="entry_file"):
        load(str(tmp_path))


async def test_native_installer_accepts_metadata_and_finds_capabilities_page(installer):
    load, pages = installer
    metadata = load(str(ROOT))
    assert metadata.name == "astrbot_plugin_context_enishi"
    assert metadata.views[0].name == "capabilities"
    assert metadata.views[0].target == "plugin_page"
    metadata.root_dir_name = ROOT.name
    discovered = await pages.discover_plugin_pages(metadata)
    assert [(page.name, page.entry_file) for page in discovered] == [
        ("capabilities", "index.html")
    ]
