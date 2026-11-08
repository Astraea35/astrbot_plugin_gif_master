import asyncio
import base64
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from aiohttp import web

from conftest import gif_info
from meme.utils import MediaResolver, queued_command


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["path", "uri", "base64"])
async def test_input_limit_accepts_exact_budget_and_rejects_overflow(
    tmp_path, resolver, message_event, kind
):
    source = tmp_path / "source.bin"
    target = tmp_path / "target.bin"
    for size in (resolver.max_input_bytes, resolver.max_input_bytes + 1):
        data = b"x" * size
        source.write_bytes(data)
        url = (
            str(source)
            if kind == "path"
            else source.as_uri()
            if kind == "uri"
            else "base64://" + base64.b64encode(data).decode()
        )
        if size == resolver.max_input_bytes:
            await resolver.download_media(url, str(target), message_event)
            assert target.read_bytes() == data
            target.unlink()
        else:
            with pytest.raises(ValueError, match="输入文件超过"):
                await resolver.download_media(url, str(target), message_event)
            assert not target.exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("advertise_length", [True, False])
async def test_http_limit_catches_both_headers_and_streamed_overflow(
    tmp_path, resolver, message_event, advertise_length
):
    data = b"x" * (resolver.max_input_bytes + 1)

    async def serve(request):
        if advertise_length:
            return web.Response(body=data)
        response = web.StreamResponse()
        await response.prepare(request)
        await response.write(data)
        await response.write_eof()
        return response

    app = web.Application()
    app.router.add_get("/media", serve)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = runner.addresses[0][1]
    target = tmp_path / "download.bin"
    try:
        with pytest.raises(ValueError, match="输入文件超过"):
            await resolver.download_media(
                f"http://127.0.0.1:{port}/media", str(target), message_event
            )
        assert not target.exists()
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_http_timeout_removes_partial_file(tmp_path, resolver, message_event):
    release = asyncio.Event()

    async def serve(request):
        response = web.StreamResponse()
        await response.prepare(request)
        await response.write(b"partial")
        await release.wait()
        return response

    app = web.Application()
    app.router.add_get("/media", serve)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    resolver.task_timeout_seconds = 0.03
    target = tmp_path / "partial.bin"
    try:
        with pytest.raises(TimeoutError):
            await resolver.download_media(
                f"http://127.0.0.1:{runner.addresses[0][1]}/media",
                str(target),
                message_event,
            )
        assert not target.exists()
    finally:
        release.set()
        await runner.cleanup()


@pytest.mark.asyncio
async def test_qq_resolution_does_not_hide_an_input_size_error(
    tmp_path, resolver, message_event
):
    source = tmp_path / "too-large.bin"
    with source.open("wb") as output:
        output.truncate(resolver.max_input_bytes + 1)
    api = AsyncMock(return_value={"file": str(source)})
    message_event.bot = SimpleNamespace(api=SimpleNamespace(call_action=api))
    with pytest.raises(ValueError, match="输入文件超过"):
        await resolver.download_media(
            "qq-file-id", str(tmp_path / "result"), message_event
        )
    api.assert_awaited_once()


@pytest.mark.asyncio
async def test_qq_resolution_cycle_is_bounded(tmp_path, resolver, message_event):
    api = AsyncMock(side_effect=[{"file": "second-id"}, {"file": "first-id"}])
    message_event.bot = SimpleNamespace(api=SimpleNamespace(call_action=api))
    with pytest.raises(ValueError, match="循环"):
        await resolver.download_media(
            "first-id", str(tmp_path / "result"), message_event
        )
    assert api.await_count == 2


@pytest.mark.asyncio
async def test_shared_container_paths_use_the_same_input_limit(
    tmp_path, resolver, message_event
):
    resolver.config.update(
        napcat_media_container_path="/app/napcat", napcat_media_share_path=str(tmp_path)
    )
    source = tmp_path / "media.bin"
    with source.open("wb") as output:
        output.truncate(resolver.max_input_bytes + 1)
    for url in ("/app/napcat/media.bin", "file:///app/napcat/media.bin"):
        with pytest.raises(ValueError, match="输入文件超过"):
            await resolver.download_media(
                url, str(tmp_path / "target.bin"), message_event
            )
    assert not (tmp_path / "target.bin").exists()


@pytest.mark.asyncio
async def test_long_qq_file_ids_are_not_treated_as_filesystem_errors(
    tmp_path, resolver, message_event
):
    source = tmp_path / "source.bin"
    source.write_bytes(b"media")
    api = AsyncMock(return_value={"file": str(source)})
    message_event.bot = SimpleNamespace(api=SimpleNamespace(call_action=api))
    target = tmp_path / "target.bin"
    await resolver.download_media("x" * 600, str(target), message_event)
    assert target.read_bytes() == b"media"
    api.assert_awaited_once()


