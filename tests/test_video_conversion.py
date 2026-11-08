from pathlib import Path
from unittest.mock import AsyncMock, Mock
import subprocess

import pytest
from PIL import Image

from conftest import gif_info
from meme.ffmpeg_convert import FfmpegConverter


@pytest.fixture
def conversion(tmp_path, resolver, message_event):
    async def download(_url, target, _event):
        Path(target).write_bytes(b"video")

    def encode(_source, target, **_kwargs):
        Path(target).write_bytes(b"GIF89a")

    resolver.get_media_url = AsyncMock(return_value="video.mp4")
    resolver.download_media = AsyncMock(side_effect=download)
    resolver.respond_result = AsyncMock()
    resolver.convert_to_gif = Mock(side_effect=encode)
    converter = FfmpegConverter(
        str(tmp_path), {"default_width": 640, "default_fps": 24}, resolver
    )
    return converter, resolver, message_event


@pytest.mark.asyncio
async def test_conversion_uses_the_shared_encoder_and_result_sender(conversion):
    converter, resolver, event = conversion
    await converter.handle_conversion(event, "")
    resolver.convert_to_gif.assert_called_once()
    assert resolver.convert_to_gif.call_args.kwargs == {
        "width": 640,
        "fps": 24,
        "speed": 1.0,
        "reverse": False,
        "rotation": 0,
        "start": 0.0,
        "duration": None,
    }
    resolver.respond_result.assert_awaited_once()
    event.send.assert_not_awaited()
    assert not list(Path(converter.temp_dir).glob("vid_*"))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "arguments,reverse,rotation",
    [
        ("-rot 90", False, 90),
        ("-r -rot 90", True, 90),
        ("-rot -90", False, 270),
    ],
)
async def test_rotation_and_reverse_are_independent(
    conversion, arguments, reverse, rotation
):
    converter, resolver, event = conversion
    await converter.handle_conversion(event, arguments)
    assert resolver.convert_to_gif.call_args.kwargs["reverse"] is reverse
    assert resolver.convert_to_gif.call_args.kwargs["rotation"] == rotation


@pytest.mark.asyncio
async def test_clip_options_reach_the_encoder(conversion):
    converter, resolver, event = conversion
    await converter.handle_conversion(event, "-ss 3 -t 5.5 -w 320 -s 1.5")
    options = resolver.convert_to_gif.call_args.kwargs
    assert (
        options["start"],
        options["duration"],
        options["width"],
        options["speed"],
    ) == (3, 5.5, 320, 1.5)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "arguments",
    [
        "-rot 45",
        "-ss -1",
        "-t 0",
        "-t nan",
        "-s 0",
        "-s inf",
        "-w 0",
        "-ss",
        "-unknown 5",
        "-s invalid",
        "-t -1",
        "-w invalid",
    ],
)
async def test_bad_options_are_rejected_before_media_download(conversion, arguments):
    converter, resolver, event = conversion
    await converter.handle_conversion(event, arguments)
    resolver.download_media.assert_not_awaited()
    resolver.convert_to_gif.assert_not_called()
    assert "参数有误" in event.send.await_args.args[0]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error", [TimeoutError(), RuntimeError("WebSocket API call timeout")]
)
async def test_send_timeout_is_distinguished_and_not_retried(conversion, error):
    converter, resolver, event = conversion
    resolver.respond_result.side_effect = error
    await converter.handle_conversion(event, "")
    resolver.respond_result.assert_awaited_once()
    assert "GIF 已生成" in event.send.await_args.args[0]
    assert "发送超时" in event.send.await_args.args[0]
    assert not list(Path(converter.temp_dir).iterdir())


@pytest.mark.asyncio
async def test_encoding_error_removes_partial_video_and_gif(conversion):
    converter, resolver, event = conversion

    def fail(_source, target, **_kwargs):
        Path(target).write_bytes(b"partial")
        raise RuntimeError("FFmpeg failed")

    resolver.convert_to_gif.side_effect = fail
    await converter.handle_conversion(event, "")
    resolver.respond_result.assert_not_awaited()
    assert "视频转 GIF 失败" in event.send.await_args.args[0]
    assert not list(Path(converter.temp_dir).iterdir())


