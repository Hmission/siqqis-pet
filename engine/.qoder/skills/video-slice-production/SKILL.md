---
name: video-slice-production
description: "竖版知识切片全链制作（第三方叙事脚本→IndexTTS停顿闸门+TVC字幕→唯一选片审计→逐cue叠层→Premiere装配导出→5比例海报→QC）。做切片/重做切片/切片海报/改钩子/改配音/改脚本时使用。"
version: "1.0.0"
---

# Skill: 竖版切片全链制作（video-slice-production）

**触发**：做切片/重做切片/切片海报/改钩子/改脚本/重录配音/动作匹配切片。

**真源**：`<切片项目目录>/切片生产SOP_v1.md`（细则同目录 `视频画面制作方法_v2.md`、`选片与配音停顿规范_v1.md`、`动作匹配视频1225_字幕规范与切分规划.md`）。

## 核心纪律
1. **脚本先审**：第三方杂谈口吻（无“我们的方案/我们的思路/我们”）；钩子=具体热门游戏/现象发问（例：动作游戏，为什么越来越像音游了？/ 为什么《黑神话：钟馗》的动作那么流畅？）；长因果拆行、大白话、不追短；观点标 `[观点]`，事实按原片口径。
2. **TVC 字幕**：显示层禁 `，。；：、` 与括号，停顿改空格，保留 `？！《》……·`；单行目标≤16/硬上限20、最多2行；口播稿原文标点保留。`make_slice_audio.py` 已内置 `tvc_subtitle()`；导出前禁用标点必须=0。
3. **配音**：IndexTTS-2.5 本地（18095）。`gpu_profile_busy` → POST `http://127.0.0.1:3400/api/control/activate` body `{"profileId":"tts"}`。`make_slice_audio.py --force-tts` 自动合成→停顿闸门（内部静音>0.55s压到0.35s）→loudnorm -18.5 LUFS→ASR对齐→TVC字幕。
4. **选片四门**：同源区间0复用/最短≥2.0s/30fps帧边界零洞零叠/避开纯白闪黑段；`audit_slice_shots.py` passed=true 才导出。
5. **v4 竖屏模板**：顶部只标签；原片960×540 y=246；SVG示意区960×500 y=826；字幕中心y≈1460；时间轴y=1632–1780；阶段标签“玩家问题/原因/解法拆解/观点·金句/玩家价值”（禁止“我们的方案”）；逐cue动效。
6. **Premiere**：`create_sequence` 空白预设；add V0 后自动修源帧率吸附（move_clip+trim_clip）；叠层新目录/新前缀（PR 锁旧 PNG）；BGM 音轨2 级别 `0.00707945879549`（-28.0dB）；新版本另存 prproj（全反斜杠 saveAs）；母片只读不覆盖。
7. **海报规范**：整集海报语言=大图+两行主信息+一行小语境；禁止顶角标/信息框/页脚/编号堆叠；至少 9:16/3:4/4:5/1:1/16:9 五比例+总览；9:16 同步 cover；用户供图存 `assets/` 原图。
8. **收口 QC**：ffprobe/响度/分窗NCC≥0.99/闪帧0/黑场0/SRT禁用标点0/选片审计/旧工程哈希/抽帧总览/README+qc+publish_copy+huazi。

## 标准步骤
1. 读 SOP 与本轮已确认脚本；落 `slices/Sxx_短名/vN/script_lines.json`。
2. `python tools/make_slice_audio.py --slice-dir "slices\Sxx_短名\vN" --force-tts` → 看 `lines_timing.json` / `pause_report.json` / `subtitles.srt`。
3. 复制 `s03_v4_render.py/assemble.py/finalize.py` 为 Sxx 版本，改路径/prefix/SEQ/SHOTS/LINE_CFG/场景映射；先 `--preview` 抽查再 `--all --workers 8`。
4. `assemble.py` 导出 → `audit_slice_shots.py` → `finalize.py` → `build_sxx_vN_poster.py`（参考 `build_s03_v4_poster.py`）。
5. 报告：成片/工程/海报（5比例）/QC/脚本/发布文案路径 + 关键指标（时长、LUFS、NCC、字幕禁标点数、选片审计）。

## 常见坑
- 音频手剪后必须整体 ripple + 重算 timing/重渲/重导；禁止只剪音频。
- 写稿别写窄（不只格挡，闪避/命中/识破也在缩短窗口）但不全称“所有游戏”。
- 母片哈希异常如非本轮写入，如实记录不覆盖。
- 海报别堆小信息；主标题必须最大；标签不能把句子拆散。
- ffmpeg 多段拼接别用单滤镜 concat（浮点时间戳会掉 1–2 帧）；逐段精确帧数 clip 校验 → concat demuxer `-c copy` 成 V0 → 再叠层/混音，finalize 核总帧数。
- `<vN>` 目录保留 `_scout/`、`_v0_clips/` 属过程缓存，可清理但需保留 source_cut_map/audit/QC 证据。