@pytest.mark.asyncio
async def test_telegram_animation_conversion_retains_its_low_frame_rate(
    tmp_path, resolver, message_event, video_factory
):
    source = video_factory(rate="15/2", duration=2)
    target = tmp_path / "animation.img"
    message_event.get_platform_name = lambda: "telegram"
    await resolver.download_media(str(source), str(target), message_event)
    assert len(gif_info(target)[1]) == 15


@pytest.mark.asyncio
async def test_local_copy_failure_removes_partial_output(
    tmp_path, resolver, message_event, monkeypatch
):
    source = tmp_path / "source.bin"
    source.write_bytes(b"source")
    target = tmp_path / "target.bin"

    def fail_copy(_source, output):
        Path(output).write_bytes(b"partial")
        raise OSError("copy interrupted")

    monkeypatch.setattr(resolver, "_copy_media", fail_copy)
    with pytest.raises(OSError, match="interrupted"):
        await resolver.download_media(str(source), str(target), message_event)
    assert not target.exists()


@pytest.mark.asyncio
async def test_shared_gif_budget_applies_before_any_image_send(
    tmp_path, resolver, message_event
):
    source = tmp_path / "result.gif"
    source.write_bytes(b"large" * 20)
    resolver.MAX_GIF_BYTES = 50

    def compress(_source, output):
        Path(output).write_bytes(b"GIF89a")

    resolver._compress_gif = Mock(side_effect=compress)
    await resolver.respond_result(message_event, str(source))
    resolver._compress_gif.assert_called_once()
    compressed = resolver._compress_gif.call_args.args[1]
    component = message_event.send.await_args.args[0].chain[0]
    assert compressed.name in component.file
    assert compressed.stat().st_size <= resolver.MAX_GIF_BYTES
    await asyncio.sleep(0.03)
    assert not source.exists()
    assert not compressed.exists()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "platform,mode",
    [
        ("telegram", "发送图片/表情包"),
        ("telegram", "作为文件发送"),
        ("aiocqhttp", "作为文件发送"),
    ],
)
async def test_other_platforms_and_file_mode_keep_the_original(
    tmp_path, resolver, message_event, platform, mode
):
    source = tmp_path / "original.gif"
    source.write_bytes(b"large" * 20)
    resolver.MAX_GIF_BYTES = 50
    resolver.config["send_mode"] = mode
    message_event.get_platform_name = lambda: platform
    message_event.bot = SimpleNamespace(api=SimpleNamespace(call_action=AsyncMock()))
    resolver._compress_gif = Mock(side_effect=AssertionError("must not compress"))
    await resolver.respond_result(message_event, str(source))
    resolver._compress_gif.assert_not_called()


@pytest.mark.asyncio
async def test_failed_compression_is_not_sent_and_outputs_are_cleaned(
    tmp_path, resolver, message_event
):
    source = tmp_path / "result.gif"
    source.write_bytes(b"large" * 20)
    resolver.MAX_GIF_BYTES = 50

    def fail(_source, output):
        Path(output).write_bytes(b"partial")
        raise RuntimeError("cannot fit GIF")

    resolver._compress_gif = Mock(side_effect=fail)
    with pytest.raises(RuntimeError, match="cannot fit"):
        await resolver.respond_result(message_event, str(source))
    message_event.send.assert_not_awaited()
    await asyncio.sleep(0.03)
    assert not list(tmp_path.iterdir())


@pytest.mark.asyncio
async def test_media_send_timeout_only_adds_a_notice_without_retry(
    tmp_path, resolver, message_event
):
    source = tmp_path / "result.gif"
    source.write_bytes(b"GIF89a")
    message_event.send.side_effect = [RuntimeError("WebSocket API call timeout"), None]
    await resolver.respond_result(message_event, str(source))
    assert message_event.send.await_count == 2
    first, second = message_event.send.await_args_list
    assert hasattr(first.args[0], "chain")
    assert "无法确认" in second.args[0]
    assert "重复发送" in second.args[0]


def test_ffmpeg_timeout_cleans_partial_output(tmp_path, resolver, monkeypatch):
    output = tmp_path / "result.gif"

    def timeout(command, **kwargs):
        assert kwargs["timeout"] == resolver.task_timeout_seconds
        output.write_bytes(b"partial")
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(TimeoutError, match="FFmpeg 转换超时"):
        resolver.convert_to_gif("input.mp4", output, width=320, fps=15)
    assert not output.exists()


