"""Backend rule: no module outside `app/llm/` imports a provider SDK (backend/CLAUDE.md)."""

import re
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[2] / "app"
LLM_DIR = APP_DIR / "llm"
PROVIDER_SDK = re.compile(
    r"^\s*(?:from|import)\s+(?:google\.genai|google\s+import\s+genai|vertexai)\b", re.M
)


def test_only_the_llm_package_imports_the_google_sdk():
    offenders = [
        str(path.relative_to(APP_DIR))
        for path in APP_DIR.rglob("*.py")
        if LLM_DIR not in path.parents and PROVIDER_SDK.search(path.read_text(encoding="utf-8"))
    ]

    assert offenders == []


def test_the_guard_does_see_the_imports_it_is_meant_to_catch():
    for line in ("from google import genai", "from google.genai import types", "import vertexai"):
        assert PROVIDER_SDK.search(line + "\n"), line
    assert not PROVIDER_SDK.search("from google.auth import default\n")


def test_the_adapters_are_where_the_sdk_is_imported():
    # If this stops being true the test above would pass for the wrong reason.
    assert PROVIDER_SDK.search((LLM_DIR / "vertex.py").read_text(encoding="utf-8"))
