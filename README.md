# coursebot

<!-- CI 徽章，用户名已填 -->
[![CI](https://github.com/Tryshi/coursebot/actions/workflows/ci.yml/badge.svg)](https://github.com/Tryshi/coursebot/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue.svg)]()
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-lightgrey.svg)]()

面向「课程平台视频 + 小节测验」的**浏览器层自动化流水线**。不碰接口、不改数据，全部通过真实的鼠标点击与真实播放完成，因此平台侧看到的是一个正常学习的页面。

默认附带 **智慧树（zhihuishu.com）** 预设，该平台的选择器已在真实课程上逐项校准。

```
弹窗吞点击   ✅ 自动 ESC 关闭
切节不换源   ✅ 点行本身 + 时长对齐校验
播放头停末尾 ✅ 强制回 0
切节后暂停   ✅ JS play → 点画面 → 点控制条
课中弹题     ✅ 作答 / 答错按正确答案改选 / 关窗 / 续播
进度被折算   ✅ 锁 1.0 倍速
```

## 长什么样

一条命令看状态，全绿就说明能跑：

![体检](docs/media/doctor.png)

一键启动的 7 步流程：

![一键启动](docs/media/go-check.png)

---

## 特性

| 能力 | 说明 |
|---|---|
| **独立浏览器，脚本可断** | 浏览器由 `tools/open_chrome.ps1` 以调试端口启动，任何脚本崩溃/重启都不影响登录态与页面 |
| **选择器探测** | `tools/probe.py` 把 DOM 压成 class 频次表，30 秒看清「哪一行是目录、哪个是播放键」 |
| **一键校准** | `tools/bootstrap.py` 等登录 → 打开课程 → 抓选择器 → 写回配置 |
| **拟人化输入** | 贝塞尔鼠标轨迹、对数正态按键间隔、阅读停顿、分段滚动、错字退格 |
| **课中弹题处理** | 读题干/选项 → 作答 → 答错读「正确答案」改选 → 关闭弹窗 → 恢复播放 |
| **风控自检** | `navigator.webdriver`、CDP 泄漏、页面焦点、验证码遮罩、连续失败，命中即熔断 |
| **节律控制** | 每日上限 / 单次会话时长 / 活跃时段 / 起始抖动，状态跨进程持久 |
| **可观测** | 全流程 JSONL 事件流 + 失败截图 + DOM 快照 |

---

## 工作原理

```
┌──────────────────────────────────────────────────────────────┐
│ tools/open_chrome.ps1                                        │
│   chrome.exe --remote-debugging-port=9222                    │
│              --user-data-dir=profiles/<账号>                  │
│   ↳ 独立进程，登录态常驻，脚本退出不影响                        │
└───────────────────────────┬──────────────────────────────────┘
                            │ CDP 附着
┌───────────────────────────▼──────────────────────────────────┐
│ run.py                                                       │
│  1 dismiss_overlays()   关掉铺满全屏的 Element UI 弹窗         │
│  2 list_tasks()         一次 evaluate 取回全部目录行           │
│  3 _open_section(i)     点行 → 时长对齐校验 → 播放头回 0       │
│  4 _ensure_playing()    JS play → 点画面中心 → 点控制条        │
│  5 轮询 currentTime     暂停就续播，卡住 6 次放弃              │
│  6 _handle_quiz()       弹题作答 → 关窗 → 续播                │
│  7 等真 ended            没触发就再点播放，最多 5 轮             │
└───────────────────────────┬──────────────────────────────────┘
                            │
┌───────────────────────────▼──────────────────────────────────┐
│ guard.py      指纹 / CDP / 焦点 / 遮罩 → 熔断                 │
│ scheduler.py  每日配额 / 会话时长 / 时段 → 闸门                │
│ telemetry.py  events.jsonl / 截图 / 快照                      │
└──────────────────────────────────────────────────────────────┘
```

细节见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

---

## 快速开始

### 环境

- Windows 10/11 + 已安装的 Chrome
- Python 3.10+（脚本会自动在 PATH、`py` 启动器、常见安装目录里找；CI 覆盖 3.10 / 3.12）