## 发音标注 / 多音字审核
- IndexTTS 2.5 原生支持 `<字|拼音声调>`（例：`<挑|TIAO1>选`、`<背|BEI4>时间表`、`<中|ZHONG4>`、`<调|TIAO2>得`、`<得|DEI3>`、`<角|JVE2>色`、`<给|GEI3>`、`<只|ZHI3>`；j/q/x+ü 用 JVE 写法）。
- 流程：`python tools/pronunciation_audit.py --script <vN>/script_lines.json --write-tts-text --out <vN>/pronunciation_audit.json` → `make_slice_audio.py` 用 `tts_text` 合成、干净 `text` 做字幕/对齐 → 输出 `pronunciation_report.json`。
- Whisper ASR 不能发现声调错误，只能靠多音字规则 + 人工抽听；未命中规则的 polyphone_hits 必须人工确认。

## Premiere 启动/打开坑
- 禁止 `Start-Process -ArgumentList <prproj>`：Unicode 路径会变 `\\?\F:\...` 弹“路径不存在”并卡死 ExtendScript。
- 正确：裸启动 Premiere，再用文件关联 `Start-Process <prproj>` 或 MCP `open_project`；bridge 掉线先枚举/截图窗口读弹窗，不要盲重试；必要时用 ffmpeg 按同时间轴合成兜底。
- 停在首页 Bridge 离线时：先用文件关联打开任一已保存工程恢复 Bridge；补建新集独立工程用 `create_project` + `import_media`（拿返回 item id）+ `create_sequence`/`set_sequence_settings` + 逐段 V0 + `import_image_sequence` + A0/A1 + `save_project`，最后 `validate_project_for_export` 要 offlineMedia=0/gapCount=0；参考 `tools/s02_v1_pr_assemble.py`。

## CTA 普通用户门
- 结尾提问必须是普通玩家能直接回答的体验/喜好/记忆问题；禁止“动作库不够/不会挑/卡在哪一步/参数/状态机”等研发向问题。
- 反例：S01 旧 L13「你卡在哪一步？是动作库不够，还是不会挑？」→ 正例：「你第一次觉得“这动作真顺”，是哪款游戏？评论区聊聊。」

## 两集问题台账（必查清单）
- 叙事：第三方口吻（无“我们的方案/思路/我们”）；钩子=具体热门游戏/现象发问；L02 别写窄；不绝对化（“很多/有时”）；CTA 必须普通玩家能直接答（禁动作库/不会挑/参数/状态机）。
- 音频：手剪必须 ripple+重算 timing+重渲；多音字先过 `pronunciation_audit.py` → `tts_text` 标注；TTS 202 队列需轮询；profile 被切回先 activate tts。
- 字幕：TVC 禁标点=0；《》内标点不拆；长片名走 ≤20 字标题例外。
- 选片：唯一源区间、最短≥2s、30fps 帧边界零洞零叠、audit passed；非16:9 源按填窗缩放（b2 2.4:1→33.75%）。
- 工程：PR 裸启动后用文件关联/open_project 打开（禁 Start-Process -ArgumentList 路径）；Bridge 掉线先读窗口弹窗；用户手改工程先备份+saveAs新工程、只替换末段，不覆盖手改；AME 多轨4K太慢用 ffmpeg 按真实轨道兜底。
- 海报：整集封面语言（大图+两行主信息+一行小语境），禁小信息堆叠；5比例+总览；旧版留档。

## 内容驱动选片（2026-12-28 强制）

- **先需求卡后找画面**：每句落 `line_requirements.json`（`required_actions` / `optional_actions` / `avoid_tags` / `min_shots` / `max_shots` / `visual_intent`）；抽象概念句写明画面怎么解释。
- **建镜头库再选片**：`python tools/build_shot_bank.py --input "LABEL|PATH|START|END" --out shot_bank --min-shot 2.0 --max-shot 5.0 --scene 0.18` → `shots.json` + 每镜 5 帧密采样 + `sheets/` 审片总览；禁止只抽中点帧/3 秒粗看。
- **逐镜内容标签**：主窗看 sheets 后写 `shot_bank/shot_labels.json`：`description` 必须写实际画面内容、`action_tags`、`reviewed_by`、`evidence`；不要写台词意图。
- **匹配排程**：`python tools/content_cut_planner.py --bank shot_bank/shots.json --labels shot_bank/shot_labels.json --requirements <vN>/line_requirements.json --timing <v1>/lines_timing.json --out-dir <vN> --duration ... --fps 30 --total-frames ...`；打分 `0.55 semantic + 0.20 duration_fit + 0.15 quality + 0.10 diversity + 0.05 optional`；动态稀缺保留防前句耗尽后句格挡/反击/换招镜头；支持一行多镜。
- **逐句审片签收**：看 `review_sheets/line_XX.jpg`（台词+需求卡+每镜 5 帧+实际描述）→ 写 `content_signoff.json`（verified=true+notes+evidence）；不通过不得渲染。
- **双门放行**：`audit_slice_shots.py`（技术门）+ `audit_content_match.py --map ... --bank ... --labels ... --requirements ... --timing ... --signoff ... --out <vN>/shot_content_audit.json`（内容门）；两门 passed 才合成/装配。
- **S02 v1.1 实证**：66 镜镜头库 / 22 镜 12 句 / L03 走-跑-挥剑三镜、L07 跑-格挡-反击三镜；`shot_content_audit.json` 12/12 passed、`shot_audit.json` passed；成片 `slices/S02_状态机排不完/v1.1/final_1080x1920.mp4`；工程 `PR/动作匹配切片系列_S02_v1_1.prproj` 序列 `S02_状态机排不完_竖版_v1_1`。
- **单测**：`python -m unittest tools.test_content_cut_planner`（6 tests OK）。

