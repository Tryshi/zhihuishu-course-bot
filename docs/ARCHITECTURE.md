# 架构与原理

这份文档记录的是**在真实平台上踩过的坑**，而不是设计理想图。每个小节的标题都是先出现过的故障现象。

---

## 0. 为什么是「浏览器层」而不是「接口层」

| 方案 | 隐蔽性 | 说明 |
|---|---|---|
| 协议直接打接口 | ★★ | 需要逆向签名参数；**行为遥测全部缺失**，服务端一眼就能看出「没有滑动、没有焦点、没有心跳抖动」 |
| 无头浏览器 + 伪造指纹 | ★★★ | 伪造的 UA/Canvas/WebGL 一致性本身就是特征 |
| **真实 Chrome + 真实输入** | ★★★★★ | 平台看到的就是一个正常播放的页面 |

本项目选择第三种：不伪造任何指纹，只把「人该做的事」自动化。

---

## 1. 「登录完浏览器就消失」

**原因**：脚本自己 `launch_persistent_context()`，`finally` 里 `context.close()` 会把整个浏览器关掉。脚本出错 → 浏览器跟着死 → 登录态白费。

**方案**：浏览器与脚本解耦。

```powershell
# tools/open_chrome.ps1
chrome.exe --remote-debugging-port=9222 --user-data-dir=profiles\<账号>
```

```python
# coursebot/browser.py
browser = pw.chromium.connect_over_cdp("http://127.0.0.1:9222")
```

`Session.attached = True` 时，`close()` 只 `browser.close()`（对 CDP 连接而言是「断开」），进程不受影响。

---

## 2. 「登录页有个 10 秒视频，被误判成播放页」

`is_player_page()` 的判定必须是复合条件：

```python
if not videos:                      return False   # 必须真的有 <video>
if "stustudy" in url:              return True    # 或 URL 命中播放页
if duration >= 120 and w >= 300:   return True    # 或是大尺寸长视频
```

登录页那个 `duration=10` 的推广视频三条都不满足。

另外，播放器可能在 **iframe** 里，所以 `probe.gather()` 会遍历所有 frame 后合并结果：

```python
for fr in page.frames:
    payload = fr.evaluate(ANALYZE_JS)     # 跨域 frame 会抛异常，跳过
```

---

## 3. 「点目录完全没反应」

**原因**：智慧树会弹一个 `el-dialog__wrapper.dialog-warn`（课程提醒）。它：

- `position: fixed` 铺满全屏
- `show-close = false`，**没有关闭按钮**
- `body` 被加上 `el-popup-parent--hidden`

所有点击都落在 wrapper 上。真人点也一样被挡。

**方案**：`dismiss_overlays()`

```python
st = page.evaluate(OVERLAY_JS)      # {open: 可见 wrapper 数, locked: body 是否被锁}
if st["open"] or st["locked"]:
    page.keyboard.press("Escape")    # Element UI 默认 close-on-press-escape
```

判定用「可见性」而不是「存在性」：页面里可能残留隐藏的旧 wrapper，直接 `locator(sel).first` 会拿到隐藏的那个，导致 `is_visible()` 恒 false。`_visible_locator()` 遍历前 8 个匹配项找真正可见的。

---

## 4. 「点了 1.2，播的还是 1.1」

**原因**：点击目标错了。目录行结构：

```html
<div class="clearfix video">              ← 真正绑事件的节点
  <span class="cataloguediv-l">1.2</span>
  <div class="cataloguediv-c">石油文化的内涵 3% 00:07:51</div>
</div>
```

点 `.cataloguediv-c`（标题）不触发切换，必须点**行本身**。

另一个细节：目录有 58 行会滚动，`bounding_box()` 返回的是视口坐标，元素滚出视口后鼠标会点到空处。所以点击前先 `scroll_into_view_if_needed()`。