### 一条命令跑起来

```powershell
git clone https://github.com/Tryshi/coursebot.git
cd coursebot
.\go.ps1
```

就这一条。它会依次：找 Python → 缺依赖就装（约 300MB）→ 开独立 Chrome → 等你扫码并点进课程 → 体检 → 试跑一节。

你唯一要做的事：**在弹出来的浏览器里扫码登录、点进课程、点开第一节视频**。其它它自己来。

```powershell
.\go.ps1              # 首次：走完就停
.\go.ps1 -Loop        # 首次 + 直接进入无人值守
.\go.ps1 -Check       # 只体检，不播放任何视频
.\go.ps1 -Shortcut    # 在桌面放个快捷方式，以后双击即可
```

若 PowerShell 拦截脚本：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\go.ps1
```

### 之后每天怎么用

```powershell
.\auto.ps1 -Loop      # 自己检查浏览器、自己刷、出事自己停
```

或者直接双击桌面的 `coursebot` 快捷方式（`.\go.ps1 -Shortcut` 生成）。

### 想手动分步（调试 / 换平台时）

```powershell
.\tools\open_chrome.ps1                 # ① 独立 Chrome（调试端口 9222）
python tools\bootstrap.py --apply       # ② 等登录 → 开课程 → 抓选择器 → 写回配置
python tools\doctor.py                  # ③ 体检：目录/播放器/验证码，全绿就稳了
.\start.ps1 -Real -Cdp http://127.0.0.1:9222 -Config configs\zhihuishu.yaml -Once   # ④ 试跑一节
.\start.ps1 -Real -Cdp http://127.0.0.1:9222 -Config configs\zhihuishu.yaml         # ⑤ 全量
```

### 遇到问题先跑体检

```powershell
python tools\doctor.py
```

```
══ coursebot 体检 ══

  [✓] 浏览器连接正常（http://127.0.0.1:9222）
  [✓] 已登录（https://studyvideoh5.zhihuishu.com/stuTask?…）
  [✓] 目录 58 节，已完成 5 节，待学 53 节
  [✓] 播放器就绪：88.2s，当前 8.0s，播放中
  [✓] 无验证码浮层

结果：全部通过，可以开始刷课
```

有一项打叉，按它下面 `→` 的提示处理即可。

---

## 命令一览

| 命令 | 作用 |
|---|---|
| **`.\go.ps1`** | **一键：装依赖 → 开浏览器 → 等登录 → 体检 → 试跑一节** |
| `.\go.ps1 -Loop` | 上面全做完，直接进入无人值守 |
| `.\go.ps1 -Check` | 只做检查，不播放 |
| `.\go.ps1 -Shortcut` | 桌面生成快捷方式 |
| `.\auto.ps1 -Loop` | 无人值守循环（浏览器断了会自己拉起） |
| `.\auto.ps1 -DryRun` | 只检查环境 |
| `python tools\doctor.py` | 体检：浏览器 / 登录 / 目录 / 播放器 / 验证码 |
| **`.\tools\watch.ps1`** | **实时监视面板：进程 / 进度 / 当前小节 / 最近事件，每 5 秒刷新** |
| `python tools\status.py` | 上面面板的单次输出（脚本里调用） |
| `python tools\overlay_check.py` | 排查「验证码误报」：逐个元素标明真拦截还是隐藏空壳 |
| `python tools\look.py --rows 5 --reload` | 只读查看：每节完成度与播放进度 |
| `python tools\look.py --audit` | 核对目录完整性：总行数 / 分章构成 / 重复标题 |
| `.\start.ps1 -SelfTest` | 36 项自检（不需要浏览器） |
| `.\start.ps1 -Install` | 单独安装 playwright / patchright / chrome |
| `.\start.ps1 -Real -Cdp URL -Config file` | 手动分步跑 |
| `python tools\probe.py --cdp URL --auto` | 自动等待播放页并抓选择器 |
| `python tools\bootstrap.py --apply` | 等登录 → 开课程 → 抓选择器 → 写回配置 |
| `python tools\click_test.py --index 2` | 逐个候选元素试点击，找出真正能切节的节点 |
| `python tools\tabs.py` | 列出所有标签页，排查句柄失效 |
| `Ctrl + C` | 停止当前这一轮（详见下面「停止与清理」） |

---

## 停止与清理

随时可以停，**不会损坏进度**：平台按已播时长记账，下次进去从记录位置继续（日志里 `section_opened pos=361.2` 就是恢复点）。

### 三层，从轻到重

| 想停什么 | 怎么做 |
|---|---|
| 正在跑的那一轮 | 在它的窗口按 `Ctrl + C`，或直接关掉窗口 |
| 不确定有没有残留进程 | 先查，再按下面命令杀 |
| 连浏览器一起收工 | 关那个 Chrome 窗口，或用下面的命令 |

### 查残留

```powershell
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
  Where-Object { $_.CommandLine -match 'run\.py|auto\.ps1|bootstrap\.py' } |
  Select-Object ProcessId, CommandLine
