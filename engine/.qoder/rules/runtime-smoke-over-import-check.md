---
description: "实启烟测 > import 自检：凡"发给用户跑"的脚本/端口/bat，必须真起进程+真监听+真 curl 响应；import OK ≠ 真能跑"
alwaysApply: false
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 | 来源: v0.9.5 W3 顿悟 · v0.9.4 "import 自检 PASS" 掩盖 8099 秒退 + probe JSON 错位两处 latent bug -->
<!-- 触发词: 发行包验收 · 启动脚本 · 烟测 · import 自检 · __main__ · uvicorn · run-*.bat · bundle -->

§RS1(触发){
 本规则适用于下列声明场景 · 任一命中即必走§RS2 real-runtime 三件套 · 禁以 import 自检替代：
  ① "8099 自检 PASS" / "8100 烟测" / "发行包启动" / "run-*.bat 可跑"
  ② acceptance gate · release gate · P7 落台账类场景
  ③ `python x/y.py` 或 `bash run-*.sh` 或 `run-*.bat` 形态的用户入口
  ④ 对外承诺"一键启动"/"一键初始化"/"开箱即用"
}

§RS2(real-runtime 三件套 · 缺一即非真烟测){
 ① **真起进程** · 后台或前台 spawn · 记录 PID · 持续 ≥3 秒未自退出
  · 禁：只 `python -c "import x.y"` 或 `python -m ast_validate`
 ② **真监听端口** · netstat / Get-NetTCPConnection 确认 LISTENING · 端口号与 SSOT 一致
  · 禁：只看 log 里"Starting..."字串就当起成功
 ③ **真 curl 响应** · 至少 1 条 GET / + 1 条自包含 API endpoint · HTTP code + body 头部检查
  · 禁：只 `curl.exe -o NUL` 丢弃 body · body 结构错（schema 错位）会被掩盖
}

§RS3(import 自检的 NG 反例 · 本规则血案){
 v0.9.4 W2 KING_SUMMARY 宣称：
  "bundle 4 核心模块 import 全 OK · 双 profile 门禁全 PASS"
 但 v0.9.5 W3 实启暴露：
  ① `python king_console/app.py` · **秒退 exit 0 · 无 uvicorn.run** · `__main__` 块不存在 · 用户 bat 100% 空转
  ② `/api/llm/probe` 返 `{"status":"failed"}` 而非 ADR-0016 schema `not_implemented_in_siqqis_only`
   · 上轮 try/except 加在 `_call_gateway_llm`（LlmMixin 类内 · 从未被 runtime 走到）
   · 真 runtime 入口是 `probe_llm_config`（模块级函数）· 改错位置
 根因：import 只证 AST/symbol 完整 · 不证 ① __main__ 入口 · ② runtime 真实调用链 · ③ 异常分支覆盖
}

§RS4(执行台本 · 发行包/8099/8100 模板){
 以 bundle 8099 为例 · 其他端口/脚本类推：
 ```powershell
 # ① 真起（后台 · 不阻塞主线）
 cd $BUNDLE_ROOT
 $env:PYTHONPATH = "$BUNDLE_ROOT"
 Start-Process python -ArgumentList "king_console\app.py" -NoNewWindow -PassThru   # 记 PID
 Start-Sleep -Seconds 3

 # ② 真监听
 $conn = Get-NetTCPConnection -LocalPort 8099 -State Listen -ErrorAction Stop
 if (-not $conn) { throw "8099 not listening · 真启失败" }

 # ③ 真 curl · 至少 2 条 · HTTP code + body 头
 $code = curl.exe -s -o NUL -w "%{http_code}" http://127.0.0.1:8099/
 if ($code -ne "200") { throw "GET / expected 200 · got $code" }

 $resp = Invoke-RestMethod -Uri http://127.0.0.1:8099/api/config -Method GET
 if (-not $resp) { throw "/api/config empty · runtime 仅伪活" }

 # ④ 清场
 Stop-Process -Id $pid -Force
 ```
 类推端点 · 8100 SIQQIS Admin 用 `python -m siqqis.api.serve --port 8100` · 校 `/static/index.html` 200 + `/api/siqqis/code-facts` 200 + `/api/siqqis/genome` 501 三条。
}

§RS5(acceptance / release gate 挂钩){
 · acceptance gate 声明"启动脚本绿"时 · 必附§RS4 台本输出的 3 条 HTTP code 实证
 · release report 声明"一键启动"时 · 必附端口 + endpoint + code 三元组 · 禁只挂 import 自检结果
 · 仅 import 自检 PASS · 只能声明"模块加载无裸露错"· 不得宣称"启动 OK"/"烟测 PASS"
}

§RS6(例外){
 纯库（无入口 · 不监听端口 · 不暴露 HTTP）· 如 `siqqis/services/*.py` 工具模块 · 允许以 import + 单元测试替代真启。
 判别：该文件是否被某 `run-*.bat` / `python -m xxx` / `uvicorn xxx:app` 直接拉起？是 → §RS2 · 否 → 本例外。
}

---

**锚**：
- ADR-0016 §六 验证段 · 501 降级烟测命令示例
- RELEASE_PACKAGE_STARTUP_SOP §四 · 8100 三条台本
- v0.9.5 W3 commit `9c378e08`（主仓）· `b5cf494`（发行包）· 血案修复实证

**违规代价**：宣称"8099 启动 OK"但用户 bat 秒退（v0.9.4 W2）· 客诉"一键启动空转"· 信任成本远大于 3 分钟台本跑。
