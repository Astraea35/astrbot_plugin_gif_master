import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from astrbot.api.message_components import File, Image, Reply

spec = importlib.util.spec_from_file_location(
    "gif_media_test", Path(__file__).resolve().parents[1] / "meme/utils.py",
)
utils = importlib.util.module_from_spec(spec)
spec.loader.exec_module(utils)


@pytest.mark.asyncio
async def test_telegram_quoted_images_are_resolved_without_qq_requests(tmp_path):
    path = tmp_path / "image.png"
    path.write_bytes(b"image")
    image = Image.fromFileSystem(str(path))
    event = SimpleNamespace(
        get_platform_name=lambda: "telegram",
        message_obj=SimpleNamespace(
            message=[Reply(id="1", chain=[image])],
            raw_message={"sender_id": "922978817"},
        ),
    )
    resolver = utils.MediaResolver({}, None)
    assert await resolver.get_media_url(event)
    urls = await resolver.get_media_urls(event, count=2, include_at=True)
    assert len(urls) == 1
    assert not any("qlogo" in url for url in urls)


@pytest.mark.asyncio
async def test_file_mode_uses_the_telegram_platform(tmp_path):
    path = tmp_path / "result.gif"
    path.write_bytes(b"gif")
    event = SimpleNamespace(
        get_platform_name=lambda: "telegram",
        chain_result=lambda chain: SimpleNamespace(chain=chain),
        send=AsyncMock(),
    )
    await utils.MediaResolver({"send_mode": "作为文件发送"}, None).respond_result(event, str(path))
    assert isinstance(event.send.await_args.args[0].chain[0], File)
