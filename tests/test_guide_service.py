import ast
import json
from pathlib import Path
from types import MethodType, SimpleNamespace

import pytest
from astrbot.core.star.context import Context
from astrbot.core.star.star_manager import PluginManager
from astrbot.dashboard.api.plugins import _match_registered_web_api

from gif_guide import CARD_GROUPS, GifGuideService
from meme.templates import TemplateProcessor
from astrbot_plugin_gif_master.webui import GifGuideWebAPI


ROOT = Path(__file__).resolve().parents[1]


def command_handlers():
    tree = ast.parse((ROOT / "main.py").read_text(encoding="utf-8"))
    result = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call):
                continue
            func = decorator.func
            if not (
                isinstance(func, ast.Attribute)
                and func.attr == "command"
                and decorator.args
                and isinstance(decorator.args[0], ast.Constant)
            ):
                continue
            result[str(decorator.args[0].value)] = node.name
    return result


def test_every_card_uses_a_real_command_handler():
    handlers = command_handlers()
    for group in CARD_GROUPS:
        for command in group["commands"]:
            assert command["command"] in handlers
            assert command["handler"] == handlers[command["command"]]


def test_installed_resources_take_precedence_and_fallbacks_fill_gaps(tmp_path):
    installed = tmp_path / "installed"
    fallback = tmp_path / "fallback"
    installed.mkdir()
    fallback.mkdir()
    (installed / "petpet_hand.png").write_bytes(b"installed")
    (fallback / "petpet_hand.png").write_bytes(b"fallback")
    fallback.joinpath("lash_frames").mkdir()
    (fallback / "lash_frames" / "0.png").write_bytes(b"png")

    service = GifGuideService({}, installed, fallback)
    resources = {item["key"]: item for item in service.resource_snapshot()}

    assert resources["petpet"]["source"] == "installed"
    assert resources["petpet"]["installed_frame_count"] == 1
    assert resources["lash"]["source"] == "fallback"
    assert resources["lash"]["frame_count"] == 1
    assert resources["shoot"]["source"] is None

    processor = TemplateProcessor(str(tmp_path), {}, resolver=None)
    processor.resource_dir = str(installed)
    processor.fallback_resource_dir = str(fallback)
    assert Path(processor._resource_path("petpet_hand.png")) == installed / "petpet_hand.png"
    assert Path(processor._resource_path("lash_frames")) == fallback / "lash_frames"


@pytest.mark.asyncio
async def test_snapshot_is_read_only_and_excludes_unrelated_config(tmp_path):
    fallback = tmp_path / "fallback"
    fallback.mkdir()
    service = GifGuideService(
        {
            "send_mode": "作为文件发送",
            "enable_at_avatar": False,
            "default_width": 360,
            "max_width": 640,
            "default_fps": 12,
            "max_size_mb": 8,
            "max_concurrent_tasks": 3,
            "task_timeout_seconds": 150,
            "default_pixel_p": 64,
            "napcat_media_share_path": r"\\share-location\opaque-value",
            "font_path": r"C:\private\font.ttf",
        },
        tmp_path / "installed",
        fallback,
    )
    data = await service.snapshot()
    serialized = json.dumps(data, ensure_ascii=False)

    assert data["settings"]["send_mode"] == "作为文件发送"
    assert data["settings"]["enable_at_avatar"] is False
    assert data["settings"]["default_width"] == 360
    assert "share-location" not in serialized
    assert "private\\font" not in serialized
    assert data["notice"].startswith("页面打开只读取状态")
    petpet = data["groups"][0]["commands"][0]
    assert petpet["runtime_available"] is False
    assert petpet["missing"] == ["petpet"]


@pytest.mark.asyncio
async def test_real_ffmpeg_probe_does_not_expose_executable_path():
    service = GifGuideService({}, ROOT / "resource", ROOT / "resource_fallbacks")
    snapshot = await service._probe_ffmpeg()
    serialized = json.dumps(snapshot)

    assert "install_url" in snapshot
    assert ":\\" not in serialized
    assert "/usr/" not in serialized


def test_status_route_matches_production_metadata_and_real_host_router():
    metadata = PluginManager._load_plugin_metadata(str(ROOT))
    assert metadata is not None
    assert metadata.name == "GIF全能魔术工具箱"
    assert metadata.plugin_id == "astraea35/gif全能魔术工具箱"

    context = SimpleNamespace(registered_web_apis=[])
    context.register_web_api = MethodType(Context.register_web_api, context)
    context.get_all_stars = lambda: [metadata]
    plugin = SimpleNamespace(
        config={},
        resource_dir=ROOT / "resource",
        fallback_resource_dir=ROOT / "resource_fallbacks",
        context=context,
        plugin_id=metadata.plugin_id,
        name=metadata.plugin_id.split("/", 1)[1],
    )
    api = GifGuideWebAPI(plugin)
    api.register()

    assert len(context.registered_web_apis) == 1
    path, handler, methods, _description = context.registered_web_apis[0]
    assert path == "/GIF全能魔术工具箱/gif-guide/status"
    assert methods == ["GET"]
    assert handler == api.status

    expected_path = "GIF全能魔术工具箱/gif-guide/status"
    matched = _match_registered_web_api(
        context.registered_web_apis,
        expected_path,
        "GET",
    )
    assert matched is not None
    assert matched[0] == api.status
    assert matched[1] == {}
    assert (
        _match_registered_web_api(
            context.registered_web_apis,
            "astrbot_plugin_gif_master/gif-guide/status",
            "GET",
        )
        is None
    )
    assert (
        _match_registered_web_api(
            context.registered_web_apis,
            "gif全能魔术工具箱/gif-guide/status",
            "GET",
        )
        is None
    )


def test_status_route_falls_back_to_injected_plugin_name():
    routes = []
    plugin = SimpleNamespace(
        config={},
        resource_dir=ROOT / "resource",
        fallback_resource_dir=ROOT / "resource_fallbacks",
        context=SimpleNamespace(
            get_all_stars=lambda: [],
            register_web_api=lambda path, handler, methods, desc: routes.append(
                (path, handler, methods, desc)
            ),
        ),
        name="isolated-page-name",
    )

    api = GifGuideWebAPI(plugin)
    api.register()

    assert routes[0][0] == "/isolated-page-name/gif-guide/status"
