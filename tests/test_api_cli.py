import json
import os
import tempfile
import unittest
from pathlib import Path

try:
    from fastapi.testclient import TestClient
    from typer.testing import CliRunner
    AVAILABLE = True
except ImportError:
    AVAILABLE = False

from bili_insight.config import Settings
from bili_insight.models import Manifest, Segment
from bili_insight.storage import Store
from bili_insight.pipeline import Ingestor


@unittest.skipUnless(AVAILABLE, "web/CLI test dependencies unavailable")
class APICLITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name); os.environ["BILI_INSIGHT_DATA_DIR"] = str(self.root)
        store = Store(self.root); manifest = Manifest(1, "V", "https://www.bilibili.com/video/BV1xx411c7mD", 1, "Fixture", 4, "complete", "complete", 1, "creator_subtitle")
        store.create(manifest); store.write_transcript(manifest, [Segment(0, 2, "exact API text", "creator_subtitle")])

    def tearDown(self): self.temp.cleanup(); os.environ.pop("BILI_INSIGHT_DATA_DIR", None)

    def test_api_contract(self):
        from bili_insight.api import create_app
        # TestClient owns an AnyIO portal thread and must be closed explicitly.
        # Leaking it makes the full suite hang under Docker's init/process limits.
        with TestClient(create_app(Settings.from_env()), base_url="http://127.0.0.1") as client:
            data = client.get("/api/videos/V/search", params={"q":"exact"}).json()
            self.assertEqual(data["results"][0]["text"], "exact API text")
            self.assertEqual(client.get("/").status_code, 200)
            health = client.get("/healthz")
            self.assertEqual(health.status_code, 200)
            self.assertEqual(health.json()["status"], "healthy")
            missing = client.get("/api/videos/missing")
            self.assertEqual(missing.status_code, 404)
            self.assertEqual(missing.json()["error"]["code"], "not_found")
            self.assertEqual(client.get("/", headers={"host":"evil.example"}).json()["error"]["code"], "host_not_allowed")
            blocked = client.delete("/api/videos/V", headers={"origin":"https://evil.example"})
            self.assertEqual(blocked.status_code, 403)

    def test_api_ingest_returns_video_id_and_export_downloads(self):
        from bili_insight.api import create_app
        store = Store(self.root)
        ingestor = Ingestor(Settings.from_env(), store)
        ingestor.probe = lambda url: {"id":"BVapi000000", "title":"Queued", "duration":2}
        ingestor.ingest_prepared = lambda prepared: prepared.manifest
        with TestClient(create_app(Settings.from_env(), ingestor), base_url="http://127.0.0.1") as client:
            response = client.post("/api/ingest", json={"url":"https://www.bilibili.com/video/BV1xx411c7mD"})
            self.assertEqual(response.status_code, 202)
            self.assertEqual(response.json()["video_id"], "BVapi000000")
            exported = client.get("/api/videos/V/export/markdown")
            self.assertEqual(exported.status_code, 200)
            self.assertIn("attachment", exported.headers["content-disposition"])
            self.assertIn("exact API text", exported.text)

    def test_cli_contract(self):
        from bili_insight.cli import app
        result = CliRunner().invoke(app, ["segment", "V", "--from", "0", "--to", "3", "--json"])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(json.loads(result.output)["segments"][0]["provenance"], "creator_subtitle")
        exported = CliRunner().invoke(app, ["export", "V", "--format", "markdown", "--output", str(self.root / "out.md")])
        self.assertEqual(exported.exit_code, 0, exported.output)
        self.assertEqual(json.loads(exported.output)["source_url"], "https://www.bilibili.com/video/BV1xx411c7mD")
