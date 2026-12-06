#!/usr/bin/env python
"""自检脚本：不需要浏览器、不需要网络，验证核心接线是否完好。

    python selftest.py

覆盖：配置解析 / 拟人轨迹 / 题库与错题注入 / 配额闸门 / 风控熔断。
"""
from __future__ import annotations

import os
import random
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from coursebot.config import Config, mini_yaml
from coursebot.guard import Guard
from coursebot.humanizer import Humanizer
from coursebot.navigator.mock import MockPage
from coursebot.scheduler import Gate
from coursebot.solver.decide import Solver
from coursebot.telemetry import Telemetry

PASS, FAIL = 0, 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


def _deep_merge(dst: dict, src: dict) -> dict:
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _deep_merge(dst[k], v)
        else:
            dst[k] = v
    return dst


# 自检用的固有基线配置。刻意不从 config.example.yaml 读：
# 那是给用户改的模板，改成什么不该影响自检结果。
_BASE_CFG = {
    "target_url": "https://TARGET_URL/login",
    "course_url": "https://TARGET_URL/course/COURSE_ID",
    "account_id": "ACCOUNT_ID",
    "course_id": "COURSE_ID",
    "paths": {"data_root": "data", "profile_root": "profiles"},
    "schedule": {
        "daily_task_limit": 8,
        "session_max_minutes": 35,
        "session_idle_minutes": [5, 15],
        "active_hours": [0, 24],
        "jitter_seconds": [0, 0],
    },
    "human": {
        "mouse_points": [18, 40],
        "click_offset_px": [3, 8],
        "typing_mean_ms": 120,
        "typing_sigma": 0.35,
        "read_pause_s": [1.5, 12.0],
        "error_rate": 0.05,
        "wrong_answer_rate": 0.05,
        "video_speed": [1.0, 1.3],
    },
    "solver": {
        "bank_path": "data/bank.sqlite3",
        "manual_queue": "data/manual_queue.jsonl",
        "llm": {"enabled": False, "min_confidence": 0.6},
    },
    "guard": {"console_patterns": ["risk", "captcha", "verify", "风控", "验证"]},
    "selectors": {"max_questions": 40},
}


def temp_cfg(tmp: str, overrides: dict = None) -> Config:
    """深合并覆盖到固有基线，写成 JSON 再加载（顺带覆盖 JSON 解析分支）。"""
    import copy
    import json

    raw = copy.deepcopy(_BASE_CFG)
    if overrides:
        _deep_merge(raw, overrides)
    path = os.path.join(tmp, "config.yaml")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(raw, fh, ensure_ascii=False, indent=2)
    return Config.load(path)


