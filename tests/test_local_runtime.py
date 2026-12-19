"""Local defaults tested without Logic, model downloads or an active microphone."""
import os
import subprocess
import sys
from types import SimpleNamespace


def test_server_startup_disables_instrumentation():
    code = """
import os
from logic_mcp import server
assert os.environ["OTEL_SDK_DISABLED"] == "true"
for key in ("OTEL_TRACES_EXPORTER", "OTEL_LOGS_EXPORTER", "OTEL_METRICS_EXPORTER", "OTEL_PROPAGATORS"):
    assert os.environ[key] == "none"
"""
    subprocess.run([sys.executable, "-c", code], check=True,
                   env={**os.environ, "LOGIC_MCP_INSPECT_ONLY": "1", "OTEL_SDK_DISABLED": "false"})


def test_voice_requires_local_weights(monkeypatch):
    from logic_mcp.gesture import voiced

    def load(model):
        assert os.environ["HF_HUB_DISABLE_TELEMETRY"] == "1"
        assert os.environ["HF_HUB_OFFLINE"] == "1"
        return model

    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    monkeypatch.setenv("HF_HUB_DISABLE_TELEMETRY", "0")
    monkeypatch.setitem(sys.modules, "parakeet_mlx", SimpleNamespace(from_pretrained=load))
    assert voiced.ParakeetTranscriber("cached")._model == "cached"
