"""
图像宽高比与分辨率选项（单一数据源）

与画布 image_size_select_node / image_resolution_select_node 共用，
智能体调试中心 input-schema 由此读取。

修改前置条件:
- 查 Google/火山 Ark 官方文档确认目标模型支持的值
- 查 api_gateway_data/configs.json 中对应模型的 pin_config.size.options
- 查 register_utility_nodes.py 中对应节点的注册

修改约束:
- IMAGE_SIZE_OPTIONS: value 必须是 Gemini API imageConfig.aspectRatio 接受的格式（如 "16:9"）
- IMAGE_RESOLUTION_OPTIONS: value 必须对齐 API 配置中心 Seedream 模型的 pin_config.size.options
- 新增选项须确认目标模型官方文档明确支持，禁止臆测
- 修改后同步更新 register_utility_nodes.py 中对应的 ConfigField

SSOT: API 配置中心 api_gateway_data/configs.json → pin_config.input_pins[].options
"""

# Gemini 3 Pro Image (gemini-3-pro-image-preview) 官方支持宽高比
# 来源: https://docs.cloud.google.com/vertex-ai/generative-ai/docs/models/gemini/3-pro-image
# API 字段: generationConfig.imageConfig.aspectRatio
# 同时兼容 Gemini 2.5 Flash Image（支持同一组宽高比）
IMAGE_SIZE_OPTIONS = [
    {"value": "1:1",  "label": "1:1 正方形"},
    {"value": "16:9", "label": "16:9 横屏（推荐）"},
    {"value": "9:16", "label": "9:16 竖屏"},
    {"value": "3:2",  "label": "3:2 横屏"},
    {"value": "2:3",  "label": "2:3 竖屏"},
    {"value": "4:3",  "label": "4:3 横屏"},
    {"value": "3:4",  "label": "3:4 竖屏"},
    {"value": "4:5",  "label": "4:5 竖屏"},
    {"value": "5:4",  "label": "5:4 横屏"},
    {"value": "21:9", "label": "21:9 超宽屏"},
]

# Seedream 4.5 画幅像素选项 — 8 个官方推荐组合
# 来源: 火山 Ark /v3/images/generations 官方文档 (Seedream 4.5)
# SSOT: api_gateway_data/configs.json → jimeng_1768995312117 pin_config
SEEDREAM_45_PIXEL_OPTIONS = [
    {"value": "2048x2048", "label": "2048x2048 (1:1)"},
    {"value": "2560x1440", "label": "2560x1440 (16:9)"},
    {"value": "1440x2560", "label": "1440x2560 (9:16)"},
    {"value": "2304x1728", "label": "2304x1728 (4:3)"},
    {"value": "1728x2304", "label": "1728x2304 (3:4)"},
    {"value": "2496x1664", "label": "2496x1664 (3:2)"},
    {"value": "1664x2496", "label": "1664x2496 (2:3)"},
    {"value": "3024x1296", "label": "3024x1296 (21:9)"},
]

# Seedream 5.0 Lite 画幅像素选项 — 2K (8个) + 3K (8个) = 16 个官方推荐组合
# 来源: 火山 Ark /v3/images/generations 官方文档 (Seedream 5.0 Lite)
# SSOT: api_gateway_data/configs.json → jimeng_1769000719523 pin_config
SEEDREAM_50LITE_PIXEL_OPTIONS = [
    # 2K 分辨率
    {"value": "2048x2048", "label": "2048x2048 (1:1 2K)"},
    {"value": "2848x1600", "label": "2848x1600 (16:9 2K)"},
    {"value": "1600x2848", "label": "1600x2848 (9:16 2K)"},
    {"value": "2304x1728", "label": "2304x1728 (4:3 2K)"},
    {"value": "1728x2304", "label": "1728x2304 (3:4 2K)"},
    {"value": "2496x1664", "label": "2496x1664 (3:2 2K)"},
    {"value": "1664x2496", "label": "1664x2496 (2:3 2K)"},
    {"value": "3136x1344", "label": "3136x1344 (21:9 2K)"},
    # 3K 分辨率
    {"value": "3072x3072", "label": "3072x3072 (1:1 3K)"},
    {"value": "4096x2304", "label": "4096x2304 (16:9 3K)"},
    {"value": "2304x4096", "label": "2304x4096 (9:16 3K)"},
    {"value": "3456x2592", "label": "3456x2592 (4:3 3K)"},
    {"value": "2592x3456", "label": "2592x3456 (3:4 3K)"},
    {"value": "3744x2496", "label": "3744x2496 (3:2 3K)"},
    {"value": "2496x3744", "label": "2496x3744 (2:3 3K)"},
    {"value": "4704x2016", "label": "4704x2016 (21:9 3K)"},
]

# 向后兼容：默认使用 4.5 选项（旧代码引用 SEEDREAM_PIXEL_OPTIONS）
SEEDREAM_PIXEL_OPTIONS = SEEDREAM_45_PIXEL_OPTIONS

# 图像分辨率选项 — 对齐 API 配置中心 Seedream/Seedance 模型的 pin_config.size.options
# SSOT: api_gateway_data/configs.json
#   jimeng_1769000719523 (Doubao-Seedream-5.0Lite): ["1k", "2k", "4k"]
#   jimeng_1768995312117 (Doubao-Seedream-4.5):    ["1k", "2k", "4k"]
IMAGE_RESOLUTION_OPTIONS = [
    {"value": "1k", "label": "1k（标清）"},
    {"value": "2k", "label": "2k（高清，推荐）"},
    {"value": "4k", "label": "4k（超清）"},
]

# NanoBanana 分辨率选项 — 每个宽高比对应的确切像素值
# 来源: api_gateway/adapters/image/nanobanana.py SIZES 字典
NANOBANANA_RESOLUTION_OPTIONS = [
    {"value": "1024x1024", "label": "1024x1024 (1:1)"},
    {"value": "1344x768",  "label": "1344x768 (16:9)"},
    {"value": "768x1344",  "label": "768x1344 (9:16)"},
    {"value": "1152x896",  "label": "1152x896 (4:3)"},
    {"value": "896x1152",  "label": "896x1152 (3:4)"},
    {"value": "1216x832",  "label": "1216x832 (3:2)"},
    {"value": "832x1216",  "label": "832x1216 (2:3)"},
]

# Gemini Image 分辨率选项
# 来源: Google Gemini Image API 官方文档
GEMINI_RESOLUTION_OPTIONS = [
    {"value": "1K", "label": "1K 标清"},
    {"value": "2K", "label": "2K 高清"},
    {"value": "4K", "label": "4K 超清"},
]