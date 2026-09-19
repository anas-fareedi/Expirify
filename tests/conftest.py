import os
import sys
import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient

load_dotenv()

# Always isolate test database to in-memory SQLite unless TEST_DATABASE_URL is explicitly set
test_db = os.getenv("TEST_DATABASE_URL", "sqlite:///:memory:")
os.environ["DATABASE_URL"] = test_db
os.environ["SUPABASE_DB_URL"] = test_db

# Ensure workspace APP directory is in python path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from APP.main import app

@pytest.fixture(scope="session")
def client():
    """Session-wide TestClient triggering app lifespan (database creation)."""
    with TestClient(app, raise_server_exceptions=True) as test_client:
        yield test_client