**校验**：`src` 可能不变（播放器已经停在这一节），所以用**标题里的时长**做身份确认：

```
标题「石油之诗 61% 00:09:51」→ 591 秒
播放器 duration = 591.3      → 差 0.3 秒 → 确认
```

---

## 5. 「换源后一秒就『播完』」

`currentTime` 直接等于 `duration`：

```js
if (v.currentTime >= v.duration - 2) v.currentTime = 0;   // PLAYHEAD_JS
```

---

## 6. 「切节后是暂停在 0 秒，点播放键没反应」

两个原因叠加：

1. 换源后播放器处于 `paused` 状态，需要主动启动
2. Chrome 的自动播放策略会拒绝无用户手势的 `video.play()`；而 `.vjs-play-control` 在控制条自动隐藏时点不到

**方案**：`_ensure_playing()` 三级兜底，日志里 `play_started how=?` 会告诉你是哪一级生效的：

```python
1) page.evaluate(PLAY_JS)                 # 直接调 video.play()
2) 点视频画面中心                          # 实测智慧树这里生效
3) page.locator(".vjs-play-control").click(force=True)
```

`_resume_playback()` 在此之上再加一次「轻微拖动播放头」——卡在某个时间点不动时，`currentTime += 0.3` 再 `play()` 比反复点按钮有效。

---

## 7. 「到末尾了，进度还是 73%」

`video.js` 播放到 `duration-1` 就停住，但**不触发 `ended` 事件**。平台的「本节完成」回调挂在 `ended` 上，所以进度不涨。

**方案**：不主动退出，进入末尾等待：

```python
if ended: break
if t >= d - 1.5:                 # 到末尾但没 ended
    end_wait += 1
    if end_wait >= 5: break      # 最多等 5 轮（约 15 秒）
    if paused: resume()
```

日志里 `video_end ... natural=true` 表示真的触发了结束事件 —— 这才是平台记账的那种结束。

---

## 8. 倍速：要区分「改 playbackRate」和「用平台控件」

**曾经的误判**：早期把一次「1.27x 播到 98/98.6 秒，平台仍显示 73%」当成「倍速被折算」。事后看那次只播了 0.x 秒，73% 是历史进度，不是折算。

**实测结论**（1.5 倍速，平台自带控件）：

| 指标 | 数值 |
|---|---|
| 视频时长 | 795 秒，从 300 秒处续播 → 需播 495 秒 |
| 1.0x 理论耗时 | 495 秒 |
| 1.5x 理论耗时 | 330 秒 |
| **实际壁钟耗时** | **359 秒**（含弹题停等 + 调度开销） |
| 完成度 | ✅ 记满 |

第二个样本（952 秒的整节，从 1.7 秒处开始）：需播 950.7 秒，1.5x 理论 634 秒，**实际 649 秒**，同样 ✅ 记满。

所以走**平台自己的倍速入口**时，进度按实际播放正常记账。

实现上不写死 class，因为各皮肤不一样（智慧树是 `.speedTab`，video.js 原生是 `.vjs-playback-rate`）：

```python
SPEED_BTN_JS   # 找「文本像 X1.0 的可见按钮」→ 返回坐标
SPEED_MENU_JS  # 找「文本里的数值 == target」的可见项 → 返回坐标
```

```python
1. 悬停播放器把控制条唤出来
2. 悬停倍速按钮 —— 注意是 hover 展开，点击反而会收起
3. 点数值匹配的那一项
4. 校验 video.playbackRate，成功记 speed_set via=ui；失败退回改 playbackRate（via=js）
```

**踩过的坑**：
- 只看「有没有倍速按钮」不够——`.vjs-playback-rate` 在智慧树上是 `vjs-hidden`（宽 0），真正的入口是它自己的 `.speedTab`
- 列表是 `display:none`，必须 hover 才 `block`；点了按钮会把列表 toggle 掉
- 每换一节 playbackRate 会被重置，所以每次进小节都要重新设一遍

