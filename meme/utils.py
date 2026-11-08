import os
import uuid
import base64
import asyncio
import aiohttp
import re
import subprocess
import time
import urllib.parse
from functools import wraps
from pathlib import Path, PurePosixPath
from PIL import Image as PILImage, ImageFont, ImageSequence
from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent
from astrbot.api.message_components import Image as AstrImage, File, Reply


def queued_command(handler):
    """Apply the shared processing queue and timeout to plugin commands.

    Args:
        handler: AstrBot command handler.

    Returns:
        A handler with the original signature preserved.
    """

    @wraps(handler)
    async def wrapped(self, event, *args, **kwargs):
        resolver = self.resolver
        event._gif_master_send_uncertain = False
        if resolver.processing_slots.locked():
            await event.send(event.plain_result("⏳ 当前有任务正在处理，已排队等待。"))
        async with resolver.processing_slots:
            try:
                return await asyncio.wait_for(
                    handler(self, event, *args, **kwargs),
                    timeout=resolver.task_timeout_seconds,
                )
            except asyncio.TimeoutError:
                logger.warning(
                    "GIF command %s exceeded its processing timeout", handler.__name__
                )
                message = (
                    "⚠️ 发送超时，暂时无法确认是否送达，请先查看聊天记录，避免重复发送。"
                    if event._gif_master_send_uncertain
                    else "❌ 处理超时，请缩短视频片段或降低尺寸后重试。"
                )
                await event.send(event.plain_result(message))
            except ValueError as exc:
                await event.send(event.plain_result(f"⚠️ 参数有误: {exc}"))

    return wrapped


