import argparse
import math
import shlex
import uuid
from pathlib import Path

from astrbot.api import logger

from .utils import MediaResolver


class FfmpegConverter:
    def __init__(self, temp_dir: str, config: dict, resolver: MediaResolver):
        self.temp_dir = temp_dir
        self.config = config
        self.resolver = resolver

    async def handle_conversion(self, event, args: str):
        try:
            parser = argparse.ArgumentParser(
                add_help=False, exit_on_error=False, allow_abbrev=False
            )
            parser.add_argument(
                "-w", type=int, default=int(self.config.get("default_width", 400))
            )
            parser.add_argument("-s", type=float, default=1.0)
            parser.add_argument("-r", action="store_true")
            parser.add_argument("-rot", type=int, default=0)
            parser.add_argument("-ss", type=float, default=0.0)
            parser.add_argument("-t", type=float, default=None)
            options, unknown = parser.parse_known_args(shlex.split(args))
            if unknown:
                raise ValueError("不支持的参数: " + " ".join(unknown))
            if options.w <= 0:
                raise ValueError("输出宽度必须大于 0")
            if not math.isfinite(options.s) or options.s <= 0:
                raise ValueError("速度倍数必须是大于 0 的有限数值")
            if options.rot % 90:
                raise ValueError("旋转角度必须是 90 的整数倍")
            if not math.isfinite(options.ss) or options.ss < 0:
                raise ValueError("截取起点必须是大于或等于 0 的秒数")
            if options.t is not None and (
                not math.isfinite(options.t) or options.t <= 0
            ):
                raise ValueError("截取长度必须是大于 0 的秒数")
            fps = float(self.config.get("default_fps", 15))
            if not math.isfinite(fps) or fps <= 0:
                raise ValueError("配置帧率必须大于 0")
            width = min(options.w, max(1, int(self.config.get("max_width", 720))))
        except (ValueError, argparse.ArgumentError) as exc:
            await event.send(
                event.plain_result(
                    f"⚠️ 参数有误: {exc}。示例：/转GIF -ss 3 -t 5 -w 320 -rot 90"
                )
            )
            return

        url = await self.resolver.get_media_url(event, "video")
        if not url:
            await event.send(
                event.plain_result(
                    "⚠️ 未发现可转换的视频！请引用视频，或发送视频和指令。"
                )
            )
            return
        video_path = Path(self.temp_dir) / f"vid_{uuid.uuid4().hex[:8]}.mp4"
        gif_path = Path(self.temp_dir) / f"res_{uuid.uuid4().hex[:8]}.gif"
        stage = "download"
        sent = False
        try:
            await self.resolver.download_media(url, str(video_path), event)
            stage = "convert"
            await self.resolver.run_processing(
                self.resolver.convert_to_gif,
                video_path,
                gif_path,
                width=width,
                fps=fps,
                speed=options.s,
                reverse=options.r,
                rotation=options.rot % 360,
                start=options.ss,
                duration=options.t,
            )
            stage = "send"
            await self.resolver.respond_result(event, str(gif_path))
            sent = True
        except Exception as exc:
            logger.exception("Video-to-GIF %s failed", stage)
            if stage == "send":
                if isinstance(exc, TimeoutError) or "timeout" in str(exc).lower():
                    message = "⚠️ GIF 已生成，但发送超时，暂时无法确认是否送达。请先查看聊天记录，避免重复转换。"
                else:
                    message = f"❌ GIF 已生成，但发送失败: {exc}"
            elif stage == "download":
                message = f"❌ 视频下载失败: {exc}"
            else:
                message = f"❌ 视频转 GIF 失败: {exc}"
            await event.send(event.plain_result(message))
        finally:
            video_path.unlink(missing_ok=True)
            if not sent:
                gif_path.unlink(missing_ok=True)
