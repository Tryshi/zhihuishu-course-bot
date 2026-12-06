"""coursebot —— 课程任务自动化流水线。

模块边界：
    config      配置加载（PyYAML 或内置迷你解析器）
    humanizer   鼠标/键盘/滚动/停顿拟人化
    guard       风控自检与熔断
    browser     真实 Chrome 会话（patchright 优先）
    scheduler   配额、时段、会话时长
    solver      题库 / LLM / 决策 / 错题注入
    navigator   平台适配器（mock / web）
    app         主循环
"""

__version__ = "0.1.0"

__all__ = ["__version__"]