```

### 杀掉刷课进程（不影响其他 Python）

```powershell
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
  Where-Object { $_.CommandLine -match 'coursebot-auto' -and $_.CommandLine -match 'run\.py|bootstrap\.py' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force; "已停止 $($_.ProcessId)" }
```

### 关掉专用浏览器

```powershell
Get-CimInstance Win32_Process -Filter "Name='chrome.exe'" |
  Where-Object { $_.CommandLine -like '*coursebot-auto\profiles*' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
```

只关 `--user-data-dir=profiles\<账号>` 这一个实例，**不动你日常用的 Chrome**。登录态留在 profile 里，下次重开还在。

### 确认停干净

```powershell
Get-Process python -ErrorAction SilentlyContinue | Select-Object Id,CPU
python tools\doctor.py        # 页面还会不会自己动
```

### 两种更温和的停法

| 想要 | 做法 |
|---|---|
| 做完当前这节再停 | 什么都不用做，`task_end` 之后到 `gate_stop`（单次会话 35 分钟上限）会自动停 |
| 今天先不刷 | 直接关浏览器窗口；明天 `.\tools\open_chrome.ps1` + `.\auto.ps1 -Loop` 接着来 |

### 装了计划任务的话

```powershell
schtasks /query  /tn coursebot
schtasks /delete /tn coursebot /f
```

一句话记住：**`Ctrl + C` 停刷课，关 Chrome 窗口停浏览器，两个都不做它就一直在跑。**

---

## 配置

提交版配置在 `configs/zhihuishu.yaml`（`course_url` 是占位符）。**你个人的真实值放 `config.local.yaml`**，它会被自动合并进来，且已被 `.gitignore` 排除，不会被推上去：

```yaml
# config.local.yaml —— 自己建，不提交
course_url: "https://.../stuStudy?recruitAndCourseId=<你的课程id>"
course_id: "<你的课程id>"

human:
  video_speed: [1.5, 1.5]   # 平台支持就在本地开，别改提交版
```

合并顺序：`configs/zhihuishu.yaml` → `config.local.yaml` → 环境变量（`CB_TARGET_URL` / `CB_ACCOUNT_ID` / `CB_COURSE_ID`）。

主配置里几个关键项：

```yaml
login:
  mode: "none"            # none=复用已登录浏览器；manual=等你扫码

schedule:
  daily_task_limit: 6     # 一天最多几节，别调大
  session_max_minutes: 35
  active_hours: [9, 23]
  jitter_seconds: [30, 600]

human:
  video_speed: [1.0, 1.0] # 平台支持就填 1.5；脚本会点它自带的倍速控件
  quiz_think_s: [2.0, 4.5]# 课中弹题的思考时长（弹题挡着播放，别太长）
  wrong_answer_rate: 0.06 # 故意答错比例，全对是最大特征

solver:
  llm:
    enabled: false        # 可选：接 OpenAI 兼容接口来答测验题
    base_url: "https://.../v1/chat/completions"
    model: "..."
    api_key_env: "LLM_API_KEY"
```

**关于倍速**：脚本优先点播放器自带的倍速控件（按文本找「1.5」那一项，不写死 class），点不到才退回改 `playbackRate`。日志里 `speed_set via=ui` 表示走的是平台控件，`via=js` 是兜底。

选择器全部集中在 `selectors:` 段，平台改版只改这里。

---

## 支持新的平台

1. 复制 `configs/zhihuishu.yaml`
2. `python tools\probe.py --url <该平台课程页>` 抓选择器
3. 实现 `coursebot/navigator/base.py` 的四个方法（`prepare` / `list_tasks` / `run_task` / `is_suspended`）
4. 在 `app._make_adapter()` 里按 `cfg.get("platform")` 分发

平台差异只应存在于适配器与配置，不要改 `humanizer` / `guard` / `scheduler`。

---

## 已知限制

| 限制 | 说明 |
|---|---|
| **必须 1.0 倍速** | 平台按「有效观看时长」记账，倍速播放会被折算（实测 1.27x 播完 98s 只认 73%） |
| **登录会过期** | cookie 有效期通常几天到几周，过期后需要人工扫码 |
| **验证码只能停** | 出现滑块/人脸核验时 `guard` 主动熔断，不做对抗 |
| **平台改版要重抓** | `tasks_listed total=0` 或 `section_switch_failed` 时重跑 `probe.py`，约 30 秒 |
| **仅 Windows 脚本** | 核心 Python 跨平台，`start.ps1` / `auto.ps1` 是 Windows 版 |

---

## 目录结构

```
coursebot/
├── go.ps1                    ★ 一键入口（装依赖 → 开浏览器 → 等登录 → 体检 → 试跑）
├── auto.ps1                  无人值守守护
├── start.ps1                 分步启动器（自检 / 模拟 / 真实）
├── run.py                    入口
├── selftest.py               36 项自检，无需浏览器
├── config.example.yaml       通用配置模板
├── configs/zhihuishu.yaml    智慧树预设
├── tools/
│   ├── open_chrome.ps1       独立 Chrome（调试端口）
│   ├── find_python.ps1       通用 Python 发现
│   ├── doctor.py             体检：浏览器 / 登录 / 目录 / 播放器 / 验证码
│   ├── watch.ps1             实时监视面板（每 5 秒刷新）
│   ├── status.py             面板数据源，可单独运行
│   ├── overlay_check.py      排查验证码误报（空壳节点 vs 真拦截）
│   ├── make_docs_media.py    用真实输出渲染 README 配图（脱敏）
│   ├── probe.py              选择器探测
│   ├── bootstrap.py          等登录 → 抓选择器 → 写回配置
│   ├── look.py               只读查看完成度与进度
│   ├── click_test.py         点击目标实验
│   └── tabs.py               标签页排查
├── coursebot/
│   ├── config.py             配置加载（YAML / JSON / 内置迷你解析器）
│   ├── humanizer.py          鼠标 / 键盘 / 滚动 / 停顿
│   ├── guard.py              风控自检与熔断
│   ├── browser.py            launch / attach(CDP)
│   ├── scheduler.py          配额 / 时段 / 会话
│   ├── telemetry.py          事件流 / 截图 / 快照
│   ├── solver/               题库 / LLM / 决策 / 错题注入
│   └── navigator/            适配器（base / mock / web）
├── .github/workflows/ci.yml  每次 push 自动跑自检 + 模拟
├── docs/ARCHITECTURE.md      13 个真实坑的原理与修法
└── docs/media/               README 配图（真实输出脱敏渲染）
```

---

## 贡献

```powershell
python selftest.py          # 36 项自检，必须全绿
python run.py --simulate    # 模拟全流程，不需要浏览器
```

- 改平台相关逻辑 → 只动 `coursebot/navigator/` 和 `configs/`
- 改选择器 → 只动 `selectors:` 段，不要改代码
- **编辑 `.ps1` 后必须保存为「UTF-8 with BOM」**：Windows PowerShell 5.1 会按 ANSI 读取无 BOM 文件，中文注释会导致语法错误（CI 会拦这个）

---

## License

MIT，见 [LICENSE](LICENSE)。
