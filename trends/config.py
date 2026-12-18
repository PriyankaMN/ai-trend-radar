"""Settings: read feeds.toml and environment variables (.env is loaded if present)."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DEFAULT_PROFILE = "someone curious about AI, with or without a technical background"

DEFAULT_MODELS = {
    "ollama": "llama3.1:8b",
    "anthropic": "claude-haiku-5-5",
    "openai": "",  # set LLM_MODEL to your provider's model name
    "none": "",
}


def load_dotenv(path: Path | None = None) -> None:
    """Tiny .env reader so the app needs no extra packages.

    Real environment variables win over .env values.
    """
    path = path or ROOT / ".env"
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if value[:1] in ('"', "'") and value.endswith(value[:1]) and len(value) > 1:
            value = value[1:-1]
        else:
            value = value.split(" #", 1)[0].strip()  # allow "KEY=value  # comment"
        if key:
            os.environ.setdefault(key, value)


@dataclass
class Settings:
    title: str = "AI Trend Radar"
    days: int = 7
    max_items: int = 40
    per_source_cap: int = 6
    max_explain: int = 20
    provider: str = "none"
    model: str = ""
    ollama_url: str = "http://localhost:11434"
    api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    profile: str = DEFAULT_PROFILE
    site_dir: Path = ROOT / "site"
    data_dir: Path = ROOT / "data"
    sources: list[dict] = field(default_factory=list)
    topics: dict[str, dict] = field(default_factory=dict)
    ai_filter: list[str] = field(default_factory=list)
    region: dict = field(default_factory=dict)
    career: dict = field(default_factory=dict)
    local_timezone: str = "Asia/Kolkata"
    local_timezone_label: str = "IST"


def load_settings(feeds_path: Path | None = None, provider: str | None = None) -> Settings:
    load_dotenv()
    feeds_path = feeds_path or Path(os.environ.get("FEEDS_FILE", ROOT / "feeds.toml"))
    with open(feeds_path, "rb") as fh:
        cfg = tomllib.load(fh)
    s = cfg.get("settings", {})

    prov = (provider or os.environ.get("LLM_PROVIDER") or "none").strip().lower()
    if prov not in DEFAULT_MODELS:
        raise SystemExit(
            f"Unknown LLM_PROVIDER '{prov}'. Use one of: {', '.join(DEFAULT_MODELS)}"
        )

    api_key = ""
    if prov == "anthropic":
        api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    elif prov == "openai":
        api_key = os.environ.get("OPENAI_API_KEY", "")

    return Settings(
        title=s.get("title", "AI Trend Radar"),
        local_timezone=s.get("local_timezone", "Asia/Kolkata"),
        local_timezone_label=s.get("local_timezone_label", "IST"),
        days=int(os.environ.get("TREND_DAYS") or s.get("days", 7)),
        max_items=int(os.environ.get("MAX_ITEMS") or s.get("max_items", 40)),
        per_source_cap=int(s.get("per_source_cap", 6)),
        max_explain=int(os.environ.get("MAX_EXPLAIN") or 20),
        provider=prov,
        model=os.environ.get("LLM_MODEL") or DEFAULT_MODELS[prov],
        ollama_url=(os.environ.get("OLLAMA_URL") or "http://localhost:11434").rstrip("/"),
        api_key=api_key,
        openai_base_url=(os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/"),
        profile=os.environ.get("PROFILE") or DEFAULT_PROFILE,
        site_dir=Path(os.environ.get("SITE_DIR") or ROOT / "site"),
        data_dir=Path(os.environ.get("DATA_DIR") or ROOT / "data"),
        sources=cfg.get("sources", []),
        topics=cfg.get("topics", {}),
        ai_filter=cfg.get("ai_filter", {}).get("keywords", []),
        region=cfg.get("region", {}),
        career=cfg.get("career", {}),
    )
