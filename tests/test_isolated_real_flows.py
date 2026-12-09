import subprocess
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image as PILImage, ImageSequence

from astrbot_plugin_gif_master.main import GifMasterPlugin
from meme.ffmpeg_convert import FfmpegConverter
from meme.templates import TemplateProcessor
from meme.utils import MediaResolver


class Image:
    type = "image"

    def __init__(self, url):
        self.url = str(url)


class Video:
    type = "video"

    def __init__(self, url):
        self.url = str(url)


class At:
    type = "at"

    def __init__(self, qq):
        self.qq = str(qq)


class Event:
    def __init__(
        self,
        text,
        *,
        chain=None,
        quoted_chain=None,
        platform="aiocqhttp",
    ):
        self.platform = platform
        self.text = text
        self.sent = []
        self.message_obj = SimpleNamespace(
            message_chain=list(chain or []),
            message=list(chain or []),
            group_id="900001",
            sender=SimpleNamespace(user_id="900002"),
            raw_message=text,
        )
        self.quoted = (
            SimpleNamespace(message_chain=list(quoted_chain))
            if quoted_chain is not None
            else None
        )

    def get_platform_name(self):
        return self.platform

    def get_message_str(self):
        return self.text

    def plain_result(self, text):
        return text

    def chain_result(self, chain):
        return SimpleNamespace(chain=chain)

    async def send(self, payload):
        self.sent.append(payload)


def make_avatar(path, color):
    image = PILImage.new("RGBA", (128, 128), color)
    image.save(path)


def payload_file(payload):
    chain = getattr(payload, "chain", [])
    assert chain
    component = chain[0]
    value = (
        getattr(component, "file", None)
        or getattr(component, "path", None)
        or getattr(component, "url", None)
    )
    assert value
    if str(value).startswith("file:"):
        value = urllib.parse.unquote(str(value)[5:]).lstrip("\\/")
    return Path(value)


@pytest.mark.asyncio
async def test_reply_context_runs_real_interactive_template(tmp_path):
    source = tmp_path / "synthetic-avatar.png"
    make_avatar(source, (31, 117, 188, 255))
    event = Event("/摸头", quoted_chain=[Image(source)])
    resolver = MediaResolver({"max_size_mb": 2}, None)
    resolver.CLEANUP_DELAY_SECONDS = 60
    processor = TemplateProcessor(str(tmp_path), {}, resolver)
    owner = SimpleNamespace(resolver=resolver, template_proc=processor)

    await GifMasterPlugin.cmd_petpet(owner, event)

    assert len(event.sent) == 1
    output = payload_file(event.sent[0])
    with PILImage.open(output) as image:
        assert image.size == (112, 112)
        assert len(list(ImageSequence.Iterator(image))) == 5


@pytest.mark.asyncio
async def test_interactive_template_reports_missing_at_target(tmp_path):
    event = Event("/操你")
    resolver = MediaResolver({"max_size_mb": 2}, None)
    processor = TemplateProcessor(str(tmp_path), {}, resolver)
    owner = SimpleNamespace(resolver=resolver, template_proc=processor)

    await GifMasterPlugin.cmd_do(owner, event)

    assert len(event.sent) == 1
    assert "需要 @ 一个用户" in event.sent[0]


@pytest.mark.asyncio
async def test_interactive_template_reports_missing_runtime_and_fallback_assets(tmp_path):
    source = tmp_path / "synthetic-avatar.png"
    make_avatar(source, (201, 105, 58, 255))
    event = Event("/摸头", quoted_chain=[Image(source)])
    resolver = MediaResolver({"max_size_mb": 2}, None)
    processor = TemplateProcessor(str(tmp_path), {}, resolver)
    processor.resource_dir = str(tmp_path / "missing-installed")
    processor.fallback_resource_dir = str(tmp_path / "missing-fallback")
    owner = SimpleNamespace(resolver=resolver, template_proc=processor)

    await GifMasterPlugin.cmd_petpet(owner, event)

    assert len(event.sent) == 1
    assert "表情包生成失败" in event.sent[0]


@pytest.mark.asyncio
async def test_video_to_gif_really_converts_synthetic_video(tmp_path):
    source = tmp_path / "synthetic-video.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=64x48:rate=10:duration=1",
            "-c:v",
            "mpeg4",
            "-threads",
            "1",
            str(source),
        ],
        check=True,
        capture_output=True,
        timeout=20,
    )
    event = Event(
        "/转GIF -ss 0 -t 1 -w 48 -s 1.5 -rot 90",
        chain=[Video(source)],
    )
    resolver = MediaResolver(
        {
            "max_size_mb": 4,
            "default_width": 80,
            "max_width": 160,
            "default_fps": 10,
            "task_timeout_seconds": 30,
        },
        None,
    )
    resolver.CLEANUP_DELAY_SECONDS = 60
    converter = FfmpegConverter(
        str(tmp_path),
        {
            "default_width": 80,
            "max_width": 160,
            "default_fps": 10,
        },
        resolver,
    )
    owner = SimpleNamespace(resolver=resolver, ffmpeg_proc=converter)

    await GifMasterPlugin.cmd_video_to_gif_u(owner, event)

    assert len(event.sent) == 1
    output = payload_file(event.sent[0])
    with PILImage.open(output) as image:
        assert image.width <= 48
        assert image.height > image.width
        assert len(list(ImageSequence.Iterator(image))) > 1