配置：`human.video_speed: [1.5, 1.5]`。不想要倍速就填 `[1.0, 1.0]`。

---

## 8.1 弹题的停顿要短

弹题会**打断播放**，`think_pause()` 那套「8s + 0.35s/字」是给章节测验用的，套到弹题上每题要 20 秒，视频就卡在那儿。

拆成两个参数：

```yaml
human:
  quiz_think_s: [2.0, 4.5]   # 弹题：看题 0.6-1.5s + 思考 2-4.5s
```

`think_pause()` 仍保留给独立测验（那里慢一点更自然）。

实测（`quiz_seen` → `quiz_resumed`）：**9.9 秒**完成「出现 → 作答 → 答错按正确答案改选 → 关窗 → 恢复播放」，其中 3.6 秒是看题+思考。改造前同类弹题要 20 秒以上。

---

## 9. 「视频卡在 367 秒不动 16 分钟」

**原因**：课中弹题弹出来了，视频暂停等待作答：

```html
<div class="el-dialog__wrapper dialog-test">
  <p class="topic-title"><span class="title-tit">【单选题】</span>“石油企业之父”是指（ ）</p>
  <ul class="topic-list">
    <li class="topic-item"><span class="topic-option-item">A.</span>
        <div class="item-topic">乔治 · 比斯尔</div></li>
```

`_handle_quiz()` 的完整流程：

```
读状态(QUIZ_JS 一次取全)
   ├ 已显示答案 → 解析「正确答案：AC」→ 逐个点选 → 关窗
   └ 未作答     → solver 决策 → 点选项 → 复核：
                    ├ 出现答案 → 按正确答案改选 → 关窗
                    └ 无反馈   → 提交按钮（若可用）→ 关窗
关窗 _quiz_close()：ESC → 关闭按钮 → 页脚按钮 → 收起 wrapper
恢复 _resume_playback()：确认 paused=False
```

多选题（标题含「多选」或有 checkbox）会补选一个额外项 —— 弹题本身不计成绩，**目的是让弹窗能关掉**。

实测事件序列：

```
popup_quiz      index=1                 # 随机选了 B（错）
quiz_corrective indexes=[0]             # 平台给出正确答案 A，改选
quiz_resumed    playing=true pos=368.1  # 关窗并续播
video_end       natural=true
```

---

## 10. 逐行枚举为什么慢 4 分钟
58 行 × 每行 3 次 CDP 往返 + `inner_text()` 默认 30 秒超时 = 灾难。

**方案**：一次 `page.evaluate(LIST_ROWS_JS)` 取回全部行的 `{title, done, hasTime}`，耗时从 4 分钟降到 **<100ms**。所有元素读取统一 600ms 短超时。

完成判定：`time_icofinish`（全对勾）算完成；`time_ico_half`（半对勾）**不算**。

### 10.1 「右侧目录能往下滚，会不会漏掉屏幕外的视频」

**不会。** 枚举用的是一次 `querySelectorAll('.clearfix.video')`，取的是 DOM 里的**全部**节点，与面板滚动位置无关。

实测（一门 10 章 58 节的课）：

| 检查 | 结果 |
|---|---|
| 面板滚动容器 | `.el-scrollbar__wrap`，`scrollHeight=4100 / clientHeight=563`（确实能滚） |
| 滚动前 / 滚动后 DOM 行数 | 58 / 58（一致 → **不是虚拟滚动**） |
| 分章合计 | 6+8+5+9+6+5+5+5+4+5 = **58**，与总行数一致 |
| 标题去重 | 58 个标题 0 重复 |
| 第 0 / 29 / 57 行能否滚进视口 | 全部可以（`scroll_into_view_if_needed` 后 `y` 落在视口内） |

点击侧也做了兜底：`Humanizer.click()` 先 `scroll_into_view_if_needed()` 再取 `bounding_box()`，否则鼠标会点在视口外的空处。

