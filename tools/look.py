#!/usr/bin/env python
"""现场检查：附着到已开着的 Chrome，打印播放器状态 / 目录前几行 / 浮层。

不修改任何东西，纯只读。排查「视频没播完就返回」「目录没扫到」时用。

    python tools\\inspect.py --cdp http://127.0.0.1:9222
    python tools\\inspect.py --rows 5
"""
from __future__ import annotations

import argparse
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, _HERE)

VIDEO_JS = """() => {
  const out = [];
  document.querySelectorAll('video').forEach((v) => {
    out.push({
      t: Math.round((v.currentTime || 0) * 10) / 10,
      d: isFinite(v.duration) ? Math.round(v.duration * 10) / 10 : null,
      paused: !!v.paused,
      ended: !!v.ended,
      rate: v.playbackRate,
      muted: !!v.muted,
      src: (v.currentSrc || '').slice(-60)
    });
  });
  return out;
}"""

ROWS_JS = """(n) => [...document.querySelectorAll('.clearfix.video')].slice(0, n).map((r) => ({
  txt: (r.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 60),
  done: !!r.querySelector('.time_icofinish'),
  half: !!r.querySelector('.time_ico_half'),
  cls: (typeof r.className === 'string' ? r.className : '')
}))"""

STATE_JS = """() => ({
  url: location.href,
  title: document.title,
  ready: document.readyState,
  dialogs: [...document.querySelectorAll('.el-dialog__wrapper')]
      .filter((d) => d.offsetWidth > 0)
      .map((d) => (d.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 50)),
  yidun: document.querySelectorAll('.yidun_popup, .yidun_modal').length
})"""


