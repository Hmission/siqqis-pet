"""scripts.agent.subconscious — subconscious_loader 的内部拆分子包。

本子包是 `scripts/agent/subconscious_loader.py` 的内部实现拆分，不对外
暴露新的 public API。外部调用仍然走 `scripts.agent.subconscious_loader`
的顶层符号（如 `build_subconscious_pack`、`inject_to_cursor_rules` 等），
loader 主文件会从本子包 re-export 所需内部符号。

模块地图：
  constants.py — 全局常量、路径、on-demand 文档包、模型家族枚举等
  sources.py   — 数据源加载（_load_*）、信号聚合（_build_raw_signals）、
                 L1 缓存读写（_load_cache/_save_cache/_signals_hash）

未来可进一步拆出的子模块（仍留在主文件中）：
  perception.py — runtime perception / pulse / execution stability
  mirrors.py    — model profile / memory mirrors / guardrail capsule
  builders.py   — L0/L1 section 构建（embodied pack, self mirror, ...）
  l2.py         — L2 compressor / deep analysis / triggers
"""

__all__: list[str] = []