class MediaResolver:
    MAX_GIF_BYTES = 10 * 1024 * 1024
    CLEANUP_DELAY_SECONDS = 20

    def __init__(self, config: dict, context):
        self.config = config
        self.context = context
        self.max_input_bytes = max(1, int(config.get("max_size_mb", 10))) * 1024 * 1024
        self.task_timeout_seconds = max(
            1, float(config.get("task_timeout_seconds", 180))
        )
        self.processing_slots = asyncio.Semaphore(
            max(1, int(config.get("max_concurrent_tasks", 2)))
        )

    async def run_processing(self, function, *args, cleanup_on_failure=(), **kwargs):
        """Wait for worker cleanup before propagating command cancellation.

        Args:
            function: Blocking processing function.
            *args: Positional arguments for the function.
            cleanup_on_failure: Output paths to remove after failed or cancelled work.
            **kwargs: Keyword arguments for the function.

        Returns:
            The processing function's result.
        """
        worker = asyncio.create_task(asyncio.to_thread(function, *args, **kwargs))
        try:
            try:
                return await asyncio.shield(worker)
            except asyncio.CancelledError:
                try:
                    await worker
                except Exception:
                    logger.exception(
                        "Cancelled GIF worker failed while finishing cleanup"
                    )
                raise
        except BaseException:
            for path in cleanup_on_failure:
                try:
                    Path(path).unlink(missing_ok=True)
                except OSError:
                    logger.warning(
                        "Could not remove failed GIF output: %s", Path(path).name
                    )
            raise

    def _copy_media(self, source, target):
        """Copy local or shared input without exceeding the input budget.

        Args:
            source: Input filesystem path.
            target: Destination filesystem path.
        """
        source, target = Path(source), Path(target)
        error = f"输入文件超过 {self.max_input_bytes / 1024**2:g} MiB 限制"
        if source.stat().st_size > self.max_input_bytes:
            raise ValueError(error)
        try:
            with source.open("rb") as input_file, target.open("wb") as output_file:
                size = 0
                while chunk := input_file.read(64 * 1024):
                    size += len(chunk)
                    if size > self.max_input_bytes:
                        raise ValueError(error)
                    output_file.write(chunk)
        except BaseException:
            target.unlink(missing_ok=True)
            raise

    def convert_to_gif(
        self,
        source,
        target,
        *,
        width=None,
        fps=None,
        speed=1.0,
        reverse=False,
        rotation=0,
        start=0.0,
        duration=None,
        loop=0,
        timeout=None,
        final_delay=None,
    ):
        """Encode a GIF using the shared FFmpeg limits and transforms.

        Args:
            source: Input media path.
            target: Output GIF path.
            width: Maximum output width; smaller inputs stay at their size.
            fps: Maximum output frame rate, or None to retain timestamps.
            speed: Playback speed multiplier.
            reverse: Whether to reverse the selected clip.
            rotation: Clockwise rotation in degrees.
            start: Input clip start in seconds.
            duration: Input clip length in seconds, or None for the remainder.
            loop: GIF loop count, with -1 disabling looping.
            timeout: Optional remaining processing timeout.
            final_delay: Optional final GIF frame duration in centiseconds.
        """
        filters = []
        if rotation == 90:
            filters.append("transpose=1")
        elif rotation == 180:
            filters.append("hflip,vflip")
        elif rotation == 270:
            filters.append("transpose=2")
        if width is not None:
            filters.append(f"scale=w='min(iw,{width})':h=-1:flags=lanczos")
        if speed != 1:
            filters.append(f"setpts=(PTS-STARTPTS)/{speed}")
        if reverse:
            filters.append("reverse")
        if fps is not None:
            filters.append(
                f"fps='if(gt(source_fps,0),min(source_fps*{speed},{fps}),{fps})'"
            )
        base_filter = ",".join(filters) or "null"
        palette_filter = (
            f"{base_filter},split[s0][s1];"
            "[s0]palettegen=max_colors=256:stats_mode=diff[p];"
            "[s1][p]paletteuse=dither=bayer:bayer_scale=3"
        )
        command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
        if start:
            command.extend(["-ss", str(start)])
        if duration is not None:
            command.extend(["-t", str(duration)])
        if Path(source).suffix.lower() == ".gif":
            command.extend(["-ignore_loop", "1", "-min_delay", "0"])
        command.extend(
            [
                "-i",
                str(source),
                "-map",
                "0:v:0",
                "-an",
                "-vf",
                palette_filter,
                "-fps_mode",
                "vfr",
                "-loop",
                str(loop),
            ]
        )
        if final_delay is not None:
            command.extend(["-final_delay", str(final_delay)])
        if fps is None:
            command.extend(["-enc_time_base", "1:100"])
        command.extend(["-f", "gif", str(target)])
        try:
            subprocess.run(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                check=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.task_timeout_seconds if timeout is None else timeout,
            )
        except subprocess.TimeoutExpired as exc:
            Path(target).unlink(missing_ok=True)
            raise TimeoutError("FFmpeg 转换超时，请缩短片段或降低尺寸") from exc
        except subprocess.CalledProcessError as exc:
            Path(target).unlink(missing_ok=True)
            raise RuntimeError(f"FFmpeg 处理失败: {exc.stderr[-500:]}") from exc
        except FileNotFoundError as exc:
            raise RuntimeError("未找到 FFmpeg，请安装并加入 PATH") from exc
        if not Path(target).is_file() or Path(target).stat().st_size == 0:
            Path(target).unlink(missing_ok=True)
            raise RuntimeError("选定片段没有可转换的视频帧，请检查起点和长度")

    def _compress_gif(self, source, target):
        """Fit any generated GIF to the QQ image budget from its original output.

        Args:
            source: Uncompressed generated GIF path.
            target: Separate compressed GIF path.
        """
        deadline = time.monotonic() + self.task_timeout_seconds
        with PILImage.open(source) as image:
            width = image.width
            loop = image.info.get("loop", -1)
            durations = [
                max(10, frame.info.get("duration", 100))
                for frame in ImageSequence.Iterator(image)
            ]
        source_fps = len(durations) * 1000 / sum(durations)
        min_width = min(width, 64)
        size = Path(source).stat().st_size
        fps = None
        for _ in range(4):
            next_width = max(
                min_width,
                int(width * min(0.85, (self.MAX_GIF_BYTES / size) ** 0.5 * 0.9)),
            )
            if next_width == width:
                fps = min(15, source_fps * 0.75) if fps is None else fps * 0.5
            width = next_width
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("GIF 压缩超时，请缩短片段或降低尺寸")
            logger.info("Compressing GIF for QQ: width=%d, fps_limit=%s", width, fps)
            self.convert_to_gif(
                source,
                target,
                width=width,
                fps=fps,
                loop=loop,
                timeout=remaining,
                final_delay=round(durations[-1] / 10) if fps is None else None,
            )
            size = Path(target).stat().st_size
            if size <= self.MAX_GIF_BYTES:
                return
        raise RuntimeError(
            f"GIF 压缩后仍超过 {self.MAX_GIF_BYTES / 1024**2:g} MiB，请缩短片段或切换为‘作为文件发送’。"
        )

    async def get_media_url(
        self, event: AstrMessageEvent, type_req="image", is_template=False
    ):
        if event.get_platform_name() == "telegram":
            urls = await self.get_media_urls(event, type_req, count=1)
            return urls[0] if urls else None

        def extract_path(comp):
            return (
                getattr(comp, "url", None)
                or getattr(comp, "file_id", None)
                or getattr(comp, "path", None)
                or getattr(comp, "file", None)
            )

        allowed_classes = [type_req.capitalize(), "File"]
        allowed_types = (
            [type_req, "file", "flash"] if type_req == "image" else [type_req, "file"]
        )

        if hasattr(event.message_obj, "message_chain"):
            for comp in event.message_obj.message_chain:
                if (
                    comp.__class__.__name__ in allowed_classes
                    or getattr(comp, "type", "") in allowed_types
                ):
                    res = extract_path(comp)
                    if res:
                        return res

        if hasattr(event.message_obj, "message"):
            for comp in event.message_obj.message:
                if (
                    comp.__class__.__name__ in allowed_classes
                    or getattr(comp, "type", "") in allowed_types
                ):
                    res = extract_path(comp)
                    if res:
                        return res

        quoted = getattr(event, "quoted", None)
        if not quoted and hasattr(event, "message_obj"):
            for comp in getattr(event.message_obj, "message", []):
                if (
                    comp.__class__.__name__ == "Reply"
                    or getattr(comp, "type", "") == "reply"
                ):
                    if event.get_platform_name() == "aiocqhttp" and hasattr(
                        event, "bot"
                    ):
                        try:
                            msg_id = getattr(comp, "id", None) or getattr(
                                comp, "message_id", None
                            )
                            if msg_id:
                                res = await event.bot.api.call_action(
                                    "get_msg", message_id=int(msg_id)
                                )
                                msg_list = res.get("message", [])
                                for m in msg_list:
                                    if m.get("type") in allowed_types:
                                        data = m.get("data", {})
                                        return (
                                            data.get("url")
                                            or data.get("file_id")
                                            or data.get("file")
                                        )
                        except Exception:
                            pass
                    break

        if quoted:
            chain = getattr(quoted, "message_chain", None) or getattr(
                getattr(quoted, "message_obj", None), "message_chain", None
            )
            if chain:
                for comp in chain:
                    if (
                        comp.__class__.__name__ in allowed_classes
                        or getattr(comp, "type", "") in allowed_types
                    ):
                        res = extract_path(comp)
                        if res:
                            return res

            raw_msg = getattr(quoted, "message", None)
            if raw_msg:
                for m in raw_msg:
                    if isinstance(m, dict) and m.get("type") in allowed_types:
                        data = m.get("data", {})
                        return (
                            data.get("url") or data.get("file_id") or data.get("file")
                        )

        if (
            is_template
            and type_req == "image"
            and self.config.get("enable_at_avatar", True)
        ):
            for chain_name in ["message_chain", "message"]:
                if hasattr(event.message_obj, chain_name):
                    for comp in getattr(event.message_obj, chain_name):
                        if (
                            comp.__class__.__name__ == "At"
                            or getattr(comp, "type", "") == "at"
                        ):
                            target_qq = getattr(comp, "qq", None) or getattr(
                                comp, "id", None
                            )
                            if target_qq:
                                return f"http://q.qlogo.cn/headimg_dl?dst_uin={target_qq}&spec=640"
        return None

    async def get_media_urls(
        self, event: AstrMessageEvent, type_req="image", count=1, include_at=False
    ):
        """Collect multiple media URLs while reusing normal message/reply resolution."""
        urls = []
        include_at = include_at and event.get_platform_name() == "aiocqhttp"

        def extract_path(comp):
            return (
                getattr(comp, "url", None)
                or getattr(comp, "file_id", None)
                or getattr(comp, "path", None)
                or getattr(comp, "file", None)
            )

        allowed_classes = [type_req.capitalize(), "File"]
        allowed_types = (
            [type_req, "file", "flash"] if type_req == "image" else [type_req, "file"]
        )
        chains = []
        if hasattr(event.message_obj, "message_chain"):
            chains.append(event.message_obj.message_chain)
        if hasattr(event.message_obj, "message"):
            chains.append(event.message_obj.message)
        if event.get_platform_name() == "telegram":
            chains.extend(
                component.chain or []
                for component in list(getattr(event.message_obj, "message", []))
                if isinstance(component, Reply)
            )

        for chain in chains:
            for comp in chain:
                comp_type = getattr(comp, "type", "")
                if (
                    comp.__class__.__name__ in allowed_classes
                    or comp_type in allowed_types
                ):
                    value = extract_path(comp)
                    if value and value not in urls:
                        urls.append(value)
                elif include_at and (
                    comp.__class__.__name__ == "At" or comp_type == "at"
                ):
                    target_qq = getattr(comp, "qq", None) or getattr(comp, "id", None)
                    if target_qq:
                        urls.append(
                            f"http://q.qlogo.cn/headimg_dl?dst_uin={target_qq}&spec=640"
                        )
                if len(urls) >= count:
                    return urls[:count]

        if include_at:
            raw_text = str(getattr(event.message_obj, "raw_message", "") or "")
            for qq in re.findall(r"[1-9]\d{4,10}", raw_text):
                avatar_url = f"http://q.qlogo.cn/headimg_dl?dst_uin={qq}&spec=640"
                if avatar_url not in urls:
                    urls.append(avatar_url)
                if len(urls) >= count:
                    return urls[:count]

        reply = next(
            (
                c
                for chain in chains
                for c in chain
                if c.__class__.__name__ == "Reply" or getattr(c, "type", "") == "reply"
            ),
            None,
        )
        if reply and event.get_platform_name() == "aiocqhttp" and hasattr(event, "bot"):
            try:
                msg_id = getattr(reply, "id", None) or getattr(
                    reply, "message_id", None
                )
                if msg_id:
                    res = await event.bot.api.call_action(
                        "get_msg", message_id=int(msg_id)
                    )
                    for comp in res.get("message", []):
                        if comp.get("type") in allowed_types:
                            value = (
                                comp.get("data", {}).get("url")
                                or comp.get("data", {}).get("file_id")
                                or comp.get("data", {}).get("file")
                            )
                            if value and value not in urls:
                                urls.append(value)
                                if len(urls) >= count:
                                    break
            except Exception:
                pass
        return urls[:count]

    async def download_media(
        self, url: str, target_path: str, event: AstrMessageEvent, _seen=None
    ):
        if not url:
            raise ValueError("媒体地址/标识为空")
        url = str(url).strip()
        seen = set() if _seen is None else _seen
        if url in seen or len(seen) >= 8:
            raise ValueError("媒体地址解析出现循环，请重新发送原文件")
        seen.add(url)
        target = Path(target_path)
        size_error = f"输入文件超过 {self.max_input_bytes / 1024**2:g} MiB 限制"

        if (
            event.get_platform_name() == "telegram"
            and Path(url).suffix.lower() in {".mp4", ".webm"}
            and target.suffix == ".img"
            and not url.startswith(("http://", "https://", "file://", "base64://"))
            and Path(url).is_file()
        ):
            if Path(url).stat().st_size > self.max_input_bytes:
                raise ValueError(size_error)
            try:
                await self.run_processing(self.convert_to_gif, url, target, fps=15)
                if target.stat().st_size > self.max_input_bytes:
                    raise ValueError("Telegram 动图转换后超过输入处理大小限制")
            except BaseException:
                target.unlink(missing_ok=True)
                raise
            return

        if url.startswith(("http://", "https://")):
            timeout = aiohttp.ClientTimeout(total=self.task_timeout_seconds)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(url) as response:
                    if response.status != 200:
                        raise RuntimeError(f"HTTP 状态码异常: {response.status}")
                    if (
                        response.content_length is not None
                        and response.content_length > self.max_input_bytes
                    ):
                        raise ValueError(size_error)
                    try:
                        with target.open("wb") as output:
                            size = 0
                            async for chunk in response.content.iter_chunked(64 * 1024):
                                size += len(chunk)
                                if size > self.max_input_bytes:
                                    raise ValueError(size_error)
                                output.write(chunk)
                    except BaseException:
                        target.unlink(missing_ok=True)
                        raise
            return

        if url.startswith("base64://"):
            payload = url[9:]
            if len(payload) > 4 * ((self.max_input_bytes + 2) // 3):
                raise ValueError(size_error)
            data = await self.run_processing(base64.b64decode, payload, validate=True)
            if len(data) > self.max_input_bytes:
                raise ValueError(size_error)
            try:
                await self.run_processing(target.write_bytes, data)
            except BaseException:
                target.unlink(missing_ok=True)
                raise
            return

        if url.startswith("file://"):
            local_path = urllib.parse.unquote(url[7:])
            shared_path = self._map_napcat_container_path(local_path)
            if shared_path and Path(shared_path).is_file():
                local_path = shared_path
            elif (
                os.name == "nt"
                and len(local_path) >= 3
                and local_path[0] == "/"
                and local_path[2] == ":"
            ):
                local_path = local_path[1:]
            if not Path(local_path).is_file():
                raise FileNotFoundError(
                    "找不到媒体文件；若 NapCat 与 AstrBot 异机部署，请配置媒体共享路径。"
                )
            try:
                await self.run_processing(self._copy_media, local_path, target)
            except BaseException:
                target.unlink(missing_ok=True)
                raise
            return

        unquoted = urllib.parse.unquote(url)
        shared_path = self._map_napcat_container_path(unquoted)
        for candidate in (unquoted, url, shared_path):
            if not candidate:
                continue
            try:
                is_file = Path(candidate).is_file()
            except OSError:
                continue
            if is_file:
                try:
                    await self.run_processing(self._copy_media, candidate, target)
                except BaseException:
                    target.unlink(missing_ok=True)
                    raise
                return

        if event.get_platform_name() == "aiocqhttp":
            actions = [("get_file", {"file_id": unquoted})]
            group_id = getattr(event.message_obj, "group_id", None)
            if group_id:
                actions.append(
                    (
                        "get_group_file_url",
                        {"group_id": int(group_id), "file_id": unquoted},
                    )
                )
            actions.append(("get_image", {"file": unquoted}))
            for action, params in actions:
                try:
                    result = await asyncio.wait_for(
                        event.bot.api.call_action(action, **params),
                        self.task_timeout_seconds,
                    )
                except asyncio.TimeoutError:
                    raise TimeoutError("媒体地址解析超时，请稍后重试") from None
                except Exception:
                    continue
                if result:
                    real_url = result.get("url") or result.get("file")
                    if real_url and str(real_url) not in {url, unquoted}:
                        await self.download_media(
                            real_url, target_path, event, _seen=seen
                        )
                        return
        raise RuntimeError("无法解析媒体地址，请重新发送原文件或检查协议端连接")

    def _map_napcat_container_path(self, path: str):
        """Map a NapCat container path to its Windows-accessible shared directory."""
        share_dir = (
            str(self.config.get("napcat_media_share_path", ""))
            .strip()
            .strip('"')
            .strip("'")
        )
        container_dir = (
            str(self.config.get("napcat_media_container_path", ""))
            .strip()
            .strip('"')
            .strip("'")
        )
        if not share_dir or not container_dir or not path:
            return None

        normalized_path = str(path).replace("\\", "/")
        normalized_root = container_dir.replace("\\", "/").rstrip("/")
        try:
            relative_path = PurePosixPath(normalized_path).relative_to(
                PurePosixPath(normalized_root)
            )
        except ValueError:
            return None

        if any(part in ("", ".", "..") for part in relative_path.parts):
            return None
        return os.path.join(share_dir, *relative_path.parts)

    @staticmethod
    def get_font(font_path: str, font_size: int):
        if font_path and os.path.exists(font_path):
            try:
                return ImageFont.truetype(font_path, font_size)
            except (OSError, ValueError):
                pass
        search_paths = ["/usr/share/fonts", "/usr/local/share/fonts", "."]
        for s_path in search_paths:
            if os.path.exists(s_path):
                for root, dirs, files in os.walk(s_path):
                    for file in files:
                        if file.endswith((".ttc", ".ttf")):
                            f_lower = file.lower()
                            if (
                                "zenhei" in f_lower
                                or "wqy" in f_lower
                                or "heiti" in f_lower
                                or "simhei" in f_lower
                                or "noto" in f_lower
                                or "cjk" in f_lower
                            ):
                                try:
                                    return ImageFont.truetype(
                                        os.path.join(root, file), font_size
                                    )
                                except (OSError, ValueError):
                                    continue
        return ImageFont.load_default()

    @staticmethod
    def save_gif_safely(out_filename: str, frames, durations, loop=0):
        """将帧序列保存为高兼容性的标准 GIF 动图"""
        if not frames:
            return
        out_frames = [f.convert("RGBA") if f.mode != "RGBA" else f for f in frames]

        if len(out_frames) > 1:
            out_frames[0].save(
                out_filename,
                format="GIF",
                save_all=True,
                append_images=out_frames[1:],
                duration=durations,
                loop=loop,
                disposal=2,
            )
        elif len(out_frames) == 1:
            out_frames[0].save(out_filename, format="GIF")

    # 保持兼容别名
    save_webp_safely = save_gif_safely

    async def respond_result(self, event: AstrMessageEvent, file_path: str):
        original = Path(file_path)
        output = original
        cleanup_paths = [original]
        file_mode = self.config.get("send_mode") == "作为文件发送"
        try:
            if (
                not file_mode
                and event.get_platform_name() == "aiocqhttp"
                and original.suffix.lower() == ".gif"
                and original.stat().st_size > self.MAX_GIF_BYTES
            ):
                output = original.with_name(
                    f"{original.stem}_small_{uuid.uuid4().hex[:6]}.gif"
                )
                cleanup_paths.append(output)
                await self.run_processing(self._compress_gif, original, output)

            try:
                if file_mode and event.get_platform_name() != "aiocqhttp":
                    await event.send(
                        event.chain_result([File(name=original.name, file=str(output))])
                    )
                elif file_mode:
                    data = await self.run_processing(output.read_bytes)
                    b64 = base64.b64encode(data).decode()
                    group_id = event.message_obj.group_id
                    routing = (
                        {"group_id": int(group_id)}
                        if group_id
                        else {"user_id": int(event.message_obj.sender.user_id)}
                    )
                    action = "send_group_msg" if group_id else "send_private_msg"
                    payload = {
                        "file": f"base64://{b64}",
                        "name": f"meme_{uuid.uuid4().hex[:6]}{output.suffix}",
                    }
                    await event.bot.api.call_action(
                        action, **routing, message=[{"type": "file", "data": payload}]
                    )
                else:
                    await event.send(
                        event.chain_result([AstrImage.fromFileSystem(str(output))])
                    )
            except asyncio.CancelledError:
                event._gif_master_send_uncertain = True
                raise
            except Exception as exc:
                logger.exception("Generated media could not be sent")
                if (
                    isinstance(exc, (TimeoutError, asyncio.TimeoutError))
                    or "timeout" in str(exc).lower()
                ):
                    message = "⚠️ 结果已生成，但发送超时，暂时无法确认是否送达。请稍后查看聊天记录，避免重复发送。"
                else:
                    message = f"❌ 结果已生成，但发送失败: {exc}"
                await event.send(event.plain_result(message))
        finally:

            async def delayed_remove():
                await asyncio.sleep(self.CLEANUP_DELAY_SECONDS)
                for path in cleanup_paths:
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:
                        logger.warning(
                            "Could not clean up generated media: %s", path.name
                        )

            asyncio.create_task(delayed_remove())
