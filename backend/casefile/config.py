"""Environment-driven settings. No secret has a usable default outside development."""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _secret(name: str) -> str:
    value = os.getenv(name, "")
    if value:
        if len(value) < 32 and os.getenv("CASEFILE_ENV", "development") == "production":
            raise RuntimeError(f"{name} must be at least 32 characters in production")
        return value
    if os.getenv("CASEFILE_ENV", "development") == "production":
        raise RuntimeError(f"{name} is required in production")
    return secrets.token_hex(32)  # per-process, development only


@dataclass
class Limits:
    max_steps: int = 12
    max_rework_cycles: int = 2
    max_tokens: int = 20_000
    max_wall_clock_seconds: float = 60.0
    max_budget_usd: float = 0.25


@dataclass
class Settings:
    env: str = field(default_factory=lambda: os.getenv("CASEFILE_ENV", "development"))
    database_url: str = field(default_factory=lambda: os.getenv("DATABASE_URL", "sqlite:///casefile.db"))
    redis_url: str = field(default_factory=lambda: os.getenv("REDIS_URL", ""))
    signing_key: str = field(default_factory=lambda: _secret("CASEFILE_SIGNING_KEY"))
    vault_key: str = field(default_factory=lambda: _secret("CASEFILE_VAULT_KEY"))
    model_path: str = field(default_factory=lambda: os.getenv("VISION_MODEL_PATH", str(ROOT / "models" / "damage_cnn.pt")))
    policy_dir: str = field(default_factory=lambda: os.getenv("POLICY_DIR", str(ROOT / "data" / "policies")))
    vision_url: str = field(default_factory=lambda: os.getenv("VISION_URL", ""))
    rag_url: str = field(default_factory=lambda: os.getenv("RAG_URL", ""))
    internal_token: str = field(default_factory=lambda: os.getenv("INTERNAL_TOKEN", ""))
    cors_origins: str = field(default_factory=lambda: os.getenv("CORS_ORIGINS", "http://localhost:8080"))
    orchestrator: str = field(default_factory=lambda: os.getenv("ORCHESTRATOR", "native"))
    two_person_payout: bool = field(default_factory=lambda: os.getenv("TWO_PERSON_PAYOUT", "false").lower() == "true")
    rate_limit_per_minute: int = field(default_factory=lambda: int(os.getenv("RATE_LIMIT_PER_MINUTE", "120")))
    limits: Limits = field(default_factory=lambda: Limits(
        max_steps=int(os.getenv("MAX_STEPS", "12")),
        max_rework_cycles=int(os.getenv("MAX_REWORK_CYCLES", "2")),
        max_tokens=int(os.getenv("MAX_TOKENS", "20000")),
        max_wall_clock_seconds=float(os.getenv("MAX_WALL_CLOCK_SECONDS", "60")),
        max_budget_usd=float(os.getenv("MAX_BUDGET_USD", "0.25")),
    ))
