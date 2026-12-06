# 文档配图

这个目录里的 PNG 不是屏幕截图，而是**用真实运行输出渲染**的终端图：

```powershell
python tools\make_docs_media.py
```

| 文件 | 内容 | 来源 |
|---|---|---|
| `doctor.png` | `python tools\doctor.py` 的体检输出 | 真实运行，课程标题替换为「第 N 节 …」 |
| `go-check.png` | `.\go.ps1 -Check` 的 7 步流程 | 真实运行，URL 截断 |

为什么不直接截图：截图会带出课程名、账号、`courseId`，公开仓库不合适。渲染用同一份输出，只做脱敏。

## 想换成真截图

自己截也可以，**先打码这三处**：

1. 浏览器地址栏里的 `recruitAndCourseId=…`
2. 左侧目录里的课程名（尤其是学校/单位名）
3. 右上角的账号昵称、头像

截图方法：`Win + Shift + S` → 矩形区域 → 存到本目录，命名保持 `doctor.png` / `go-check.png`，README 不用改。

终端截图（保持等宽字体、深色背景最好看）：

```powershell
# 先跑一遍，再截当前窗口
python tools\doctor.py
```

截图工具截完可以直接拖给我，我来裁边、打码、替换文件并更新 README。
