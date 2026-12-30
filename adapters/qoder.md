# Qoder 宿主安装指南

> 状态：payload 安装 + 工作区根 `.qoder` 投影 + 用户级 hook/守卫已真机验证（完整支持）。扩展注册 API 待真机验证，不假装 exact API。

## 安装

1. `git clone https://github.com/Hmission/siqqis-pet.git D:\siqqis`（或 `python install.py --host qoder`）
2. `npm install`；`python -m pip install -r engine/requirements.txt`
3. 启动桌宠：`npm start` 或双击 `硅炁桌宠.exe`（自动拉起内嵌 core `127.0.0.1:8899`）
4. 工作区根 `.qoder/`（30 专工 / 60 规则 / 69 技能 / 5 命令 / 守卫接线）由 `install.py` 或 `python scripts/hooks/sync_root_host_pack.py --json` 生成
5. 宿主 hook：`python scripts/hooks/install_hook.py --host qoder --json`；含门禁守卫加 `--guards`

## 验证

```powershell
python scripts/siqqis_ops.py verify --json
python scripts/hooks/install_hook.py --host qoder --dry-run --json
python scan_purity.py
```

## 边界

- 桌宠是唯一界面；8888 身体窗口与 8099 控制台 Web UI 不是必需（`launch.py` 仅 legacy 可选诊断）。
- 未知宿主：安装器显式报错，指向 `generic.md`。
