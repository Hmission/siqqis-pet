---
name: document-parser
description: "Parse document files to plain text — .do"
disable-model-invocation: true
version: "2.0.0"
D-FORMAT: v3
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->




<!-- D-FORMAT:v3 · 2026-05-22 v2 升级 · PPTX + OCR + KG管道 -->

# document-parser · 文档解析统一工具 v2

## 一句话

9 种格式一条命令提取纯文本，PDF 扫描件可选 OCR，外部文档一键入库 793 知识图谱。

## 核心哲学

- **自动格式检测**：根据扩展名路由到对应解析器，无需手动指定
- **大文件安全**：默认 200K 字符截断；PDF 支持分页读取
- **OCR 回退**：PDF 无文本层时自动 OCR 识别（需 `--ocr`）
- **KG 候选管道**：文档 → L2 分块 → L3 实体抽取 → 793 候选池（不直入正式图）
- **统一输出**：JSON `.content` 字段直接消费

## 工具清单

| 工具 | 路径 | 功能 |
|------|------|------|
| 解析器 | `scripts/tools/document_parser.py` | 文本提取 |
| KG管道 | `scripts/tools/document_to_kg.py` | 文档→实体→候选池 |

## 格式矩阵

| 格式 | 解析引擎 | OCR支持 | KG管道 | 前置条件 |
|------|---------|--------|--------|---------|
| `.txt` `.md` `.json` `.html` | 内置多编码检测 | — | ✅ | 无 |
| `.csv` | csv 模块 | — | ✅ | 无 |
| `.docx` | python-docx | — | ✅ | `pip install python-docx` ✅ |
| `.doc` | WPS COM (KWPS.Application) | — | ✅ | WPS Office |
| `.pptx` `.ppt` | python-pptx | — | ✅ | `pip install python-pptx` ✅ |
| `.xlsx` | openpyxl | — | ✅ | `pip install openpyxl` ✅ |
| `.xls` | xlrd | — | ✅ | `pip install xlrd` ✅ |
| `.pdf` | PyMuPDF | `--ocr` | ✅ | `pip install pymupdf` ✅ |

## 模式 1：全文解析

```bash
python scripts/tools/document_parser.py "文件.doc" --max-chars 500000
python scripts/tools/document_parser.py "演示.pptx"
python scripts/tools/document_parser.py "文件.doc" -o "$env:TEMP/doc.txt"  # 大文件保存到磁盘
```

## 模式 2：统计（零正文）

```bash
python scripts/tools/document_parser.py "文件.pdf" --stats
```

## 模式 3：分页读取（PDF大文档）

```bash
python scripts/tools/document_parser.py "文件.pdf" -p 1-5
python scripts/tools/document_parser.py "文件.pdf" -p 112-115
```

## 模式 4：PDF扫描件OCR

当 PDF 页面只有扫描图没有文本层时：

```bash
python scripts/tools/document_parser.py "扫描件.pdf" --ocr
```

要求：已安装 `pytesseract` + Tesseract OCR 系统（中文语言包 chi_sim）。

## 模式 5：文档入KG（全自动管道）

将外部文档解析后自动抽取实体并写入 793 候选池：

```bash
# 试运行（不写磁盘）
python scripts/tools/document_to_kg.py "申报书.doc" -n

# 正式执行
python scripts/tools/document_to_kg.py "申报书.doc" --source-label "申报书-北京城市图书馆"

# 列出所有候选节点
python scripts/tools/document_to_kg.py --list-candidates
```

管道流程：
```
document_parser.py 解析
       ↓
chunk_text() L2 语义分块（章→节→段）
       ↓
extract_entities() L3 实体抽取（书名号/系统名/指标/章节标题）
       ↓
write_candidates() 写入 data/knowledge_graph/candidates/
       ↓
activation_state = "machine_suggested"  ← 候选人审闸
```

抽取的实体类型：`section`（章节）、`document`（引用文献）、`system`（系统/模块名）、`metric`（指标数值）。

## 输出结构

```json
{
  "success": true,
  "format": "pdf",
  "total_chars": 245000,
  "content": "提取的全文...",
  "truncated": true,
  "page_range": "1-50",
  "ocr_mode": false
}
```

KG 管道输出：
```json
{
  "success": true,
  "doc_format": "doc",
  "total_chars": 176648,
  "chunks": 5,
  "headings_found": 12,
  "candidates_found": 188,
  "candidate_types": ["system", "document", "metric"],
  "result": {
    "batch_id": "17a292d7",
    "nodes_created": 188,
    "manifest_file": "data/knowledge_graph/candidates/_batch_17a292d7.json"
  }
}
```

## 禁止事项

- 禁止用 `cat`/`head`/`type` 读二进制文档
- 全文 >30K 字符禁止直接贴进对话 → 用 `-o` 保存后分块 Read
- KG 候选节点不直入正式图 → 必须人审确认后升级 activation_state
- OCR 需要 Tesseract 系统级安装（非 pure Python）

## 与 793 KG 的集成架构

```
外部文档
    ↓ document_to_kg.py
 candidate pool (data/knowledge_graph/candidates/)
    ↓ 793 执行链 · 人审闸
 confirmed entities → knowledge_graph.json
    ↓
 onion view model → KG canvas
```

当前阶段：候选写入 ✓ | 人审闸：通过 `/settings/kg?mode=approval` 手动升级
