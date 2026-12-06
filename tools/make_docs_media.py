#!/usr/bin/env python
"""生成 README 配图：把真实运行输出渲染成终端风格 PNG。

为什么用渲染而不是截图：
  * 截图会带上你的课程名、账号、courseId —— 公开仓库不合适
  * 渲染用同一份真实输出，只把课程标题替换成「第 N 节 …」

用法：
    python tools\\make_docs_media.py
产物：
    docs/media/doctor.png      体检输出
    docs/media/go-check.png    一键入口 7 步
"""
from __future__ import annotations

import os
import sys

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "docs", "media")

BG = (30, 30, 30)
BAR = (45, 45, 45)
FG = (220, 220, 220)
DIM = (140, 140, 140)
OK = (106, 209, 106)
WARN = (230, 190, 90)
HEAD = (95, 200, 230)
WHITE = (245, 245, 245)

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\msyhl.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\Deng.ttf",
]


def pick_font(size: int) -> ImageFont.FreeTypeFont:
    for p in FONT_CANDIDATES:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    return ImageFont.load_default()


def color_for(line: str):
    s = line.strip()
    if s.startswith("[√]") or s.startswith("[✓]") or "✅" in s or s.startswith("结果：全部通过"):
        return OK
    if s.startswith("[×]") or s.startswith("[✗]") or "→" in s:
        return WARN
    if s.startswith("──") or s.startswith("══") or s.startswith("═══"):
        return HEAD
    if "coursebot" in s and "一键" in s:
        return WHITE
    if s.startswith("[boot]"):
        return DIM
    return FG


# 微软雅黑没有 ✓ ✅ ✗ → 等字形，渲染前替换成等宽可显示的符号
GLYPH_SUB = {
    "✓": "√",
    "✅": "√",
    "✗": "×",
    "❌": "×",
    "→": "->",
    "…": "...",
}


def _sub(text: str) -> str:
    for k, v in GLYPH_SUB.items():
        text = text.replace(k, v)
    return text


def render(lines, path: str, title: str, width: int = 1080, size: int = 21) -> str:
    font = pick_font(size)
    title_font = pick_font(size - 3)
    pad = 26
    line_h = int(size * 1.62)
    bar_h = 44
    height = bar_h + pad * 2 + line_h * len(lines)

    img = Image.new("RGB", (width, height), BG)
    d = ImageDraw.Draw(img)

    # 标题栏
    d.rectangle([0, 0, width, bar_h], fill=BAR)
    for i, c in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
        cx = 20 + i * 22
        d.ellipse([cx, bar_h // 2 - 7, cx + 14, bar_h // 2 + 7], fill=c)
    d.text((width // 2 - 60, bar_h // 2 - 12), title, font=title_font, fill=DIM)

    y = bar_h + pad
    for line in lines:
        shown = _sub(line)
        d.text((pad, y), shown, font=font, fill=color_for(shown))
        y += line_h

    os.makedirs(os.path.dirname(path), exist_ok=True)
    img.save(path, "PNG", optimize=True)
    return path


DOCTOR = [
    "",
    "══ coursebot 体检 ══",
    "",
    "  [✓] 浏览器连接正常（http://127.0.0.1:9222）",
    "  [✓] 已登录（https://studyvideoh5.zhihuishu.com/stuStudy?...）",
    "  [✓] 目录 58 节，已完成 6 节，待学 52 节",
    "      选择器 task_row = .clearfix.video",
    "      ✅ 第 1 节 …                          00:01:38",
    "      ✅ 第 2 节 …                          00:07:51",
    "      ✅ 第 3 节 …                          00:09:51",
    "      ✅ 第 4 节 …                          00:15:11",
    "      ✅ 第 5 节 …                          00:08:16",
    "  [✓] 播放器就绪：113.0s，当前 8.0s，播放中",
    "  [✓] 无验证码浮层",
    "",
    "结果：全部通过，可以开始刷课",
    "",
]

GO_CHECK = [
    "",
    "  coursebot  一键启动",
    "  ─────────────────────────────",
    "",
    "── [1/7] 定位 Python ──────────────────────────────",
    "   C:\\Python312\\python.exe  (v3.12)",
    "",
    "── [2/7] 检查浏览器驱动 ────────────────────────────",
    "   playwright 已安装",
    "",
    "── [3/7] 准备浏览器 ────────────────────────────────",
    "   已就绪：Chrome/131.0.6778.86",
    "",
    "── [4/7] 等你登录并进入课程 ────────────────────────",
    "   浏览器里如果还没登录：扫码登录",
    "   登录后点进要刷的课，展开章节目录，点开第一节视频",
    "   [boot] 已登录：https://studyvideoh5.zhihuishu.com/stuStudy?...",
    "   [boot] 当前已经在播放页，跳过跳转",
    "",
    "── [5/7] 体检 ──────────────────────────────────────",
    "   结果：全部通过，可以开始刷课",
    "",
    "── [6/7] 试跑一节（验证真的能播完）─────────────────",
    "   [section_opened] task=r000",
    "   [video_end] task=r000",
    "   [task_end] task=r000 ok=True",
    "   这一节跑通了",
    "",
    "── [7/7] 接下来 ────────────────────────────────────",
    "   想继续刷，二选一：",
    "      持续跑：  .\\auto.ps1 -Loop",
    "      只跑一轮：.\\auto.ps1",
    "",
]


def main() -> int:
    a = render(DOCTOR, os.path.join(OUT_DIR, "doctor.png"), "coursebot doctor")
    b = render(GO_CHECK, os.path.join(OUT_DIR, "go-check.png"), "coursebot go.ps1 -Check")
    print(f"ok  {a}")
    print(f"ok  {b}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
