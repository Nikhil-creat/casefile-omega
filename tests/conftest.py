import os
import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from casefile.config import Settings  # noqa: E402
from casefile.engine import Casefile  # noqa: E402
from casefile.router import Router  # noqa: E402


@pytest.fixture(scope="session")
def vision():
    from casefile.vision import VisionPipeline

    return VisionPipeline(str(ROOT / "models" / "damage_cnn.pt"))


@pytest.fixture
def app(vision, tmp_path):
    """SQLite + in-process by default; set TEST_DATABASE_URL / TEST_REDIS_URL to run on Postgres + Redis."""
    url = os.getenv("TEST_DATABASE_URL") or f"sqlite:///{tmp_path / 'cf.db'}"
    redis_url = os.getenv("TEST_REDIS_URL", "")
    if os.getenv("TEST_DATABASE_URL"):
        import psycopg

        with psycopg.connect(url, autocommit=True) as c:
            c.execute("DROP SCHEMA public CASCADE")
            c.execute("CREATE SCHEMA public")
    if redis_url:
        import redis

        redis.Redis.from_url(redis_url).flushdb()
    core = Casefile(Settings(database_url=url, redis_url=redis_url, signing_key="s" * 40, vault_key="v" * 40), vision=vision)
    core.router = Router(core.infra, providers=[])
    yield core
    core.store.conn.close()


@pytest.fixture
def claim_id():
    return "CF-" + uuid.uuid4().hex[:8]
