from __future__ import annotations

import asyncio
import copy
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


PLUGIN_REPOSITORY = "https://github.com/Astraea35/astrbot_plugin_gif_master"
RESOURCE_GUIDE_URL = f"{PLUGIN_REPOSITORY}/blob/main/README.md#-资源文件准备表情模板"
FFMPEG_DOWNLOAD_URL = "https://ffmpeg.org/download.html"

RESOURCE_SPECS = {
    "petpet": {
        "label": "摸头手部精灵图",
        "relative": "petpet_hand.png",
        "kind": "file",
        "install": "将 560×112 的 5 帧横向透明 PNG 放到 resource/petpet_hand.png。",
    },
    "shoot": {
        "label": "发射序列帧",
        "relative": "shoot_frames",
        "kind": "directory",
        "install": "将 PNG 序列帧放入 resource/shoot_frames/。",
    },
    "behead": {
        "label": "斩击序列帧",
        "relative": "behead_frames",
        "kind": "directory",
        "install": "将 PNG 序列帧放入 resource/behead_frames/。",
    },
    "do": {
        "label": "双人互动序列帧",
        "relative": "do_frames",
        "kind": "directory",
        "install": "将 PNG 序列帧放入 resource/do_frames/。",
    },
    "lash": {
        "label": "鞭击互动序列帧",
        "relative": "lash_frames",
        "kind": "directory",
        "install": "将 PNG 序列帧放入 resource/lash_frames/。",
    },
}