@pytest.mark.asyncio
async def test_queue_enforces_global_concurrency_and_notifies_waiters(message_event):
    resolver = MediaResolver({"max_concurrent_tasks": 2}, None)
    owner = SimpleNamespace(resolver=resolver)
    running = peak = completed = 0

    @queued_command
    async def work(self, event):
        nonlocal running, peak, completed
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.02)
        completed += 1
        running -= 1

    await asyncio.gather(*(work(owner, message_event) for _ in range(5)))
    assert peak == 2
    assert completed == 5
    assert any("排队" in call.args[0] for call in message_event.send.await_args_list)


@pytest.mark.asyncio
async def test_queue_wait_does_not_consume_processing_timeout(message_event):
    resolver = MediaResolver({"max_concurrent_tasks": 1}, None)
    resolver.task_timeout_seconds = 0.2
    owner = SimpleNamespace(resolver=resolver)
    completed = []

    @queued_command
    async def work(self, event):
        completed.append(True)

    await resolver.processing_slots.acquire()
    task = asyncio.create_task(work(owner, message_event))
    try:
        await asyncio.sleep(0.3)
        assert not task.done()
        assert not completed
    finally:
        resolver.processing_slots.release()
    await task
    assert len(completed) == 1
    assert not any(
        "超时" in call.args[0] for call in message_event.send.await_args_list
    )


@pytest.mark.asyncio
async def test_command_timeout_cancels_async_work_and_releases_slot(
    resolver, message_event
):
    resolver.task_timeout_seconds = 0.02
    owner = SimpleNamespace(resolver=resolver)
    cancelled = asyncio.Event()

    @queued_command
    async def work(self, event):
        try:
            await asyncio.sleep(1)
        finally:
            cancelled.set()

    await work(owner, message_event)
    assert cancelled.is_set()
    assert "超时" in message_event.send.await_args.args[0]
    assert not resolver.processing_slots.locked()


@pytest.mark.asyncio
async def test_cancelled_worker_finishes_before_releasing_queue_slot(message_event):
    resolver = MediaResolver({"max_concurrent_tasks": 1}, None)
    owner = SimpleNamespace(resolver=resolver)
    started = threading.Event()
    finish = threading.Event()

    def blocking():
        started.set()
        finish.wait(2)

    @queued_command
    async def work(self, event):
        await self.resolver.run_processing(blocking)

    task = asyncio.create_task(work(owner, message_event))
    try:
        assert await asyncio.to_thread(started.wait, 1)
        task.cancel()
        await asyncio.sleep(0.02)
        assert not task.done()
        assert resolver.processing_slots.locked()
    finally:
        finish.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not resolver.processing_slots.locked()


@pytest.mark.asyncio
async def test_global_timeout_during_media_send_warns_of_uncertain_delivery(
    tmp_path, resolver, message_event
):
    source = tmp_path / "result.gif"
    source.write_bytes(b"GIF89a")
    resolver.task_timeout_seconds = 0.02
    owner = SimpleNamespace(resolver=resolver)

    async def send(message):
        if hasattr(message, "chain"):
            await asyncio.sleep(1)

    message_event.send.side_effect = send

    @queued_command
    async def work(self, event):
        await self.resolver.respond_result(event, str(source))

    await work(owner, message_event)
    assert message_event.send.await_count == 2
    assert "无法确认" in message_event.send.await_args.args[0]


def test_real_gif_compression_keeps_variable_frame_timing(
    resolver, gif_factory, tmp_path, video_factory
):
    source = gif_factory(durations=(10, 180, 70, 390), noise=True)
    output = tmp_path / "compressed.gif"
    resolver.MAX_GIF_BYTES = 25000
    assert source.stat().st_size > resolver.MAX_GIF_BYTES
    resolver._compress_gif(source, output)
    assert output.stat().st_size <= resolver.MAX_GIF_BYTES
    assert gif_info(output)[1:] == gif_info(source)[1:]


def test_real_large_gif_is_reencoded_within_budget(
    resolver, gif_factory, tmp_path, video_factory
):
    source = gif_factory(durations=(40,) * 20, size=(192, 128), noise=True)
    output = tmp_path / "compressed.gif"
    resolver.MAX_GIF_BYTES = 50000
    resolver._compress_gif(source, output)
    assert output.stat().st_size <= resolver.MAX_GIF_BYTES
    assert sum(gif_info(output)[1]) == pytest.approx(sum(gif_info(source)[1]), abs=100)
