# engine/AGENTS.md — 引擎工作区契约指针

本目录是硅炁核心引擎根（`scripts/` `config/` `data/` `.qoder/` 均相对本目录）。
工作区统一契约唯一真源：仓库根 `../AGENTS.md`（宿主中立 · 漏斗 Tier 1）。

- 在 `engine/` 内起步: `python scripts/agent/agent_router.py gate`
- 宿主门禁包: `.qoder/{agents,hooks,rules,skills,settings.json}`（用 IDE 打开 `engine/` 时生效）
- 用户级接线: `python ../scripts/hooks/install_hook.py --host qoder --guards`