def main() -> int:
    ap = argparse.ArgumentParser(description="只读现场检查")
    ap.add_argument("--cdp", default="http://127.0.0.1:9222")
    ap.add_argument("--rows", type=int, default=3)
    ap.add_argument("--reload", action="store_true", help="先刷新页面再读（看平台有没有记进度）")
    ap.add_argument("--dialog", action="store_true", help="打印可见弹窗的 DOM 与按钮，用来找关闭方式")
    ap.add_argument("--html-out", default="", help="把弹窗完整 HTML 写到文件，便于细看")
    ap.add_argument("--audit", action="store_true",
                    help="核对目录是否完整：总行数 / 章节构成 / 重复标题（确认不会漏掉视频）")
    args = ap.parse_args()

    from coursebot.browser import attach

    sess = attach(args.cdp)
    try:
        page = sess.page
        if args.reload:
            print("[look] 刷新页面……")
            page.reload(wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(4000)
        state = page.evaluate(STATE_JS)
        print(f"\nURL    {state['url']}")
        print(f"TITLE  {state['title']}   ready={state['ready']}  frames={len(page.frames)}")
        print(f"易盾浮层={state['yidun']}   可见弹窗={state['dialogs']}")

        vids = page.evaluate(VIDEO_JS)
        print(f"\n[视频] {len(vids)} 个（主文档）")
        for v in vids:
            print(f"   t={v['t']}/{v['d']}  paused={v['paused']} ended={v['ended']} "
                  f"rate={v['rate']} muted={v['muted']}")

        # 播放器可能在 iframe 里：逐 frame 看一遍
        try:
            frames = list(page.frames)
        except Exception:
            frames = []
        if len(frames) > 1:
            print(f"\n[iframe] 共 {len(frames)} 个 frame")
            for i, fr in enumerate(frames):
                try:
                    fv = fr.evaluate(VIDEO_JS)
                except Exception:
                    fv = None
                tag = f"#{i} {fr.url[:70]}"
                if fv is None:
                    print(f"   {tag}  ← 跨域读不到")
                    continue
                if not fv:
                    print(f"   {tag}  ← 没有 video")
                    continue
                for v in fv:
                    print(f"   {tag}")
                    print(f"      t={v['t']}/{v['d']} paused={v['paused']} rate={v['rate']} src=…{v['src']}")

        rows = page.evaluate(ROWS_JS, args.rows)
        print(f"\n[目录前 {len(rows)} 行]")
        for r in rows:
            mark = "✅完成" if r["done"] else ("◐半对勾" if r["half"] else "　")
            print(f"   {mark}  {r['txt']}")

        if args.dialog:
            dlg = page.evaluate("""() => {
              const out = [];
              document.querySelectorAll('.el-dialog__wrapper').forEach((w) => {
                if (!w.offsetWidth && !w.offsetHeight) return;
                const btns = [...w.querySelectorAll('button, .el-dialog__headerbtn, span[class*=close], i[class*=close]')]
                  .map((b) => ({tag: b.tagName.toLowerCase(),
                                cls: (typeof b.className === 'string' ? b.className : ''),
                                txt: (b.innerText || '').trim().slice(0, 20)}));
                out.push({
                  cls: (typeof w.className === 'string' ? w.className : ''),
                  html: (w.innerHTML || '').replace(/\\s+/g, ' ').slice(0, 2600),
                  btns: btns
                });
              });
              return out;
            }""")
            print(f"\n[可见弹窗] {len(dlg)} 个")
            for d in dlg:
                print(f"\n  wrapper: {d['cls']}")
                print(f"  buttons: {d['btns']}")
                print(f"  html: {d['html'][:400]}")
            if args.html_out and dlg:
                full = page.evaluate("""() => {
                  const w = [...document.querySelectorAll('.el-dialog__wrapper')]
                    .filter((x) => x.offsetWidth || x.offsetHeight)[0];
                  return w ? w.innerHTML : '';
                }""")
                with open(args.html_out, "w", encoding="utf-8") as fh:
                    fh.write(full or "")
                print(f"\n[look] 完整弹窗 HTML → {args.html_out}（{len(full or '')} 字符）")

        if args.audit:
            audit = page.evaluate("""() => {
              const rows = [...document.querySelectorAll('.clearfix.video')];
              const titles = rows.map((r) => (r.innerText || '').replace(/\\s+/g, ' ').trim());
              const uniq = new Set(titles);
              // 按 DOM 顺序统计每章小节数
              const chapters = [];
              let cur = null;
              document.querySelectorAll('.catalogue_title3, .clearfix.video').forEach((el) => {
                const t = (el.innerText || '').replace(/\\s+/g, ' ').trim();
                if (/^第[一二三四五六七八九十]+章/.test(t)) {
                  cur = {name: t.slice(0, 10), n: 0};
                  chapters.push(cur);
                } else if (el.classList.contains('video') && cur) {
                  cur.n += 1;
                }
              });
              const wrap = [...document.querySelectorAll('.el-scrollbar__wrap')]
                  .find((w) => w.querySelector('.clearfix.video'));
              return {
                total: rows.length,
                unique: uniq.size,
                dup: titles.length - uniq.size,
                chapters: chapters,
                sumChapters: chapters.reduce((a, c) => a + c.n, 0),
                scrollH: wrap ? Math.round(wrap.scrollHeight) : null,
                clientH: wrap ? Math.round(wrap.clientHeight) : null
              };
            }""")
            print("\n[目录完整性]")
            print(f"  总行数      {audit['total']}")
            print(f"  去重标题数  {audit['unique']}（重复 {audit['dup']}）")
            print(f"  章节数      {len(audit['chapters'])}")
            for c in audit["chapters"]:
                print(f"     {c['name']:<8} {c['n']:>2} 节")
            print(f"  分章合计    {audit['sumChapters']}  "
                  f"{'✓ 与总行数一致' if audit['sumChapters'] == audit['total'] else '✗ 与总行数不一致，可能折叠了章节'}")
            print(f"  面板可滚动  scrollHeight={audit['scrollH']} / clientHeight={audit['clientH']}"
                  f"  —— 滚动不影响枚举（一次 querySelectorAll 取全部行）")
        return 0
    finally:
        sess.close()


if __name__ == "__main__":
    raise SystemExit(main())
