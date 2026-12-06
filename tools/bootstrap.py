#!/usr/bin/env python
"""一键接管：等你登录 → 自动打开课程页 → 抓选择器 → 自动写回配置。

配合 tools\\open_chrome.ps1 使用：

    .\\tools\\open_chrome.ps1                     # 弹出独立 Chrome
    python tools\\bootstrap.py --apply            # 你只管扫码，剩下它做

它做四件事：
  1. 附着到 9222 调试端口（浏览器不会被关闭）；
  2. 轮询 URL，直到你完成登录；
  3. 自动打开 config 里的 course_url；
  4. 等播放器出现 → 抓选择器 → 写回 configs/zhihuishu.yaml（--apply）。

参数：
    --cdp            调试端口，默认 http://127.0.0.1:9222
    --config         要写入的配置，默认 configs/zhihuishu.yaml
    --course-url     覆盖配置里的 course_url
    --login-timeout  等你登录的秒数，默认 1500
    --player-timeout 等播放器出现/就绪的秒数，默认 180
    --apply          抓到后写回配置（会先备份 .bak）
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from typing import Any, Dict, List, Optional

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, _ROOT)
sys.path.insert(0, _HERE)

from probe import ANALYZE_JS, _dump, gather, is_player_page  # noqa: E402

from coursebot.browser import attach  # noqa: E402
from coursebot.config import Config  # noqa: E402

_LOGIN_HINT = ("login", "passport", "cas.")


def live_page(sess):
    """挑一个「活着且不在登录页」的标签。

    登录过程中智慧树可能换页/新开标签，最初拿到的 page 句柄会失效，
    page.url 会一直冻在旧值上 —— 每个循环都要重新挑。
    """
    pages = []
    try:
        for ctx in sess.browser.contexts:
            pages.extend(ctx.pages)
    except Exception:
        pages = []
    if not pages:
        return sess.page
    for p in reversed(pages):
        try:
            u = (p.url or "").lower()
        except Exception:
            continue
        if not any(h in u for h in _LOGIN_HINT):
            return p
    return pages[-1]


def wait_login(sess, timeout: int) -> bool:
    deadline = time.time() + timeout
    last_note = 0.0
    print(f"[boot] 等你登录，最多 {timeout}s。扫码完成后自动继续……", flush=True)
    while time.time() < deadline:
        page = live_page(sess)
        try:
            url = page.url or ""
        except Exception:
            time.sleep(2)
            continue
        low = url.lower()
        if not any(h in low for h in _LOGIN_HINT):
            print(f"[boot] 已登录：{url[:110]}", flush=True)
            return True
        if time.time() - last_note > 20:
            last_note = time.time()
            print(f"[boot] 仍在 {low.split('?')[0][:80]} 等待扫码……", flush=True)
        time.sleep(2)
    return False


def wait_player(page, timeout: int) -> Optional[Dict[str, Any]]:
    deadline = time.time() + timeout
    last_note = 0.0
    start = time.time()
    hinted = False
    while time.time() < deadline:
        try:
            payload = page.evaluate(ANALYZE_JS) or {}
        except Exception as exc:
            print(f"[boot] 页面还没就绪（{type(exc).__name__}），3s 后重试", flush=True)
            time.sleep(3)
            continue
        vids = payload.get("videos") or []
        durs = [v.get("duration") or 0 for v in vids]
        if time.time() - last_note > 10:
            last_note = time.time()
            print(f"[boot] video={len(vids)} 最长={max(durs) if durs else 0}s  "
                  f"class数={len(payload.get('classFreq') or [])}", flush=True)
        if is_player_page(payload):
            return payload

        # 已经渲染出页面但还没播放器 → 大概率停在课程列表，提示用户点进去
        if not hinted and vids == [] and time.time() - start > 15:
            hinted = True
            print("\n[boot] 看到课程列表但没有播放器。", flush=True)
            print("[boot] 请在浏览器里点开你要刷的那门课 → 展开章节目录 → 点第一节视频。", flush=True)
            print("[boot] 我这边会一直等，视频一出现就自动抓取。\n", flush=True)
        time.sleep(3)
    return None


def apply_selectors(cfg_path: str, suggested: Dict[str, str]) -> List[str]:
    """只改 selectors 块里的关键行，保留原有注释和顺序。"""
    with open(cfg_path, "r", encoding="utf-8") as fh:
        lines = fh.read().splitlines()

    bak = cfg_path + ".bak"
    with open(bak, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")

    out: List[str] = []
    in_sel = False
    seen = set()
    sel_end_at = -1

    for ln in lines:
        if re.match(r"^selectors:\s*$", ln):
            in_sel = True
            out.append(ln)
            sel_end_at = len(out)
            continue
        if in_sel and re.match(r"^\S", ln):
            in_sel = False
        if in_sel:
            m = re.match(r"^(\s+)([A-Za-z_][A-Za-z0-9_]*):(.*)$", ln)
            if m and m.group(2) in suggested:
                key, indent, rest = m.group(2), m.group(1), m.group(3)
                comment = ""
                if "#" in rest:
                    comment = "  " + rest[rest.index("#"):].strip()
                val = json.dumps(suggested[key], ensure_ascii=False)
                out.append(f"{indent}{key}: {val}{comment}")
                seen.add(key)
                sel_end_at = len(out)
                continue
        out.append(ln)

    missing = [(k, v) for k, v in suggested.items() if k not in seen]
    if missing and sel_end_at > 0:
        pad = "  "
        extra = [f"{pad}{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in missing]
        out[sel_end_at:sel_end_at] = extra

    with open(cfg_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(out) + "\n")
    return sorted(seen) + [f"{k}(新增)" for k, _ in missing]


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="一键接管：等登录 → 开课程 → 抓选择器 → 写回配置")
    ap.add_argument("--cdp", default="http://127.0.0.1:9222")
    ap.add_argument("--config", default=os.path.join("configs", "zhihuishu.yaml"))
    ap.add_argument("--profile", default="zhihuishu", help="产物目录名，默认 zhihuishu")
    ap.add_argument("--course-url", default="")
    ap.add_argument("--login-timeout", type=int, default=1500)
    ap.add_argument("--player-timeout", type=int, default=600)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--json", default="")
    args = ap.parse_args(argv)

    cfg = Config.load(args.config)
    course_url = args.course_url or cfg.get("course_url", "")
    if not course_url:
        print("配置里没有 course_url，也没有传 --course-url", file=sys.stderr)
        return 2

    print(f"[boot] 附着 {args.cdp}", flush=True)
    try:
        sess = attach(args.cdp)
    except Exception as exc:
        print(f"[boot] 附着失败：{exc}", file=sys.stderr)
        return 2

    try:
        if not wait_login(sess, args.login_timeout):
            print("[boot] 登录超时。重跑本脚本即可，登录态不会丢。", file=sys.stderr)
            return 4

        page = live_page(sess)
        # 已经停在播放页就不要跳走（智慧树 SPA 直接 goto 常会掉回列表页）
        already = False
        try:
            already = is_player_page(gather(page))
        except Exception:
            already = False

        if already:
            print("[boot] 当前已经在播放页，跳过跳转", flush=True)
        else:
            print(f"[boot] 打开课程页：{course_url[:110]}", flush=True)
            try:
                page.goto(course_url, wait_until="domcontentloaded", timeout=60000)
            except Exception as exc:
                print(f"[boot] 打开课程页失败：{type(exc).__name__}: {exc}", file=sys.stderr)
                return 5

        payload = wait_player(page, args.player_timeout)
        if not payload:
            print("[boot] 没等到播放器。确认课程页里有视频，或者手动点开第一节。", file=sys.stderr)
            return 6

        rep = _dump(cfg, args, payload)

        rows = rep.get("row_groups") or []
        print(f"[boot] 目录容器候选 {len(rows)} 个")
        for g in rows[:3]:
            print(f"       parent={g.get('parent')} child={g.get('child')} n={g.get('n')}")

        if args.json:
            with open(args.json, "w", encoding="utf-8") as fh:
                json.dump(rep, fh, ensure_ascii=False, indent=2)

        if args.apply:
            changed = apply_selectors(args.config, rep["suggested"])
            print(f"[boot] 已写回 {args.config}（备份 {os.path.basename(args.config)}.bak）")
            print(f"[boot] 更新了：{', '.join(changed)}")

        print("\n[boot] 完成。浏览器保持打开，下一步：")
        print(f"       .\\start.ps1 -Real -Config {args.config} -Once")
        return 0
    finally:
        try:
            sess.close()
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