@pytest.mark.parametrize(
    "source_rate,duration,expected_frames",
    [("10", 1, 10), ("60", 1, 24), ("15/2", 2, 15)],
)
def test_ffmpeg_caps_frame_rate_without_upsampling(
    tmp_path, resolver, video_factory, source_rate, duration, expected_frames
):
    source = video_factory(rate=source_rate, duration=duration)
    result = tmp_path / "result.gif"
    resolver.convert_to_gif(source, result, width=64, fps=24)
    size, durations, _loop = gif_info(result)
    assert len(durations) == expected_frames
    assert sum(durations) / 1000 == pytest.approx(duration, abs=0.1)
    assert size == (64, 48)


@pytest.mark.parametrize("width,expected_size", [(400, (64, 48)), (32, (32, 24))])
def test_ffmpeg_width_is_a_cap_without_upscaling(
    tmp_path, resolver, video_factory, width, expected_size
):
    result = tmp_path / "result.gif"
    resolver.convert_to_gif(video_factory(), result, width=width, fps=24)
    assert gif_info(result)[0] == expected_size


def test_ffmpeg_rotation_precedes_output_width_cap(tmp_path, resolver, video_factory):
    result = tmp_path / "result.gif"
    resolver.convert_to_gif(video_factory(), result, width=400, fps=24, rotation=90)
    assert gif_info(result)[0] == (48, 64)


@pytest.mark.parametrize(
    "rate,speed,expected_frames,expected_duration",
    [("10", 0.5, 10, 2), ("10", 2, 10, 0.5), ("60", 2, 12, 0.5)],
)
def test_speed_changes_duration_without_exceeding_frame_rate_cap(
    tmp_path, resolver, video_factory, rate, speed, expected_frames, expected_duration
):
    result = tmp_path / "result.gif"
    resolver.convert_to_gif(
        video_factory(rate=rate), result, width=64, fps=24, speed=speed
    )
    durations = gif_info(result)[1]
    assert len(durations) == expected_frames
    assert sum(durations) / 1000 == pytest.approx(expected_duration, abs=0.1)


def test_ffmpeg_clip_length_is_measured_before_speed_change(
    tmp_path, resolver, video_factory
):
    result = tmp_path / "result.gif"
    resolver.convert_to_gif(
        video_factory(duration=2),
        result,
        width=64,
        fps=24,
        start=0.5,
        duration=0.8,
        speed=2,
    )
    durations = gif_info(result)[1]
    assert len(durations) == 8
    assert sum(durations) / 1000 == pytest.approx(0.4, abs=0.05)


def test_ffmpeg_clip_start_selects_the_requested_content(
    tmp_path, resolver, video_factory
):
    source = tmp_path / "colors.mp4"
    command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    for color in ("red", "green", "blue"):
        command.extend(["-f", "lavfi", "-i", f"color=c={color}:s=64x48:r=10:d=1"])
    command.extend(
        [
            "-filter_complex",
            "[0:v][1:v][2:v]concat=n=3:v=1:a=0",
            "-c:v",
            "mpeg4",
            "-threads",
            "1",
            str(source),
        ]
    )
    subprocess.run(command, check=True, capture_output=True, timeout=15)
    result = tmp_path / "selected.gif"
    resolver.convert_to_gif(source, result, width=64, fps=24, start=1.2, duration=0.5)
    with Image.open(result) as image:
        red, green, blue = image.convert("RGB").getpixel((20, 20))
    assert green > 70 and green > red * 2 and green > blue * 2
    assert sum(gif_info(result)[1]) == pytest.approx(500, abs=50)


def test_clip_beyond_the_end_does_not_send_an_empty_gif(
    tmp_path, resolver, video_factory
):
    result = tmp_path / "empty.gif"
    with pytest.raises(RuntimeError):
        resolver.convert_to_gif(video_factory(), result, width=64, fps=24, start=10)
    assert not result.exists()
