import os
import uuid
import base64
import shutil
import asyncio
import aiohttp
import re
import urllib.parse
from pathlib import PurePosixPath
from PIL import Image as PILImage, ImageFont
from astrbot.api.event import AstrMessageEvent
from astrbot.api.message_components import Image as AstrImage, File, Reply

class MediaResolver:
    def __init__(self, config: dict, context):
        self.config = config
        self.context = context

    async def get_media_url(self, event: AstrMessageEvent, type_req="image", is_template=False):
        if event.get_platform_name() == "telegram":
            urls = await self.get_media_urls(event, type_req, count=1)
            return urls[0] if urls else None
        def extract_path(comp):
            return getattr(comp, "url", None) or getattr(comp, "file_id", None) or getattr(comp, "path", None) or getattr(comp, "file", None)
            
        allowed_classes = [type_req.capitalize(), "File"]
        allowed_types = [type_req, "file", "flash"] if type_req == "image" else [type_req, "file"]

        if hasattr(event.message_obj, 'message_chain'):
            for comp in event.message_obj.message_chain:
                if comp.__class__.__name__ in allowed_classes or getattr(comp, "type", "") in allowed_types:
                    res = extract_path(comp)
                    if res:
                        return res
                    
        if hasattr(event.message_obj, 'message'):
            for comp in event.message_obj.message:
                if comp.__class__.__name__ in allowed_classes or getattr(comp, "type", "") in allowed_types:
                    res = extract_path(comp)
                    if res:
                        return res

        quoted = getattr(event, 'quoted', None)
        if not quoted and hasattr(event, 'message_obj'):
            for comp in getattr(event.message_obj, 'message', []):
                if comp.__class__.__name__ == "Reply" or getattr(comp, "type", "") == "reply":
                    if event.get_platform_name() == "aiocqhttp" and hasattr(event, 'bot'):
                        try:
                            msg_id = getattr(comp, 'id', None) or getattr(comp, 'message_id', None)
                            if msg_id:
                                res = await event.bot.api.call_action('get_msg', message_id=int(msg_id))
                                msg_list = res.get('message', [])
                                for m in msg_list:
                                    if m.get('type') in allowed_types:
                                        data = m.get('data', {})
                                        return data.get('url') or data.get('file_id') or data.get('file')
                        except:
                            pass
                    break

        if quoted:
            chain = getattr(quoted, 'message_chain', None) or getattr(getattr(quoted, 'message_obj', None), 'message_chain', None)
            if chain:
                for comp in chain:
                    if comp.__class__.__name__ in allowed_classes or getattr(comp, "type", "") in allowed_types:
                        res = extract_path(comp)
                        if res:
                            return res
            
            raw_msg = getattr(quoted, 'message', None)
            if raw_msg:
                for m in raw_msg:
                    if isinstance(m, dict) and m.get('type') in allowed_types:
                        data = m.get('data', {})
                        return data.get('url') or data.get('file_id') or data.get('file')

        if is_template and type_req == "image" and self.config.get("enable_at_avatar", True):
            for chain_name in ['message_chain', 'message']:
                if hasattr(event.message_obj, chain_name):
                    for comp in getattr(event.message_obj, chain_name):
                        if comp.__class__.__name__ == "At" or getattr(comp, "type", "") == "at":
                            target_qq = getattr(comp, "qq", None) or getattr(comp, "id", None)
                            if target_qq:
                                return f"http://q.qlogo.cn/headimg_dl?dst_uin={target_qq}&spec=640"
        return None

    async def get_media_urls(self, event: AstrMessageEvent, type_req="image", count=1, include_at=False):
        """Collect multiple media URLs while reusing normal message/reply resolution."""
        urls = []
        include_at = include_at and event.get_platform_name() == "aiocqhttp"

        def extract_path(comp):
            return getattr(comp, "url", None) or getattr(comp, "file_id", None) or getattr(comp, "path", None) or getattr(comp, "file", None)

        allowed_classes = [type_req.capitalize(), "File"]
        allowed_types = [type_req, "file", "flash"] if type_req == "image" else [type_req, "file"]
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
                if comp.__class__.__name__ in allowed_classes or comp_type in allowed_types:
                    value = extract_path(comp)
                    if value and value not in urls:
                        urls.append(value)
                elif include_at and (comp.__class__.__name__ == "At" or comp_type == "at"):
                    target_qq = getattr(comp, "qq", None) or getattr(comp, "id", None)
                    if target_qq:
                        urls.append(f"http://q.qlogo.cn/headimg_dl?dst_uin={target_qq}&spec=640")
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

        reply = next((c for chain in chains for c in chain
                      if c.__class__.__name__ == "Reply" or getattr(c, "type", "") == "reply"), None)
        if reply and event.get_platform_name() == "aiocqhttp" and hasattr(event, "bot"):
            try:
                msg_id = getattr(reply, "id", None) or getattr(reply, "message_id", None)
                if msg_id:
                    res = await event.bot.api.call_action("get_msg", message_id=int(msg_id))
                    for comp in res.get("message", []):
                        if comp.get("type") in allowed_types:
                            value = comp.get("data", {}).get("url") or comp.get("data", {}).get("file_id") or comp.get("data", {}).get("file")
                            if value and value not in urls:
                                urls.append(value)
                                if len(urls) >= count:
                                    break
            except Exception:
                pass
        return urls[:count]

    async def download_media(self, url: str, target_path: str, event: AstrMessageEvent):
        if not url:
            raise Exception("媒体地址/标识为空")
            
        url = str(url).strip()
        if (
            event.get_platform_name() == "telegram" and os.path.isfile(url)
            and os.path.splitext(url)[1].lower() in {".mp4", ".webm"}
            and target_path.endswith(".img")
        ):
            process = await asyncio.create_subprocess_exec(
                "ffmpeg", "-y", "-i", url, "-vf", "fps=15", "-f", "gif", target_path,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
            )
            _, error = await process.communicate()
            if process.returncode:
                raise RuntimeError("Telegram 动图转换失败: " + error.decode(errors="replace")[-200:])
            return

        if url.startswith("http://") or url.startswith("https://"):
            async with aiohttp.ClientSession() as sess:
                async with sess.get(url) as r:
                    if r.status != 200:
                        raise Exception(f"HTTP状态码异常: {r.status}")
                    with open(target_path, 'wb') as f:
                        f.write(await r.read())
            return

        if url.startswith("file://"):
            file_path = urllib.parse.unquote(url[7:])
            shared_path = self._map_napcat_container_path(file_path)
            if shared_path and os.path.isfile(shared_path):
                shutil.copy(shared_path, target_path)
                return

            local_path = file_path
            if os.name == 'nt' and len(local_path) >= 3 and local_path[0] == "/" and local_path[2] == ":":
                local_path = local_path[1:]
            if os.path.exists(local_path):
                shutil.copy(local_path, target_path)
                return

            raise Exception(
                f"找不到本地文件: {file_path}。"
                "若 NapCat 与 AstrBot 异机部署，请配置 napcat_media_share_path "
                "和 napcat_media_container_path。"
            )

        if url.startswith("base64://"):
            with open(target_path, 'wb') as f:
                f.write(base64.b64decode(url[9:]))
            return

        unquoted = urllib.parse.unquote(url)
        if os.path.exists(unquoted):
            shutil.copy(unquoted, target_path)
            return
        if os.path.exists(url):
            shutil.copy(url, target_path)
            return

        shared_path = self._map_napcat_container_path(unquoted)
        if shared_path and os.path.isfile(shared_path):
            shutil.copy(shared_path, target_path)
            return

        if event.get_platform_name() == "aiocqhttp":
            try:
                res = await event.bot.api.call_action('get_file', file_id=unquoted)
                if res:
                    real_url = res.get('url') or res.get('file')
                    if real_url and str(real_url) != str(url) and str(real_url) != unquoted:
                        await self.download_media(real_url, target_path, event)
                        return
            except:
                pass
            
            group_id = getattr(event.message_obj, 'group_id', None)
            if group_id:
                try:
                    res = await event.bot.api.call_action('get_group_file_url', group_id=int(group_id), file_id=unquoted)
                    if res:
                        real_url = res.get('url')
                        if real_url and str(real_url) != str(url) and str(real_url) != unquoted:
                            await self.download_media(real_url, target_path, event)
                            return
                except:
                    pass
            
            try:
                res = await event.bot.api.call_action('get_image', file=unquoted)
                if res:
                    real_url = res.get('url') or res.get('file')
                    if real_url and str(real_url) != str(url) and str(real_url) != unquoted:
                        await self.download_media(real_url, target_path, event)
                        return
            except:
                pass

        raise Exception(f"群文件解析失败，标识: {unquoted[:40]}...")

    def _map_napcat_container_path(self, path: str):
        """Map a NapCat container path to its Windows-accessible shared directory."""
        share_dir = str(self.config.get("napcat_media_share_path", "")).strip().strip('"').strip("'")
        container_dir = str(self.config.get("napcat_media_container_path", "")).strip().strip('"').strip("'")
        if not share_dir or not container_dir or not path:
            return None

        normalized_path = str(path).replace("\\", "/")
        normalized_root = container_dir.replace("\\", "/").rstrip("/")
        try:
            relative_path = PurePosixPath(normalized_path).relative_to(PurePosixPath(normalized_root))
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
            except:
                pass
        search_paths = ["/usr/share/fonts", "/usr/local/share/fonts", "."]
        for s_path in search_paths:
            if os.path.exists(s_path):
                for root, dirs, files in os.walk(s_path):
                    for file in files:
                        if file.endswith((".ttc", ".ttf")):
                            f_lower = file.lower()
                            if "zenhei" in f_lower or "wqy" in f_lower or "heiti" in f_lower or "simhei" in f_lower or "noto" in f_lower or "cjk" in f_lower:
                                try:
                                    return ImageFont.truetype(os.path.join(root, file), font_size)
                                except:
                                    continue
        return ImageFont.load_default()

    @staticmethod
    def save_gif_safely(out_filename: str, frames, durations, loop=0):
        """将帧序列保存为高兼容性的标准 GIF 动图"""
        if not frames:
            return
        out_frames = [f.convert('RGBA') if f.mode != 'RGBA' else f for f in frames]
            
        if len(out_frames) > 1:
            out_frames[0].save(
                out_filename, format='GIF', save_all=True, append_images=out_frames[1:],
                duration=durations, loop=loop, disposal=2
            )
        elif len(out_frames) == 1:
            out_frames[0].save(
                out_filename, format='GIF'
            )

    # 保持兼容别名
    save_webp_safely = save_gif_safely

    async def respond_result(self, event: AstrMessageEvent, file_path: str):
        if self.config.get("send_mode") == "作为文件发送" and event.get_platform_name() == "telegram":
            await event.send(event.chain_result([File(name=os.path.basename(file_path), file=file_path)]))
        elif self.config.get("send_mode") == "作为文件发送":
            with open(file_path, "rb") as f:
                b64 = base64.b64encode(f.read()).decode()
            extension = os.path.splitext(file_path)[1] or ".gif"
            file_name = f"meme_{uuid.uuid4().hex[:6]}{extension}"
            target = event.message_obj.group_id or event.message_obj.sender.user_id
            action = 'send_group_msg' if event.message_obj.group_id else 'send_private_msg'
            payload = {"file": f"base64://{b64}", "name": file_name}
            await event.bot.api.call_action(action, group_id=int(target) if event.message_obj.group_id else None, user_id=int(target) if not event.message_obj.group_id else None, message=[{"type": "file", "data": payload}])
        else:
            await event.send(event.chain_result([AstrImage.fromFileSystem(file_path)]))

        async def delayed_remove(p):
            await asyncio.sleep(20)
            if os.path.exists(p):
                os.remove(p)
        asyncio.create_task(delayed_remove(file_path))