CARD_GROUPS = [
    {
        "id": "interaction",
        "title": "互动模板",
        "description": "优先回复图片；模板可用发送者或 @ 目标头像补位。",
        "commands": [
            {
                "id": "petpet",
                "title": "摸头杀",
                "handler": "cmd_petpet",
                "command": "摸头",
                "invocation": "/摸头",
                "input": "回复一张图片或动图；未附图时，QQ 会尝试使用发送者头像。",
                "badges": ["回复图片", "发送者头像"],
                "parameters": [],
                "output": "动图 GIF",
                "resource": "petpet",
                "preview": "assets/previews/petpet.gif",
                "poster": "assets/previews/petpet.png",
            },
            {
                "id": "shoot",
                "title": "头像发射",
                "handler": "cmd_shoot",
                "command": "发射",
                "invocation": "/发射",
                "input": "回复一张图片或动图；未附图时，QQ 会尝试使用发送者头像。",
                "badges": ["回复图片", "发送者头像"],
                "parameters": [],
                "output": "动图 GIF",
                "resource": "shoot",
                "preview": "assets/previews/shoot.gif",
                "poster": "assets/previews/shoot.png",
            },
            {
                "id": "behead",
                "title": "斩击特效",
                "handler": "cmd_behead",
                "command": "杀",
                "invocation": "/杀",
                "input": "回复一张图片或动图；未附图时，QQ 会尝试使用发送者头像。",
                "badges": ["回复图片", "发送者头像"],
                "parameters": [],
                "output": "动图 GIF",
                "resource": "behead",
                "preview": "assets/previews/behead.gif",
                "poster": "assets/previews/behead.png",
            },
            {
                "id": "do",
                "title": "双人互动 A",
                "handler": "cmd_do",
                "command": "操你",
                "invocation": "/操你 @用户",
                "input": "必须 @ 一个目标；目标图片可选，缺少时尝试读取目标 QQ 头像。",
                "badges": ["回复图片", "@ 目标", "QQ 头像"],
                "parameters": [],
                "output": "动图 GIF",
                "resource": "do",
                "preview": "assets/previews/do.gif",
                "poster": "assets/previews/do.png",
            },
            {
                "id": "lash",
                "title": "双人互动 B",
                "handler": "cmd_lash",
                "command": "抽你",
                "invocation": "/抽你 @用户",
                "input": "必须 @ 一个目标；目标图片可选，缺少时尝试读取目标 QQ 头像。",
                "badges": ["回复图片", "@ 目标", "QQ 头像"],
                "parameters": [],
                "output": "动图 GIF",
                "resource": "lash",
                "preview": "assets/previews/lash.gif",
                "poster": "assets/previews/lash.png",
            },
        ],
    },
    {
        "id": "animation",
        "title": "动图处理",
        "description": "回复图片或动图，结果按当前实例的输出方式发送。",
        "commands": [
            {
                "id": "reverse",
                "title": "倒放",
                "handler": "cmd_reverse_l",
                "command": "gif倒放",
                "invocation": "/gif倒放",
                "input": "回复一张动图。",
                "badges": ["回复图片", "动图"],
                "parameters": [],
                "output": "动图 GIF",
            },
            {
                "id": "rebound",
                "title": "正放与倒放循环",
                "handler": "cmd_rebound_l",
                "command": "gif回弹",
                "invocation": "/gif回弹",
                "input": "回复一张动图。",
                "badges": ["回复图片", "动图"],
                "parameters": [],
                "output": "动图 GIF",
            },
            {
                "id": "flip_h",
                "title": "左右翻转",
                "handler": "cmd_flip_h_l",
                "command": "gif左右翻转",
                "invocation": "/gif左右翻转",
                "input": "回复图片或动图。",
                "badges": ["回复图片", "静图/动图"],
                "parameters": [],
                "output": "动图 GIF",
            },
            {
                "id": "flip_v",
                "title": "上下翻转",
                "handler": "cmd_flip_v_l",
                "command": "gif上下翻转",
                "invocation": "/gif上下翻转",
                "input": "回复图片或动图。",
                "badges": ["回复图片", "静图/动图"],
                "parameters": [],
                "output": "动图 GIF",
            },
            {
                "id": "rotate",
                "title": "顺时针旋转",
                "handler": "cmd_rotate_l",
                "command": "gif旋转",
                "invocation": "/gif旋转",
                "input": "回复图片或动图。",
                "badges": ["回复图片", "静图/动图"],
                "parameters": [],
                "output": "动图 GIF",
            },
            {
                "id": "invert",
                "title": "反色",
                "handler": "cmd_invert_d",
                "command": "反色",
                "invocation": "/反色",
                "input": "回复图片或动图。",
                "badges": ["回复图片", "静图/动图"],
                "parameters": [],
                "output": "动图 GIF",
            },
            {
                "id": "speed",
                "title": "变速",
                "handler": "cmd_speed_l1",
                "command": "gif变速",
                "invocation": "/gif变速 1.5",
                "input": "回复图片或动图。",
                "badges": ["回复图片", "参数可选"],
                "parameters": [
                    {
                        "flag": "倍数",
                        "example": "1.5",
                        "description": "大于 0 的播放速度倍数；省略时为 1.0。",
                    }
                ],
                "output": "动图 GIF",
            },
            {
                "id": "makegif",
                "title": "文字套娃",
                "handler": "cmd_make_nested_l",
                "command": "makegif",
                "invocation": "/makegif 要我一直<>吗？",
                "input": "回复一张完整动图；文案中用 <> 或 {} 标出缩小动图的位置。",
                "badges": ["回复图片", "回复动图"],
                "parameters": [
                    {
                        "flag": "文案",
                        "example": "要我一直<>吗？",
                        "description": "可包含空格；< > 或 { } 之一作为内嵌动图占位符。",
                    }
                ],
                "output": "动图 GIF",
            },
        ],
    },
    {
        "id": "video",
        "title": "视频转 GIF",
        "description": "回复视频或直接附带视频文件；页面只复制命令，不执行转换。",
        "commands": [
            {
                "id": "video-default",
                "title": "默认转换",
                "handler": "cmd_video_to_gif_u",
                "command": "转GIF",
                "invocation": "/转GIF",
                "input": "回复视频，或在同一条消息附带视频文件。",
                "badges": ["回复视频", "视频文件"],
                "parameters": [],
                "output": "动图 GIF",
                "requires": ["ffmpeg"],
            },
            {
                "id": "video-clip",
                "title": "截取一段",
                "handler": "cmd_video_to_gif_u",
                "command": "转GIF",
                "invocation": "/转GIF -ss 3 -t 5 -w 320",
                "input": "回复视频；当前实例默认宽度和帧率会作为上限。",
                "badges": ["回复视频", "可选参数"],
                "parameters": [
                    {
                        "flag": "-ss",
                        "example": "3",
                        "description": "起始秒数，允许小数，默认 0。",
                    },
                    {
                        "flag": "-t",
                        "example": "5",
                        "description": "截取长度，按原视频计秒；省略则转换剩余视频。",
                    },
                    {
                        "flag": "-w",
                        "example": "320",
                        "description": "输出宽度上限，不放大小视频，并受最大宽度限制。",
                    },
                ],
                "output": "动图 GIF",
                "requires": ["ffmpeg"],
            },
            {
                "id": "video-transform",
                "title": "变速、倒放和旋转",
                "handler": "cmd_video_to_gif_u",
                "command": "转GIF",
                "invocation": "/转GIF -s 1.5 -r -rot 90",
                "input": "回复视频；参数可组合使用。",
                "badges": ["回复视频", "组合参数"],
                "parameters": [
                    {
                        "flag": "-s",
                        "example": "1.5",
                        "description": "速度倍数，必须大于 0。",
                    },
                    {
                        "flag": "-r",
                        "example": "",
                        "description": "倒放选中片段。",
                    },
                    {
                        "flag": "-rot",
                        "example": "90",
                        "description": "旋转角度，必须为 90 的整数倍。",
                    },
                ],
                "output": "动图 GIF",
                "requires": ["ffmpeg"],
            },
        ],
    },
    {
        "id": "effects",
        "title": "图像特效",
        "description": "按处理器实际读取顺序准备一张或两张图；输出方式由插件齿轮决定。",
        "commands": [
            {
                "id": "mirage",
                "title": "幻影坦克",
                "handler": "cmd_mirage",
                "command": "幻影",
                "invocation": "/幻影",
                "input": "同一消息提供两张图：第一张表图、第二张里图；QQ 也可用 @ 头像补足。",
                "badges": ["两张图片", "表图在前"],
                "parameters": [],
                "output": "静态图",
            },
            {
                "id": "prism",
                "title": "光棱坦克",
                "handler": "cmd_prism",
                "command": "光棱",
                "invocation": "/光棱",
                "input": "同一消息提供两张图：第一张里图、第二张表图；QQ 也可用 @ 头像补足。",
                "badges": ["两张图片", "里图在前"],
                "parameters": [],
                "output": "静态图",
            },
            {
                "id": "raw-tank",
                "title": "原图坦克",
                "handler": "cmd_raw_tank",
                "command": "原图坦克",
                "invocation": "/原图坦克",
                "input": "同一消息提供两张图，分别成为双帧 GIF 的第一帧和第二帧。",
                "badges": ["两张图片", "双帧"],
                "parameters": [],
                "output": "双帧 GIF",
            },
            {
                "id": "pixelate",
                "title": "像素化",
                "handler": "cmd_pixelate",
                "command": "像素化",
                "invocation": "/像素化 -p 70",
                "input": "回复图片；未附图时，QQ 可尝试读取发送者或 @ 头像。",
                "badges": ["回复图片", "参数可选"],
                "parameters": [
                    {
                        "flag": "-p",
                        "example": "70",
                        "description": "0–99 的像素化强度；省略时使用当前实例默认值。",
                    }
                ],
                "output": "静态图",
            },
            {
                "id": "camera",
                "title": "相机镜框",
                "handler": "cmd_camera",
                "command": "相机镜框",
                "invocation": "/相机镜框",
                "input": "回复图片；未附图时，QQ 可尝试读取发送者或 @ 头像。",
                "badges": ["回复图片", "QQ 头像"],
                "parameters": [],
                "output": "静态图",
            },
        ],
    },
]


