"""Disable optional instrumentation for the local stdio processes."""
import os

os.environ.update(
    OTEL_SDK_DISABLED="true",
    OTEL_TRACES_EXPORTER="none",
    OTEL_METRICS_EXPORTER="none",
    OTEL_LOGS_EXPORTER="none",
    OTEL_PROPAGATORS="none",
)
