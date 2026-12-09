"""Generate the CC0 release fallback frames and GIF guide previews.

The runtime plugin directory ``resource/`` is intentionally never modified by
this script. Installed template frames always win at runtime; generated frames
live in the separate ``resource_fallbacks/`` directory.
"""

from __future__ import annotations

import math
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageSequence


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FALLBACK = ROOT / "resource_fallbacks"
PREVIEWS = ROOT / "views" / "gif-guide" / "assets" / "previews"


def rgba(hex_color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    value = hex_color.lstrip("#")
    return tuple(int(value[index:index + 2], 16) for index in (0, 2, 4)) + (alpha,)


def star(draw: ImageDraw.ImageDraw, x: float, y: float, radius: float, color, rotation=0.0):
    points = []
    for index in range(8):
        angle = rotation + index * math.pi / 4
        length = radius if index % 2 == 0 else radius * 0.38
        points.append((x + math.cos(angle) * length, y + math.sin(angle) * length))
    draw.polygon(points, fill=color)


def rounded_polygon(draw, points, fill, outline, width):
    draw.line(points + [points[0]], fill=outline, width=width, joint="curve")
    draw.polygon(points, fill=fill)


def generate_petpet_hand():
    sheet = Image.new("RGBA", (560, 112), (0, 0, 0, 0))
    taps = (0, 5, 11, 5, 0)
    for frame_index, tap in enumerate(taps):
        frame = Image.new("RGBA", (112, 112), (0, 0, 0, 0))
        draw = ImageDraw.Draw(frame)
        x = frame_index * 112
        draw.ellipse(
            (x + 4, 28 + tap, x + 86, 108 + tap),
            fill=rgba("#f7ddcf", 242),
            outline=rgba("#8c584b", 220),
            width=3,
        )
        rounded_polygon(
            draw,
            [
                (x + 40, 46 + tap),
                (x + 101, 53 + tap),
                (x + 107, 65 + tap),
                (x + 43, 78 + tap),
            ],
            rgba("#f7ddcf", 242),
            rgba("#8c584b", 220),
            3,
        )
        rounded_polygon(
            draw,
            [
                (x + 20, 66 + tap),
                (x + 57, 58 + tap),
                (x + 62, 82 + tap),
                (x + 27, 94 + tap),
            ],
            rgba("#f7ddcf", 242),
            rgba("#8c584b", 220),
            3,
        )
        draw.arc(
            (x + 45, 51 + tap, x + 102, 79 + tap),
            190,
            345,
            fill=rgba("#fff5ef", 220),
            width=3,
        )
        sheet.alpha_composite(frame, (x, 0))

    target = FALLBACK / "petpet_hand.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(target, "PNG", optimize=True)


def generate_sequence_frames(name, sizes, frame_count, render):
    destination = FALLBACK / f"{name}_frames"
    destination.mkdir(parents=True, exist_ok=True)
    for path in destination.glob("*.png"):
        path.unlink()
    width, height = sizes
    for index in range(frame_count):
        frame = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(frame)
        render(draw, index, frame_count, width, height)
        frame.save(destination / f"{index:02d}.png", "PNG", optimize=True)


def generate_shoot(draw, index, frame_count, width, height):
    progress = index / (frame_count - 1)
    x = width * (0.48 + 0.08 * math.sin(progress * math.pi * 2))
    y = height * (0.76 - progress * 0.62)
    for trail in range(8):
        ty = min(height - 5, y + 10 + trail * 7)
        alpha = max(15, 120 - trail * 13)
        draw.line(
            [(x - 3, ty), (x + 3, ty - 7)],
            fill=rgba("#f0a43b", alpha),
            width=max(1, 5 - trail // 2),
        )
    draw.ellipse((x - 10, y - 10, x + 10, y + 10), fill=rgba("#fff8dd", 238))
    star(draw, x, y, 18 + 5 * math.sin(progress * math.pi), rgba("#ffd45b", 238))
    for spark in range(5):
        angle = progress * 7 + spark * math.tau / 5
        sx = x + math.cos(angle) * (28 + progress * 16)
        sy = y + math.sin(angle) * (19 + progress * 12)
        star(draw, sx, sy, 4, rgba("#ffffff", 190), angle)


def generate_behead(draw, index, frame_count, width, height):
    progress = index / (frame_count - 1)
    center_x = width * 0.39
    center_y = height * 0.7
    sweep = -110 + progress * 250
    for offset, alpha in ((18, 45), (7, 100), (0, 230)):
        radius = 92 + offset
        start = sweep - 23 - offset
        end = sweep + 23 + offset
        draw.arc(
            (
                center_x - radius,
                center_y - radius,
                center_x + radius,
                center_y + radius,
            ),
            start,
            end,
            fill=rgba("#e8f6ff", alpha),
            width=max(2, 8 - offset // 5),
        )
    pulse = math.sin(progress * math.pi)
    star(
        draw,
        center_x + math.cos(math.radians(sweep)) * 91,
        center_y + math.sin(math.radians(sweep)) * 91,
        18 + pulse * 8,
        rgba("#ffd88a", 225),
        progress * 2,
    )
    for spark in range(7):
        angle = spark * math.tau / 7 + progress
        radius = 35 + 30 * progress + spark * 2
        star(
            draw,
            center_x + math.cos(angle) * radius,
            center_y + math.sin(angle) * radius * 0.7,
            3.5,
            rgba("#ffffff", int(80 + 110 * (1 - progress))),
            angle,
        )


def generate_do(draw, index, frame_count, width, height):
    progress = index / max(1, frame_count - 1)
    left = (23, 97)
    right = (131, 40)
    control = (76, 20 + 18 * math.sin(progress * math.pi))
    points = []
    for step in range(31):
        t = step / 30
        x = (1 - t) ** 2 * left[0] + 2 * (1 - t) * t * control[0] + t ** 2 * right[0]
        y = (1 - t) ** 2 * left[1] + 2 * (1 - t) * t * control[1] + t ** 2 * right[1]
        points.append((x, y))
    draw.line(points, fill=rgba("#f5b55b", 160), width=5, joint="curve")
    draw.ellipse((23 - 13, 97 - 13, 23 + 13, 97 + 13), outline=rgba("#ffffff", 180), width=2)
    draw.ellipse((131 - 14, 40 - 14, 131 + 14, 40 + 14), outline=rgba("#ffffff", 180), width=2)
    for spark in range(4):
        t = 0.25 + spark * 0.18
        sx = (1 - t) ** 2 * left[0] + 2 * (1 - t) * t * control[0] + t ** 2 * right[0]
        sy = (1 - t) ** 2 * left[1] + 2 * (1 - t) * t * control[1] + t ** 2 * right[1]
        star(draw, sx, sy, 5 + progress * 2, rgba("#fff1ba", 220), progress)


def generate_lash(draw, index, frame_count, width, height):
    progress = index / max(1, frame_count - 1)
    start = (15, 32)
    end = (110, 56)
    control = (60, 10 + 12 * math.sin(progress * math.pi))
    points = []
    for step in range(25):
        t = step / 24
        x = (1 - t) ** 2 * start[0] + 2 * (1 - t) * t * control[0] + t ** 2 * end[0]
        y = (1 - t) ** 2 * start[1] + 2 * (1 - t) * t * control[1] + t ** 2 * end[1]
        points.append((x, y))
    draw.line(points, fill=rgba("#ffd16b", 220), width=3, joint="curve")
    draw.line(
        [(x - 2, y + 2) for x, y in points[8:]],
        fill=rgba("#ffffff", 110),
        width=1,
        joint="curve",
    )
    star(draw, end[0], end[1], 9 + progress * 4, rgba("#fff7d4", 235), progress * 3)


def make_avatar(path: Path, colors: tuple[str, str, str], label_shape: str):
    image = Image.new("RGB", (160, 160), rgba(colors[0])[:3])
    draw = ImageDraw.Draw(image)
    for y in range(160):
        ratio = y / 159
        rgb = tuple(
            int(int(colors[0][i:i + 2], 16) * (1 - ratio) + int(colors[1][i:i + 2], 16) * ratio)
            for i in (1, 3, 5)
        )
        draw.line((0, y, 160, y), fill=rgb)
    draw.ellipse((36, 30, 124, 118), fill=colors[2], outline="#ffffff", width=4)
    if label_shape == "a":
        draw.ellipse((66, 53, 74, 61), fill="#24332c")
        draw.ellipse((86, 53, 94, 61), fill="#24332c")
        draw.arc((61, 61, 99, 94), 15, 165, fill="#24332c", width=4)
    else:
        draw.polygon([(58, 80), (102, 80), (80, 108)], fill="#24332c")
        draw.ellipse((62, 52, 72, 62), fill="#24332c")
        draw.ellipse((88, 52, 98, 62), fill="#24332c")
    image.save(path, "PNG", optimize=True)


def save_preview(source_path: Path, gif_path: Path, poster_path: Path):
    with Image.open(source_path) as image:
        durations = [
            frame.info.get("duration", 60)
            for frame in ImageSequence.Iterator(image)
        ]
        image.seek(0)
        frames = []
        for frame in ImageSequence.Iterator(image):
            rgba_frame = frame.convert("RGBA")
            if rgba_frame.width > 150:
                height = round(rgba_frame.height * 150 / rgba_frame.width)
                rgba_frame = rgba_frame.resize((150, height), Image.Resampling.LANCZOS)
            frames.append(rgba_frame.copy())
    frames[0].save(
        gif_path,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=durations,
        loop=0,
        optimize=True,
        disposal=2,
    )
    frames[0].save(poster_path, "PNG", optimize=True)


def generate_previews():
    from meme.templates import TemplateProcessor

    PREVIEWS.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="gif-guide-") as temp_dir:
        target = Path(temp_dir) / "target.png"
        self_avatar = Path(temp_dir) / "self.png"
        make_avatar(target, ("#274f65", "#0d766e", "#f1c88d"), "a")
        make_avatar(self_avatar, ("#643643", "#bf6d38", "#b7dec0"), "b")
        processor = TemplateProcessor(temp_dir, {}, resolver=None)
        # Page previews must use the separately licensed release fallbacks,
        # never the historical frames installed in resource/.
        processor.resource_dir = str(FALLBACK)
        for mode in ("petpet", "shoot", "behead", "do", "lash"):
            source = Path(temp_dir) / f"{mode}.gif"
            processor._render_template(
                str(target),
                str(self_avatar) if mode in {"do", "lash"} else None,
                str(source),
                mode,
            )
            save_preview(
                source,
                PREVIEWS / f"{mode}.gif",
                PREVIEWS / f"{mode}.png",
            )


def main():
    generate_petpet_hand()
    generate_sequence_frames("shoot", (160, 97), 13, generate_shoot)
    generate_sequence_frames("behead", (284, 284), 21, generate_behead)
    generate_sequence_frames("do", (300, 300), 3, generate_do)
    generate_sequence_frames("lash", (120, 120), 9, generate_lash)
    generate_previews()
    print(f"Generated runtime fallbacks in {FALLBACK}")
    print(f"Generated guide previews in {PREVIEWS}")


if __name__ == "__main__":
    main()
