# 启动与运维 SOP（单发行包）

> 适用：已安装或刚解压的 `F:\SiqqisPet`（`D:\siqqis` 等安装目录）。唯一用户界面是硅炁桌宠；核心 `siqqis-core` 监听 `127.0.0.1:8899`。

## 1. 首次启动

```powershell
npm install
python -m pip install -r engine/requirements.txt
npm start          # 或双击 硅炁桌宠.exe
```

- 桌宠自动检查 `http://127.0.0.1:8899/healthz`；未起则拉起 `engine/scripts/ops/siqqis_core_supervisor.py`（单实例锁 + 崩溃自动拉起）。
- 首次安装/升级会生成 `START_HERE.md`、`ONBOARDING_PROMPTS.md`、`ONBOARDING_PROFILE.template.json`、`init_session.{ps1,sh}`、`.qoder/` 与 `.mcp.json`。
- 模型 Key 在桌宠左栏「模型」填写，落 `engine/data/model_config.json`（不入库、不回显）。

## 2. 日常运维 CLI

```powershell
python scripts/siqqis_ops.py verify --json        # 只读体检
python scripts/siqqis_ops.py smoke-test --json    # 核心应用导入 + 路由数冒烟（不监听端口）
python scripts/siqqis_ops.py repair --json        # 补运行期目录 / 缺引导文件；不删用户数据
python scripts/siqqis_ops.py reset-state --dry-run # 预览运行态清理；确认后加 --yes
```

`reset-state` 只清 `engine/data/runtime`、`session_runtime`、`session_context`、`context_cache`、`engine/_hot_data`、`engine/logs`、`logs`；永不触碰 `chat/`、`agent_memory/`、`model_config.json`、`firewall/`、`*.db`、`engine/config/`。

## 3. 升级

1. `git pull` 或解压新发行包覆盖代码文件（保留 `engine/data/`、用户形象包、`config/workshop.local.json`）。
2. `npm install`（依赖变化时）→ `python -m pip install -r engine/requirements.txt`。
3. `python scripts/siqqis_ops.py verify --json`；重启桌宠。
4. 升级后重新运行 `python scripts/hooks/sync_root_host_pack.py --json` 刷新根 `.qoder` / `.mcp.json`。

## 4. 排障入口

- 核心不可达：看 `engine/data/runtime/siqqis_core_supervisor.log`，再用 `python scripts/siqqis_ops.py smoke-test` 定位。
- 详情见 [TROUBLESHOOTING](../TROUBLESHOOTING.md)。
