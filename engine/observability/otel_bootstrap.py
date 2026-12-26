# D-FORMAT:v1
"""
OpenTelemetry 初始化（tracer + metrics） — 生产推荐在 uvicorn startup 阶段调用。

环境变量：
  SIQQIS_OTEL_ENABLED           true/false，默认 false
  OTEL_SERVICE_NAME              默认 onetake-backend
  OTEL_EXPORTER_OTLP_ENDPOINT    默认 http://otel-collector:4317（gRPC）
  OTEL_EXPORTER_OTLP_PROTOCOL    grpc|http/protobuf，默认 grpc
  OTEL_RESOURCE_ATTRIBUTES       e.g. deployment.environment=production,service.namespace=onetake

用法：
  from observability.otel_bootstrap import setup_otel
  setup_otel(app)  # app 是 FastAPI 实例；未启用则是 no-op
"""
from __future__ import annotations

import logging
import os
from typing import Any, Optional

logger = logging.getLogger(__name__)

_initialized = False


def _truthy(v: Optional[str]) -> bool:
    """thin delegate → utils.env_flags.truthy · V13-J-? 事故后收敛。"""
    from utils.env_flags import truthy
    return truthy(v)


def setup_otel(app: Any = None) -> bool:
    """初始化 tracer + metrics + 自动插桩。未启用返回 False。"""
    global _initialized
    if _initialized:
        return True
    if not _truthy(os.getenv("SIQQIS_OTEL_ENABLED")):
        logger.debug("OTel disabled (SIQQIS_OTEL_ENABLED not set)")
        return False
    try:
        from opentelemetry import trace
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        from opentelemetry.sdk.metrics import MeterProvider
        from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
        from opentelemetry import metrics

        protocol = (os.getenv("OTEL_EXPORTER_OTLP_PROTOCOL") or "grpc").lower()
        if protocol.startswith("http"):
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
        else:
            from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
            from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter

        resource = Resource.create(
            {
                "service.name": os.getenv("OTEL_SERVICE_NAME", "onetake-backend"),
                "service.version": os.getenv("OTEL_SERVICE_VERSION", "0.0.0"),
                "deployment.environment": os.getenv("SIQQIS_ENV", "development"),
            }
        )

        tracer_provider = TracerProvider(resource=resource)
        tracer_provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        trace.set_tracer_provider(tracer_provider)

        meter_reader = PeriodicExportingMetricReader(OTLPMetricExporter(), export_interval_millis=15000)
        meter_provider = MeterProvider(resource=resource, metric_readers=[meter_reader])
        metrics.set_meter_provider(meter_provider)

        try:
            from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

            if app is not None:
                FastAPIInstrumentor.instrument_app(app)
        except Exception:
            logger.debug("FastAPIInstrumentor 未安装或 app 不兼容", exc_info=True)

        try:
            from opentelemetry.instrumentation.psycopg2 import Psycopg2Instrumentor

            Psycopg2Instrumentor().instrument(enable_commenter=True, commenter_options={"db_driver": True})
        except Exception:
            logger.debug("Psycopg2Instrumentor 未安装", exc_info=True)

        _initialized = True
        logger.info("OpenTelemetry 初始化完成 protocol=%s", protocol)
        return True
    except Exception as exc:
        logger.warning("OTel 初始化失败（降级为 no-op）: %s", exc)
        return False
