import random
import shutil
import subprocess
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image, ImageSequence

from meme.utils import MediaResolver


@pytest.fixture
def message_event():
    return SimpleNamespace(
        get_platform_name=lambda: "aiocqhttp",
        get_message_str=lambda: "/转gif",
        plain_result=lambda text: text,
        chain_result=lambda chain: SimpleNamespace(chain=chain),
        message_obj=SimpleNamespace(
            group_id="12345",
            sender=SimpleNamespace(user_id="67890"),
        ),
        send=AsyncMock(),
    )


@pytest.fixture
def resolver():
    result = MediaResolver({"max_size_mb": 1, "default_fps": 24}, None)
    result.CLEANUP_DELAY_SECONDS = 0.01
    return result


@pytest.fixture
def video_factory(tmp_path):
    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg is not available")

    def make(rate="10", duration=1, size="64x48", name="source.mp4"):
        path = tmp_path / name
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
                f"testsrc2=size={size}:rate={rate}:duration={duration}",
                "-c:v",
                "mpeg4",
                "-threads",
                "1",
                str(path),
            ],
            check=True,
            capture_output=True,
            timeout=15,
        )
        return path

    return make


@pytest.fixture
def gif_factory(tmp_path):
    def make(
        durations=(40, 180, 70, 90), size=(128, 128), noise=False, name="source.gif"
    ):
        generator = random.Random(20261108)
        frames = []
        for index in range(len(durations)):
            if noise:
                frame = Image.frombytes(
                    "RGB", size, generator.randbytes(size[0] * size[1] * 3)
                )
            else:
                frame = Image.new(
                    "RGB",
                    size,
                    (
                        (index * 83 + 40) % 256,
                        (index * 51 + 60) % 256,
                        (index * 37 + 90) % 256,
                    ),
                )
            frames.append(frame)
        path = tmp_path / name
        frames[0].save(
            path,
            save_all=True,
            append_images=frames[1:],
            duration=list(durations),
            loop=3,
            disposal=2,
        )
        return path

    return make


def gif_info(path):
    with Image.open(path) as image:
        size = image.size
        loop = image.info.get("loop")
        durations = [
            frame.info.get("duration", 0) for frame in ImageSequence.Iterator(image)
        ]
    return size, durations, loop
