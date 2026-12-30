# 快速开始（硅炁单发行包）

> 完整安装与连仓说明见 [install.md](../install.md) · 单发行包契约见 [SINGLE_RELEASE_PACKAGE](design/SINGLE_RELEASE_PACKAGE.md)

## 1. 装依赖

```powershell
npm install
python -m pip install -r engine/requirements.txt
```

要求：Node.js ≥ 20、Python ≥ 3.10。

## 2. 启动与配置

```powershell
npm start          # 或双击 硅炁桌宠.exe
```

- 桌宠自动拉起内嵌核心 `siqqis-core`（`127.0.0.1:8899`）。
- 左栏「模型」填 API Key / 模型名 / Base URL / Provider → 保存。

## 3. 自检与宿主接线

```powershell
python scripts/siqqis_ops.py verify --json
python scripts/siqqis_ops.py smoke-test --json
python scripts/hooks/install_hook.py --host qoder --json
python scripts/hooks/install_hook.py --host qoder --guards --json
python scripts/install_git_hooks.py --json
```

## 4. 形象包与连仓

- 官方形象包：GitHub Release 下载 `siqqis-petpacks-<版本>.tar.gz` → 解压到 `apps/pet/public/petpacks/`。
- 连仓：`python engine/scripts/governance/repo_link.py add --path <项目目录> --id <id>`。

## 5. 看哪里

- 排障：[TROUBLESHOOTING](TROUBLESHOOTING.md)
- 运行 SOP：[docs/sop](sop/README.md)
- 运维 CLI 契约：[OPERATIONS_CLI_CONTRACT](ai/OPERATIONS_CLI_CONTRACT.md)
- 升级计划：[LEGACY_CAPABILITY_UPGRADE_PLAN](design/LEGACY_CAPABILITY_UPGRADE_PLAN.md)
