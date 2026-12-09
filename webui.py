from __future__ import annotations

from astrbot.api import logger

from .gif_guide import GifGuideService


class GifGuideWebAPI:
    """Register and serve the read-only GIF command guide page API."""

    def __init__(self, plugin):
        self.plugin = plugin
        self.service = GifGuideService(
            getattr(plugin, "config", {}),
            plugin.resource_dir,
            getattr(plugin, "fallback_resource_dir", None),
        )

    def register(self) -> None:
        register = getattr(getattr(self.plugin, "context", None), "register_web_api", None)
        if register is None:
            return
        try:
            from astrbot.api import web as plugin_web  # noqa: F401
        except ImportError:
            return
        register(
            "/astrbot_plugin_gif_master/gif-guide/status",
            self.status,
            ["GET"],
            "GIF 模板、命令目录、资源与 FFmpeg 只读状态",
        )

    @staticmethod
    def _has_dashboard_user() -> bool:
        from astrbot.api import web as plugin_web

        return bool(str(getattr(plugin_web.request, "username", "") or "").strip())

    async def status(self):
        from astrbot.api import web as plugin_web

        if not self._has_dashboard_user():
            return plugin_web.error_response(
                "请先登录 AstrBot Dashboard 再从扩展页面打开",
                status_code=401,
            )
        try:
            return plugin_web.json_response(await self.service.snapshot())
        except Exception:
            logger.exception("GIF guide status refresh failed")
            return plugin_web.error_response(
                "读取 GIF 模板与运行能力失败，请稍后刷新或重新加载插件。",
                status_code=500,
            )