def _command_catalog() -> list[dict[str, Any]]:
    return [
        command
        for group in CARD_GROUPS
        for command in group["commands"]
    ]


def _safe_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


class GifGuideService:
    """Build the read-only catalog and runtime capability snapshot."""

    FFMPEG_CACHE_SECONDS = 60

    def __init__(
        self,
        config: dict | None,
        resource_dir: str | Path,
        fallback_resource_dir: str | Path | None = None,
    ):
        self.config = config or {}
        self.resource_dir = Path(resource_dir)
        self.fallback_resource_dir = (
            Path(fallback_resource_dir) if fallback_resource_dir else None
        )
        self._ffmpeg_lock = asyncio.Lock()
        self._ffmpeg_cache: tuple[float, dict[str, Any]] | None = None

    def settings_snapshot(self) -> dict[str, Any]:
        send_mode = str(
            self.config.get("send_mode", "发送图片/表情包")
        )
        if send_mode not in {"发送图片/表情包", "作为文件发送"}:
            send_mode = "发送图片/表情包"
        return {
            "send_mode": send_mode,
            "enable_at_avatar": bool(self.config.get("enable_at_avatar", True)),
            "default_width": _safe_int(self.config.get("default_width"), 400),
            "max_width": _safe_int(self.config.get("max_width"), 720),
            "default_fps": _safe_int(self.config.get("default_fps"), 15),
            "max_size_mb": _safe_int(self.config.get("max_size_mb"), 10),
            "max_concurrent_tasks": _safe_int(
                self.config.get("max_concurrent_tasks"), 2
            ),
            "task_timeout_seconds": _safe_int(
                self.config.get("task_timeout_seconds"), 180
            ),
            "default_pixel_p": _safe_int(self.config.get("default_pixel_p"), 50),
            "source": "当前运行实例插件配置；页面只读，设置请使用插件齿轮。",
        }

    def resource_snapshot(self) -> list[dict[str, Any]]:
        resources = []
        for key, spec in RESOURCE_SPECS.items():
            installed_count = self._count_resource(
                self.resource_dir, spec["relative"], spec["kind"]
            )
            fallback_count = (
                self._count_resource(
                    self.fallback_resource_dir, spec["relative"], spec["kind"]
                )
                if self.fallback_resource_dir is not None
                else 0
            )
            source = (
                "installed"
                if installed_count
                else ("fallback" if fallback_count else None)
            )
            resources.append(
                {
                    "key": key,
                    "label": spec["label"],
                    "available": source is not None,
                    "source": source,
                    "frame_count": installed_count or fallback_count,
                    "installed_frame_count": installed_count,
                    "fallback_frame_count": fallback_count,
                    "required": spec["relative"],
                    "install": spec["install"],
                    "install_url": RESOURCE_GUIDE_URL,
                }
            )
        return resources

    @staticmethod
    def _count_resource(root: Path, relative: str, kind: str) -> int:
        target = root / relative
        if kind == "file":
            return 1 if target.is_file() and target.stat().st_size > 0 else 0
        if not target.is_dir():
            return 0
        return sum(
            1
            for path in target.glob("*.png")
            if path.is_file() and path.stat().st_size > 0
        )

    @staticmethod
    def _parse_ffmpeg_version(text: str) -> str | None:
        match = re.search(r"ffmpeg version\s+([^\s]+)", text, re.IGNORECASE)
        return match.group(1) if match else None

    async def _probe_ffmpeg(self) -> dict[str, Any]:
        now = time.monotonic()
        cached = self._ffmpeg_cache
        if cached is not None and now - cached[0] < self.FFMPEG_CACHE_SECONDS:
            return copy.deepcopy(cached[1])

        async with self._ffmpeg_lock:
            now = time.monotonic()
            cached = self._ffmpeg_cache
            if cached is not None and now - cached[0] < self.FFMPEG_CACHE_SECONDS:
                return copy.deepcopy(cached[1])

            executable = shutil.which("ffmpeg")
            snapshot: dict[str, Any] = {
                "available": False,
                "version": None,
                "fps_mode_supported": False,
                "checked_at": datetime.now(timezone.utc)
                .isoformat(timespec="seconds")
                .replace("+00:00", "Z"),
                "reason": "未在 PATH 中找到 ffmpeg。",
                "install_url": FFMPEG_DOWNLOAD_URL,
            }
            if executable:
                try:
                    version_result = await asyncio.to_thread(
                        subprocess.run,
                        [executable, "-hide_banner", "-version"],
                        capture_output=True,
                        text=True,
                        errors="replace",
                        timeout=5,
                        check=False,
                    )
                    version_text = "\n".join(
                        part for part in (
                            version_result.stdout,
                            version_result.stderr,
                        ) if part
                    )
                    help_result = await asyncio.to_thread(
                        subprocess.run,
                        [executable, "-hide_banner", "-h", "full"],
                        capture_output=True,
                        text=True,
                        errors="replace",
                        timeout=8,
                        check=False,
                    )
                    help_text = "\n".join(
                        part for part in (help_result.stdout, help_result.stderr) if part
                    )
                    version = self._parse_ffmpeg_version(version_text)
                    snapshot.update(
                        {
                            "available": version_result.returncode == 0,
                            "version": version,
                            "fps_mode_supported": (
                                version_result.returncode == 0
                                and "-fps_mode" in help_text
                            ),
                            "reason": (
                                "FFmpeg 可执行，并支持插件使用的 -fps_mode。"
                                if version_result.returncode == 0
                                and "-fps_mode" in help_text
                                else "FFmpeg 可执行，但未确认插件所需的 -fps_mode 支持。"
                            ),
                        }
                    )
                except (OSError, subprocess.SubprocessError):
                    snapshot["reason"] = "无法运行 FFmpeg 能力探测。"
            self._ffmpeg_cache = (now, copy.deepcopy(snapshot))
            return snapshot

    async def snapshot(self) -> dict[str, Any]:
        resources = self.resource_snapshot()
        ffmpeg = await self._probe_ffmpeg()
        resource_map = {item["key"]: item for item in resources}
        groups = copy.deepcopy(CARD_GROUPS)
        commands = []
        for group in groups:
            for command in group["commands"]:
                resource_key = command.get("resource")
                requires = command.get("requires", [])
                is_available = True
                missing = []
                if resource_key and not resource_map[resource_key]["available"]:
                    is_available = False
                    missing.append(resource_key)
                if "ffmpeg" in requires and not ffmpeg["available"]:
                    is_available = False
                    missing.append("ffmpeg")
                command["runtime_available"] = is_available
                command["missing"] = missing
                commands.append(command)

        return {
            "plugin_version": "1.4.1",
            "generated_at": datetime.now(timezone.utc)
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z"),
            "settings": self.settings_snapshot(),
            "resources": resources,
            "ffmpeg": ffmpeg,
            "groups": groups,
            "commands": commands,
            "notice": "页面打开只读取状态；不会执行转换、发送消息或读写运行数据。",
        }
