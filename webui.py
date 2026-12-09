from __future__ import annotations

from astrbot.api import logger

from .gif_guide import GifGuideService


def _plugin_metadata(plugin):
    """Find the metadata record AstrBot registered for this plugin instance."""
    context = getattr(plugin, "context", None)
    get_all_stars = getattr(context, "get_all_stars", None)
    if not callable(get_all_stars):
        return None

    try:
        plugins = list(get_all_stars())
    except Exception:
        return None

    plugin_id = str(getattr(plugin, "plugin_id", "") or "").strip()
    module_path = str(getattr(plugin.__class__, "__module__", "") or "").strip()

    by_id = [
        metadata
        for metadata in plugins
        if plugin_id
        and str(getattr(metadata, "plugin_id", "") or "").strip() == plugin_id
    ]
    by_module = (
        [
            metadata
            for metadata in by_id
            if str(getattr(metadata, "module_path", "") or "").strip() == module_path
        ]
        if module_path
        else []
    )
    if by_module:
        return by_module[-1]
    if by_id:
        return by_id[-1]
    by_module = (
        [
            metadata
            for metadata in plugins
            if str(getattr(metadata, "module_path", "") or "").strip() == module_path
        ]
        if module_path
        else []
    )
    return by_module[-1] if by_module else None


def _plugin_page_name(plugin) -> str:
    """Resolve the metadata name used by AstrBot's plugin page bridge."""
    metadata = _plugin_metadata(plugin)
    for source in (metadata, plugin):
        for attribute in ("name", "display_name", "metadata_name"):
            value = getattr(source, attribute, None)
            if isinstance(value, str) and value.strip():
                return value.strip().strip("/")
    return ""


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
        plugin_page_name = _plugin_page_name(self.plugin)
        if not plugin_page_name:
            logger.error("GIF guide API route cannot resolve the registered plugin name")
            return
        register(
            f"/{plugin_page_name}/gif-guide/status",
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
