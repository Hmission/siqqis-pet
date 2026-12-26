# D-FORMAT:v1
"""
OneTake 可观测性层（Track E）。

模块：
  - otel_bootstrap: OpenTelemetry tracer/metrics 初始化，FastAPI + psycopg2 instrumentation
  - prom_metrics:  自定义 Prometheus Counter / Histogram（登录 / MFA / refresh / Argon2）
  - structlog_config: JSON 日志 + request_id / tenant_id / user_id 结构化字段

依赖（按环境安装）：
  opentelemetry-api, opentelemetry-sdk, opentelemetry-exporter-otlp,
  opentelemetry-instrumentation-fastapi, opentelemetry-instrumentation-psycopg2,
  prometheus_client, structlog

如果未安装，模块会退化为 no-op，不影响主流程。
"""