def main() -> int:
    tmp = tempfile.mkdtemp(prefix="coursebot-selftest-")
    try:
        print("\n[1] 配置解析")
        raw = mini_yaml("""
a: 1
b:
  c: [1, 2]
  d:
    - "x"
    - "y"
e: "s#t"
""")
        check("迷你解析器缩进", raw["b"]["c"] == [1, 2], raw)
        check("迷你解析器列表", raw["b"]["d"] == ["x", "y"], raw)
        check("注释不吞引号内容", raw["e"] == "s#t", raw)

        cfg = temp_cfg(tmp, {
            "paths": {"data_root": f"{tmp}/data"},
            "schedule": {"daily_task_limit": 2},
            "human": {"wrong_answer_rate": 1.0},
        })
        check("range 读取", cfg.getrange("human.read_pause_s") == (1.5, 12.0),
              cfg.getrange("human.read_pause_s"))
        check("list 读取", len(cfg.getlist("guard.console_patterns")) >= 5)
        check("占位检测", "account_id" in cfg.pending_placeholders())

        print("\n[2] 拟人化")
        page = MockPage(speed=0.0, seed=1)
        human = Humanizer(cfg, random.Random(1))
        human.move_to(page, 600, 400, start=(100, 100))
        check("鼠标轨迹采样点多于 10 步", page.mouse.moves > 10, page.mouse.moves)
        human.type_text(page, "hello", allow_typo=False)
        check("键盘输入落地", page.typed == "hello", page.typed)
        human.scroll_page(page, total=500)
        check("滚动分段", page.scrolls >= 3, page.scrolls)

        print("\n[3] 题库与错题注入")
        tele = Telemetry(os.path.join(tmp, "data"), "selftest", verbose=False)
        solver = Solver(cfg, tele, random.Random(2))
        q = "1+1 等于几？"
        opts = ["2", "3", "4", "5"]
        solver.bank.save(q, "2", opts)
        d1 = solver.decide(q, opts)
        check("题库命中", d1.source == "bank" and d1.correct_index == 0, d1.as_dict())
        check("错题注入生效", d1.mistaken and d1.index != d1.correct_index, d1.as_dict())
        check("错题不写库", solver.bank.lookup(q, opts) == "2")

        cfg2 = temp_cfg(tmp, {
            "paths": {"data_root": f"{tmp}/data2"},
            "human": {"wrong_answer_rate": 0.0},
            "solver": {"bank_path": f"{tmp}/bank2.sqlite3"},
        })
        solver2 = Solver(cfg2, tele, random.Random(3))
        solver2.bank.save(q, "2", opts)
        d2 = solver2.decide(q, opts)
        check("零错题率时答案正确", not d2.mistaken and d2.index == 0, d2.as_dict())

        d3 = solver2.decide("从未见过的题目", ["A", "B"])
        check("未知题进人工队列", d3.source == "manual", d3.as_dict())
        check("人工队列有落盘", os.path.exists(solver2.manual_path))

        print("\n[4] 配额闸门")
        gate = Gate(cfg, tele, os.path.join(tmp, "state.json"))
        check("初始配额", gate.quota_left() == 2, gate.quota_left())
        gate.consume("t1")
        gate.consume("t2")
        check("配额耗尽", gate.quota_exhausted() and not gate.can_work())
        gate2 = Gate(cfg, tele, os.path.join(tmp, "state.json"))
        check("状态跨进程持久", gate2.quota_left() == 0, gate2.quota_left())

        print("\n[5] 风控熔断")
        guard = Guard(cfg, tele)
        clean = guard.check(MockPage(speed=0.0))
        check("干净环境通过", clean.ok, clean.reasons)

        class LeakyPage(MockPage):
            def evaluate(self, js, arg=None):
                if "/*CB:FINGERPRINT*/" in js:
                    return {"webdriver": True, "hasFocus": True, "plugins": 5,
                            "chromeRuntime": True, "leaks": ["__playwright"]}
                return super().evaluate(js, arg)

        bad = guard.check(LeakyPage(speed=0.0))
        check("webdriver 标记被拦下", not bad.ok and any("webdriver" in r for r in bad.reasons), bad.reasons)

        class CdpPage(MockPage):
            def evaluate(self, js, arg=None):
                if "/*CB:CDPLEAK*/" in js:
                    return {"stack": "at pptr:...", "hits": ["stack:pptr:"]}
                return super().evaluate(js, arg)

        cdp = guard.check(CdpPage(speed=0.0))
        check("CDP 泄漏被拦下", not cdp.ok and any("cdp_leak" in r for r in cdp.reasons), cdp.reasons)

        check("连续失败触发停机", [guard.record_result(False, "x") for _ in range(3)][-1] is True)

        print("\n[6] 选择器探测分析")
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
        from probe import analyze as probe_analyze

        payload = {
            "url": "https://studyvideoh5.zhihuishu.com/stuStudy?courseId=1",
            "title": "智慧树",
            "videos": [{"tag": "video", "parent": "div.videoArea", "duration": 812, "src": ""}],
            "classFreq": [
                {"cls": "clearfix", "count": 88, "sample": ""},
                {"cls": "video", "count": 42, "sample": "1.1 课程导论"},
                {"cls": "videoName", "count": 42, "sample": "1.1 课程导论"},
                {"cls": "time_icofinish", "count": 12, "sample": ""},
                {"cls": "playButton", "count": 3, "sample": ""},
                {"cls": "subject_describe", "count": 6, "sample": "下列哪项正确？"},
                {"cls": "subject_node", "count": 24, "sample": "A. 选项一"},
                {"cls": "yidun_popup", "count": 1, "sample": "请完成验证"},
            ],
            "overlays": [{"selector": "div.yidun_popup", "text": "请完成安全验证",
                          "hasVideo": False, "hasRadio": False}],
            "rowGroups": [{"parent": "div.catalogue", "child": "div.clearfix.video",
                           "n": 42, "sample": "1.1 课程导论"}],
            "doneHints": [{"cls": "time_icofinish", "count": 12}],
        }
        rep = probe_analyze(payload)
        sug = rep["suggested"]
        check("目录行取合成选择器", sug.get("task_row") == ".clearfix.video", sug.get("task_row"))
        check("标题选择器", sug.get("task_title") == ".videoName", sug.get("task_title"))
        check("播放按钮", sug.get("play_btn") == ".playButton", sug.get("play_btn"))
        check("题干/选项不混淆",
              sug.get("popup_question") == ".subject_describe" and sug.get("popup_option") == ".subject_node",
              (sug.get("popup_question"), sug.get("popup_option")))
        check("验证遮罩识别", sug.get("suspend_overlay") == ".yidun_popup", sug.get("suspend_overlay"))
        empty = probe_analyze({"classFreq": [], "videos": []})
        check("空页面给出提醒", bool(empty["warnings"]), empty["warnings"])

        from probe import is_player_page

        login_page = {"url": "https://login.zhihuishu.com/?origin=zhs",
                      "videos": [{"duration": 10, "w": 420, "h": 240}]}
        check("登录页宣传片不算播放页", not is_player_page(login_page))
        study_page = {"url": "https://studyvideoh5.zhihuishu.com/stuStudy?courseId=1",
                      "videos": [{"duration": 812, "w": 900, "h": 500}]}
        check("播放页 URL 命中", is_player_page(study_page))
        big_unknown = {"url": "https://foo.example/x",
                       "videos": [{"duration": 1500, "w": 1000, "h": 560}]}
        check("大尺寸长视频也算播放页", is_player_page(big_unknown))
        landing = {"url": "https://studyvideoh5.zhihuishu.com/stuStudy?recruitAndCourseId=ab",
                   "videos": [], "classFreq": []}
        check("课程落地页(0 视频)不算播放页", not is_player_page(landing))

        print("\n[7] 弹题解析")
        from coursebot.navigator.web import WebAdapter as _WA

        items = [{"text": "乔治 · 比斯尔"}, {"text": "洛克菲勒"}, {"text": "诺贝尔"}, {"text": "福特"}]
        idx = _WA._correct_index_from_body("回答错误 正确答案：B", items)
        check("字母形式的正确答案", idx == 1, idx)
        idx = _WA._correct_index_from_body("正确答案：洛克菲勒", items)
        check("原文形式的正确答案", idx == 1, idx)
        idx = _WA._correct_index_from_body("正确答案：洛克菲勒（石油大王）", items)
        check("原文带补充说明", idx == 1, idx)
        idx = _WA._correct_index_from_body("回答正确", items)
        check("无答案时返回 None", idx is None, idx)

        print(f"\n{'=' * 46}\n  通过 {PASS} / 失败 {FAIL}\n{'=' * 46}")
        return 0 if FAIL == 0 else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
