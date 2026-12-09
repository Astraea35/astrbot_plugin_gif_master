from pathlib import Path

from PIL import Image, ImageSequence

from gif_guide import CARD_GROUPS


ROOT = Path(__file__).resolve().parents[1]
VIEW = ROOT / "views" / "gif-guide"
PREVIEWS = VIEW / "assets" / "previews"


def test_metadata_declares_the_plugin_page():
    metadata = (ROOT / "metadata.yaml").read_text(encoding="utf-8")
    assert "views:" in metadata
    assert "name: gif-guide" in metadata
    assert "title: GIF 模板与指令" in metadata
    assert 'version: "1.4.1"' in metadata


def test_interactive_previews_are_small_animated_and_distributable():
    interactive = next(
        group for group in CARD_GROUPS if group["id"] == "interaction"
    )
    for command in interactive["commands"]:
        gif_path = VIEW / command["preview"]
        poster_path = VIEW / command["poster"]
        assert gif_path.is_file()
        assert poster_path.is_file()
        assert gif_path.stat().st_size < 350 * 1024
        assert poster_path.stat().st_size < 80 * 1024
        with Image.open(gif_path) as image:
            assert image.width <= 150
            assert len(list(ImageSequence.Iterator(image))) > 1

    assert (ROOT / "resource_fallbacks" / "LICENSE.txt").is_file()
    assert (VIEW / "assets" / "PREVIEWS-LICENSE.txt").is_file()


def test_page_is_searchable_click_to_play_and_read_only():
    html = (VIEW / "index.html").read_text(encoding="utf-8")
    script = (VIEW / "app.js").read_text(encoding="utf-8")
    assert 'type="search"' in html
    assert "IntersectionObserver" in script
    assert 'apiGet("gif-guide/status")' in script
    assert ".apiPost(" not in script
    assert "不会执行转换" in html
    assert 'command.invocation' in script
    assert "navigator.clipboard" in script
