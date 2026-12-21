# Copyright (c) 2026 IndyKite
"""The UI files are served from the configured directory."""

from types import SimpleNamespace

from app import main
from fastapi.staticfiles import StaticFiles
from fastapi.testclient import TestClient


def test_static_files_come_from_the_configured_directory(tmp_path):
    """A file of the configured directory is served, and nothing outside it."""
    (tmp_path / "app.js").write_text("// custom")
    main.app.state.ctx = SimpleNamespace(static=StaticFiles(directory=tmp_path))
    client = TestClient(main.app)
    assert client.get("/static/app.js").text == "// custom"
    assert client.get("/static/styles.css").status_code == 404
    assert client.get("/static/../main.py").status_code == 404
