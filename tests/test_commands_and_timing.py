import asyncio
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from astrbot_plugin_gif_master.main import GifMasterPlugin
from conftest import gif_info
from meme.magic import MagicProcessor
from meme.nested import NestedProcessor
from meme.patina import PatinaProcessor
from meme.symmetry import SymmetryProcessor
from meme.templates import TemplateProcessor


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["cmd_rotate_l", "cmd_rotate_u"])
async def test_rotation_commands_use_the_existing_magic_handler(
    method, resolver, message_event
):
    handler = AsyncMock()
    owner = SimpleNamespace(
        resolver=resolver, magic_proc=SimpleNamespace(handle_magic=handler)
    )
    await getattr(GifMasterPlugin, method)(owner, message_event)
    handler.assert_awaited_once_with(message_event, "rotate")


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["cmd_video_to_gif_l", "cmd_video_to_gif_u"])
async def test_video_command_keeps_all_options_from_the_message(
    method, resolver, message_event
):
    text = "-ss 3 -t 5 -w 320 -rot 90"
    message_event.get_message_str = lambda: "/转gif " + text
    handler = AsyncMock()
    owner = SimpleNamespace(
        resolver=resolver, ffmpeg_proc=SimpleNamespace(handle_conversion=handler)
    )
    await getattr(GifMasterPlugin, method)(owner, message_event, args="-ss")
    handler.assert_awaited_once_with(message_event, text)


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["cmd_make_nested_l", "cmd_make_nested_u"])
async def test_nested_command_keeps_spaces_in_the_caption(
    method, resolver, message_event
):
    text = "left side <> right side"
    message_event.get_message_str = lambda: f"/makegif {text}"
    handler = AsyncMock()
    owner = SimpleNamespace(
        resolver=resolver, nested_proc=SimpleNamespace(handle_nested=handler)
    )
    await getattr(GifMasterPlugin, method)(owner, message_event, text="left")
    handler.assert_awaited_once_with(message_event, text)


def test_nested_gif_preserves_each_frame_duration_and_loop(
    tmp_path, resolver, gif_factory
):
    source = gif_factory()
    output = tmp_path / "nested.gif"
    NestedProcessor(str(tmp_path), {}, resolver)._process_nested(
        str(source), str(output), "left <> right"
    )
    assert gif_info(output)[1:] == gif_info(source)[1:]


def test_magic_rotation_changes_geometry_without_changing_timing(
    tmp_path, resolver, gif_factory
):
    source = gif_factory(size=(80, 40))
    output = tmp_path / "rotated.gif"
    MagicProcessor(str(tmp_path), {}, resolver)._process_pipeline(
        str(source), str(output), "rotate", 1.0
    )
    assert gif_info(output)[0] == (40, 80)
    assert gif_info(output)[1:] == gif_info(source)[1:]


@pytest.mark.asyncio
@pytest.mark.parametrize("speed", [0, -1, float("nan"), float("inf")])
async def test_invalid_gif_speed_is_rejected_before_downloading(
    speed, tmp_path, resolver, message_event
):
    resolver.get_media_url = AsyncMock()
    await MagicProcessor(str(tmp_path), {}, resolver).handle_magic(
        message_event, "speed", speed
    )
    resolver.get_media_url.assert_not_awaited()
    assert "速度倍数" in message_event.send.await_args.args[0]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "processor_type,entry,args,renderer,output_index",
    [
        (MagicProcessor, "handle_magic", ("reverse",), "_process_pipeline", 1),
        (SymmetryProcessor, "handle_symmetry", ("left",), "_process_symmetry", 1),
        (NestedProcessor, "handle_nested", ("caption <> text",), "_process_nested", 1),
        (TemplateProcessor, "handle_template", ("petpet",), "_render_template", 2),
    ],
)
async def test_cancelled_image_work_cleans_outputs_after_the_worker_finishes(
    tmp_path,
    resolver,
    message_event,
    processor_type,
    entry,
    args,
    renderer,
    output_index,
):
    started = threading.Event()
    finish = threading.Event()
    resolver.get_media_url = AsyncMock(return_value="original")

    async def download(_url, target, _event):
        Path(target).write_bytes(b"input")

    resolver.download_media = AsyncMock(side_effect=download)
    resolver.respond_result = AsyncMock()
    processor = processor_type(str(tmp_path), {}, resolver)

    def blocking(*arguments):
        Path(arguments[output_index]).write_bytes(b"GIF89a")
        started.set()
        finish.wait(2)

    setattr(processor, renderer, blocking)
    task = asyncio.create_task(getattr(processor, entry)(message_event, *args))
    try:
        assert await asyncio.to_thread(started.wait, 1)
        task.cancel()
        await asyncio.sleep(0.02)
        assert not task.done()
    finally:
        finish.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    resolver.respond_result.assert_not_awaited()
    assert not list(tmp_path.iterdir())


@pytest.mark.asyncio
async def test_failed_worker_removes_its_partial_output(tmp_path, resolver):
    output = tmp_path / "partial.gif"

    def fail():
        output.write_bytes(b"partial")
        raise RuntimeError("render failed")

    with pytest.raises(RuntimeError, match="render failed"):
        await resolver.run_processing(fail, cleanup_on_failure=(output,))
    assert not output.exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel", [False, True])
async def test_multi_image_failure_or_cancel_cleans_every_download(
    tmp_path, resolver, message_event, cancel
):
    resolver.get_media_urls = AsyncMock(return_value=["first", "second"])
    reached_second = asyncio.Event()
    downloads = 0

    async def download(_url, target, _event):
        nonlocal downloads
        downloads += 1
        Path(target).write_bytes(b"partial")
        if downloads == 2:
            reached_second.set()
            if cancel:
                await asyncio.sleep(1)
            else:
                raise RuntimeError("second download failed")

    resolver.download_media = AsyncMock(side_effect=download)
    processor = PatinaProcessor(str(tmp_path), {}, resolver)
    task = asyncio.create_task(processor._download_inputs(message_event, 2))
    await reached_second.wait()
    if cancel:
        task.cancel()
    with pytest.raises(asyncio.CancelledError if cancel else RuntimeError):
        await task
    assert not list(tmp_path.iterdir())
