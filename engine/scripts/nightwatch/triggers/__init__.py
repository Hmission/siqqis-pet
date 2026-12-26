"""守夜人触发源模块（原子 2 开始登场）。

契约：每个触发源暴露 `check() -> Optional[Dict]`：
    - None           → 未触发
    - dict           → 触发 · 必须含 trigger_id / prompt_template / params / current_value 等
"""
