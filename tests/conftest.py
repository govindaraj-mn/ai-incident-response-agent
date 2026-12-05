import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    db_path = str(tmp_path / "test.db")
    monkeypatch.setenv("DATABASE_PATH", db_path)
    monkeypatch.setenv("AUTO_APPROVE_REMEDIATION", "false")
    from app import database as db
    db.configure(db_path)
    from app.simulator.scenarios import Simulator
    Simulator.reset()
    from app.rag import pipeline as rag
    rag.load_runbooks("app/rag/runbooks")
    yield db_path