## TTS 节奏与来源范式门（2026-12-28 强制）

- **双文本**：`text` 给字幕/显示；`tts_text` 给 IndexTTS。流程：`pronunciation_audit.py --write-tts-text` → `tts_rhythm_audit.py --write --out tts_rhythm_audit.json`（passed=true 才合成）。
- **节奏硬规则**：配音稿去掉 `“”‘’「」『』《》（）()`；`；：`→`，`、去顿号、`……/——` 清理；逗号上限 2；必须 `。？！` 结尾；行末禁悬空半截词；空洞名词句要补谓词（反例「背后是…状态机。」→正例「…状态机，限制了动作丰富度。」）。S02 v1 的“咔”引号事故、L02 半截句已入台账。
- **来源范式门**：批评传统状态机限制时，`line_requirements.json` 根配置 `source_policy` 排除 `影之刃零/Phantom Blade Zero/黑神话：钟馗` 并要求 `paradigm=traditional_action_state_machine`；`shot_labels.json` 必须写 `source_game`+`paradigm`；planner 与 `audit_content_match.py` 双校验。S02 v1.2 只用《黑神话：悟空》（gamesci_2022 / gamesci_2024PV06）12 镜。
- **审片后锁定**：主窗复核可用 `preferred_shots` 指定句子镜头（仍需通过必现/avoid/时长/来源/技术门）。
- **S02 v1.2 实证**：`tts_rhythm_audit.json` passed（12行，逗号≤2，引号0）；`shot_content_audit.json` 12/12 passed；`shot_audit.json` 12镜 min3.467s passed；成片 58.80s/1764帧/-18.53 LUFS/TP -4.28/sync min NCC 0.9985/闪帧0/黑帧0；工程 `PR/动作匹配切片系列_S02_v1_2.prproj` 序列 `S02_状态机排不完_竖版_v1_2` readyForExport=true；v1/v1.1 保留。

## S04 实证（2026-12-28）

- **钩子先落核心矛盾**：备选 B「为什么很多经典动作游戏，招式越做越多，新玩家反而越难玩进去？」；核心矛盾=招式多≠体验好。不点名拳皇、不用“背完出招表”做钩子——新人很多时候根本不愿先背出招表，且容易把话题窄成格斗/背招。L08 改为「人的手指和记忆都有限，很多新玩家根本不想先记出招表。」
- **选片窗口按句时长定制**：S04 12 句共 60.85s，源窗口总余量仅 0.3s；`shot_bank_s04` 用 12 个按句时长定制的传统动作游戏窗口（每句 +1 帧左右余量）+5 帧密采样；标签全部 `source_game=黑神话：悟空`、`paradigm=traditional_action_state_machine`；`source_policy` 排除影之刃零/Phantom Blade Zero/黑神话钟馗；planner 12 镜/12 句，`content_signoff.json` 12/12，内容门+技术门双 passed。
- **实测结果**：`final_1080x1920.mp4` 1826 帧/60.833s 容器/-18.51 LUFS/TP -3.59/sync min NCC 0.9984/闪帧0/黑帧0；TVC 25 cues 禁标点 0/最长 16；PR `PR/动作匹配切片系列_S04_v1.prproj` 序列 `S04_两层天花板_竖版_v1` readyForExport=true/offline=0/gaps=0；5 比例海报 + 总览（底图 L11 W22_07 实机帧）；工具 `s04_v1_render.py`/`s04_v1_assemble.py`/`s04_v1_pr_assemble.py`/`s04_v1_finalize.py`/`build_s04_v1_poster.py`。

## 轻声“着”注音坑（2026-12-28 S01 修复）

- **现象**：S01 v2 “名字听着玄 / 脚是站着还是走着跑着”的“着”读成带调重音（ASR 听成“者/这”）。
- **根因**：IndexTTS-2.5 的 `<着|ZHE5>` 轻声标注不可靠；部署 tokenizer 无拼音 token，`ZHE5` 被拆成 `Z/HE/5`；无标注纯文本能正确读 `zhe`。`pronunciation_audit.py` 的 4 条 `ZHE5` 规则已删除，以后不要给“着”加 `ZHE5`。
- **验证方法**：任何 `<字|拼音>` 标注改动都要做同音色 A/B 合成 + ASR 听审（尤其 5 调轻声）；纯文本读对的词优先不标注。
- **定点修复法**：能只换受影响 cue 音频时，保留旧时间轴/叠层/手改视频流，仅替换 cue + 重混 BGM 并重封装；S01 v2 修复后 1981 帧/66.033s/-18.42 LUFS/TP -4.31/NCC 0.9984，工具 `tools/s01_v2_zhe_fix.py`。
