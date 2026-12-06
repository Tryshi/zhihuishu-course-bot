"""浏览器启动层。

两种模式：
  1. launch()  —— 脚本自己拉起 Chrome，脚本结束浏览器就关。适合无人值守的定跑。
  2. attach()  —— 附着到一个已经开着、带 --remote-debugging-port 的 Chrome。
                 脚本断开不影响浏览器，适合「手动登录 + 人工校准选择器」这类交互流程。

要点（比代码更重要）：
  * 用 launch_persistent_context + channel="chrome"，跑真实 Chrome，不用 bundled chromium；
  * headless=False，no_viewport=True；
  * 不注入 user_agent / locale / timezone / extra_http_headers —— 伪造本身就是特征；
  * 每个账号独立 user_data_dir，绝不跨账号共用；
  * 每账号固定代理出口，不做轮换。
"""
from __future__ import annotations

import os
import time
import urllib.request
from dataclasses import dataclass
from typing import Any, Optional, Tuple


class BrowserDepsMissing(RuntimeError):
    """浏览器驱动未安装时抛出，带上可直接照抄的安装命令。"""

    def __init__(self) -> None:
        super().__init__(
            "浏览器依赖未安装。执行：\n"
            "    pip install playwright\n"
            "    python -m playwright install chrome\n"
            "可选（装后 browser.py 自动优先使用反检测补丁版）：\n"
            "    pip install patchright\n"
            "只验证流程可先跑模拟模式：python run.py --simulate"
        )


@dataclass
class Session:
    engine: str
    playwright: Any
    context: Any
    page: Any
    profile_dir: str
    browser: Any = None
    attached: bool = False

    def close(self) -> None:
        """attached=True 时只断开连接，浏览器保持打开。"""
        if self.attached:
            try:
                if self.browser is not None:
                    self.browser.close()          # 对 CDP 连接：断开，不杀进程
            except Exception:
                pass
        else:
            try:
                self.context.close()
            except Exception:
                pass
        try:
            self.playwright.stop()
        except Exception:
            pass


def _import_sync_playwright():
    """优先 patchright（打过反检测补丁），回落到 playwright。"""
    try:
        from patchright.sync_api import sync_playwright  # type: ignore

        return sync_playwright, "patchright"
    except ImportError:
        pass
    try:
        from playwright.sync_api import sync_playwright  # type: ignore

        return sync_playwright, "playwright"
    except ImportError as exc:
        raise BrowserDepsMissing() from exc


# ────────────────────────── 模式 1：自己拉起 ──────────────────────────

def launch(cfg, account_id: str, headed: bool = True, root: str = "profiles") -> Session:
    sync_playwright, engine = _import_sync_playwright()

    profile_dir = os.path.abspath(os.path.join(root, account_id or "default"))
    os.makedirs(profile_dir, exist_ok=True)

    args = [
        "--disable-blink-features=AutomationControlled",
        "--disable-features=IsolateOrigins,site-per-process",
        "--no-first-run",
        "--no-default-browser-check",
    ]

    kwargs: dict = {
        "user_data_dir": profile_dir,
        "channel": "chrome",
        "headless": not headed,
        "no_viewport": True,
        "args": args,
        "ignore_default_args": ["--enable-automation"],
    }

    if cfg.getb("proxy.enabled", False):
        proxy = {
            "server": cfg.get("proxy.server", ""),
            "username": cfg.get("proxy.username", "") or None,
            "password": cfg.get("proxy.password", "") or None,
        }
        kwargs["proxy"] = {k: v for k, v in proxy.items() if v}

    kwargs = {k: v for k, v in kwargs.items() if v is not None}

    pw = sync_playwright().start()
    try:
        ctx = pw.chromium.launch_persistent_context(**kwargs)
    except Exception:
        kwargs.pop("channel", None)
        ctx = pw.chromium.launch_persistent_context(**kwargs)
        engine += "+chromium-fallback"

    page = ctx.pages[0] if getattr(ctx, "pages", None) else ctx.new_page()
    return Session(engine=engine, playwright=pw, context=ctx, page=page, profile_dir=profile_dir)


# ────────────────────────── 模式 2：附着 ──────────────────────────

def cdp_ready(endpoint: str, timeout: float = 30.0) -> Optional[dict]:
    """轮询 /json/version，确认调试端口已经就绪。"""
    deadline = time.time() + timeout
    url = endpoint.rstrip("/") + "/json/version"
    last: Optional[Exception] = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.0) as resp:
                import json

                return json.loads(resp.read().decode("utf-8", "replace"))
        except Exception as exc:      # 端口还没起来
            last = exc
            time.sleep(0.3)
    if last:
        return None
    return None


def attach(endpoint: str) -> Session:
    """附着到已开着的 Chrome。脚本断开不会关闭浏览器。"""
    if not cdp_ready(endpoint, timeout=3.0):
        raise RuntimeError(
            f"连接不上调试端口 {endpoint}。先用 tools\\open_chrome.ps1 启动浏览器"
        )
    sync_playwright, engine = _import_sync_playwright()
    pw = sync_playwright().start()
    browser = pw.chromium.connect_over_cdp(endpoint)
    contexts = browser.contexts
    ctx = contexts[0] if contexts else browser.new_context(no_viewport=True)
    pages = getattr(ctx, "pages", None) or []
    page = pages[0] if pages else ctx.new_page()
    return Session(
        engine=f"{engine}+cdp",
        playwright=pw,
        context=ctx,
        page=page,
        profile_dir=endpoint,
        browser=browser,
        attached=True,
    )


def warmup(page, humanizer) -> None:
    """建立初始鼠标位置与一次无害交互，避免首个动作从 (0,0) 起跳。"""
    try:
        vp = page.evaluate("() => [window.innerWidth, window.innerHeight]")
        w, h = (int(vp[0]), int(vp[1])) if vp else (1280, 800)
        humanizer.move_to(page, w * 0.5, h * 0.4, start=(w * 0.5, h * 0.45))
    except Exception:
        pass
