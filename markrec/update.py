"""检查 GitHub Releases 上有没有新版本。

只在用户点「检查更新」时联网，程序启动和录制过程中完全不碰网络：
请求只发往 api.github.com 的公开接口，不带任何设备信息、不做统计，
GitHub 那边能看到的只有你的 IP（这也是任何网站都会看到的）。

拿到的结果只用来在设置窗口里显示一行「有新版本 vX.Y.Z」和一个打开发布页的按钮，
不会自己下载、不会自己安装——装不装由用户决定。
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

from . import __version__

REPO = "yongxwan/markrec"
LATEST_API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"


class UpdateError(RuntimeError):
    """检查更新的失败原因，消息直接可以展示给用户。"""


def _version_tuple(text: str) -> tuple:
    """把 v0.3.17 / 0.3.17-beta 之类取成 (0, 3, 17) 用于比较。"""
    numbers = re.findall(r"\d+", text or "")
    if not numbers:
        return (0, 0, 0)
    parts = [int(n) for n in numbers[:3]]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def is_newer(latest: str, current: str | None = None) -> bool:
    return _version_tuple(latest) > _version_tuple(current or __version__)


def check(timeout: float = 6.0) -> dict:
    """查最新 Release。失败抛 UpdateError（消息是给用户看的中文）。

    先打 API；API 被挡（公司代理、运营商、GitHub 限流）时退一步用
    `releases/latest` 的跳转地址猜版本号——那条链路走的是网页域名，
    有时候 API 不通而网页通。
    """
    try:
        return _check_api(timeout)
    except UpdateError as first:
        try:
            return _check_page(timeout)
        except UpdateError:
            raise first from None


def _check_api(timeout: float) -> dict:
    request = urllib.request.Request(
        LATEST_API,
        headers={
            "User-Agent": f"MarkRec/{__version__}",
            "Accept": "application/vnd.github+json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise UpdateError("仓库里还没有发布记录。") from exc
        if exc.code == 403:
            raise UpdateError("GitHub 暂时限制了查询频率，过几分钟再试。") from exc
        raise UpdateError(f"GitHub 返回 {exc.code}，稍后再试。") from exc
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        raise UpdateError(f"连不上 GitHub（{reason}），检查网络或代理后重试。") from exc
    except TimeoutError as exc:
        raise UpdateError("等待 GitHub 响应超时，稍后再试。") from exc
    except (OSError, ValueError) as exc:
        raise UpdateError(f"读取更新信息失败：{exc}") from exc

    tag = str(payload.get("tag_name") or "")
    assets = []
    for item in payload.get("assets") or []:
        name = str(item.get("name") or "")
        if not name.lower().endswith((".msi", ".exe")):
            continue
        assets.append(
            {
                "name": name,
                "size": int(item.get("size") or 0),
                "url": str(item.get("browser_download_url") or ""),
            }
        )
    return {
        "current": __version__,
        "latest": tag.lstrip("vV") or __version__,
        "tag": tag,
        "page": str(payload.get("html_url") or RELEASES_PAGE),
        "notes": str(payload.get("body") or ""),
        "published": str(payload.get("published_at") or ""),
        "newer": is_newer(tag),
        "assets": assets,
        "source": "api",
    }


def _check_page(timeout: float) -> dict:
    """兜底：`/releases/latest` 会 302 到 `/releases/tag/vX.Y.Z`，从最终地址读版本号。"""
    request = urllib.request.Request(
        RELEASES_PAGE,
        headers={"User-Agent": f"MarkRec/{__version__}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            final_url = response.geturl()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise UpdateError(f"连不上 GitHub（{exc}），检查网络或代理后重试。") from exc

    match = re.search(r"/tag/([^/?#]+)", final_url or "")
    if not match:
        raise UpdateError("没识别到最新版本号，稍后再试。")
    tag = match.group(1)
    return {
        "current": __version__,
        "latest": tag.lstrip("vV"),
        "tag": tag,
        "page": final_url,
        "notes": "",
        "published": "",
        "newer": is_newer(tag),
        "assets": [],
        "source": "page",
    }