**唯一会漏的场景是「章节被折叠」**：折叠后该章的行不在 DOM 里，`tasks_listed` 会小于实际总数。核对方法：

```powershell
python tools\look.py --audit
```

```
  总行数      58
  去重标题数  58（重复 0）
  章节数      10
     第一章       6 节
     ...
  分章合计    58  ✓ 与总行数一致
```

`分章合计 == 总行数` 且 `章节数` 与你课程一致，就说明没有遗漏。

---

## 11. 拟人化

| 维度 | 实现 |
|---|---|
| 鼠标 | 二次贝塞尔轨迹 + 高斯抖动 + 起停变速，18–40 个采样点 |
| 点击 | 偏离元素中心 3–8px，落点后 50–220ms 确认停顿 |
| 键盘 | 对数正态间隔（均值 120ms，长尾 400ms），5% 概率打错字再退格 |
| 中文输入 | 走 IME 组合事件链（`compositionstart/update/end` + `InputEvent`），而不是 `insertText` |
| 阅读 | 进页面 1.5–12 秒才操作，滚动分 3–7 段并带 22% 概率回滚 |
| 节律 | 每日上限、单次会话 ≤35 分钟、强制空闲 10–25 分钟、起始抖动 30–600 秒 |

---

## 12. 风控自检

`guard.check()` 每个任务前后 + 播放中每轮心跳都会跑：

| 检查 | 命中后 |
|---|---|
| `navigator.webdriver === true` | 熔断 |
| `window` 出现 `__playwright` / `pptr:` 栈帧 | 熔断 |
| 验证码 / 人脸核验遮罩 | 熔断 |
| 进度被清零 | 熔断 |
| 控制台出现风控关键词 | 熔断 |
| `chrome.runtime` 缺失、`plugins` 为空、页面失焦 | 仅记录 |

熔断 = 立即停机 + 写 `quarantine` 事件 + 该 profile 标记污染。继续跑等于给平台喂对抗样本。

### 12.1 「切节瞬间被杀」——验证码误报

**现象**：切到某一节后 55 毫秒，`guard_block reasons=["platform_overlay"]`，连续两次后直接 quarantine，明明页面一切正常。

**原因**：平台会**预加载**腾讯 / 易盾的反自动化 SDK，DOM 里长期躺着 `.yidun_popup` 之类的空壳节点，切节时播放器重建还会让它短暂可见一下。只要判断「元素存在」，就会把正常页面判成被拦截。

**方案**：判定必须同时满足

```js
display !== 'none' && visibility !== 'hidden' && opacity > 0.1
&& width >= 180 && height >= 120          // 空壳和小角标排除
&& 在视口内
&& (文本含 验证|滑块|拖动|拼图|人脸|核验  || 内含 iframe/canvas/img)
```

命中时把 `sel` / `尺寸` / `文本` 一起写进 `suspend_detected` 事件，事后能判断是真拦截还是又一次误报。

排查工具：`python tools\overlay_check.py`，它会把 `suspend_overlay` 命中的每个元素摊开，标明是「真拦截」还是「隐藏/0 尺寸（误报源）」。

**教训**：任何「看到某元素就熔断」的规则，都必须先定义「看到」是什么意思。

---

## 13. 退出码约定

`run.py` / `auto.ps1` 共用：

| 码 | 含义 | `auto.ps1` 行为 |
|---|---|---|
| 0 | 正常结束（完成 / 配额用尽 / 时段结束） | 等待下一轮 |
| 2 | 配置错误 | 停止 |
| 3 | 浏览器不可用 | 停止（会先尝试拉起） |
| 4 | 需要重新登录 | 停止并提示扫码 |
| 5 | 风控熔断 | 停止 |
| 6 | 连续失败（多半是改版） | 停止并提示重抓选择器 |
| 7 | `--task-index` 越界 | 停止 |
