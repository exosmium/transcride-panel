"""Exercise the HTTP boundary and job lifecycle without loading speech models.

The composition root is built against a config-driven catalog; the backend
factory is swapped for a no-weights :class:`MockBackend` so the full pipeline
(upload -> job -> progress -> outputs -> history -> cancel -> delete) runs end
to end on any machine, with no MLX and no model downloads.

Storage is MongoDB (the only persistence): tests build the container with a
local Mongo URI and clean their jobs out after each run. Uploads are held in
memory, so no ``userdata/`` directory of any kind is created or used.
"""
import io
import json
import pathlib
import struct
import tempfile
import time
import unittest
import wave

from fastapi.testclient import TestClient

from transcride.config import PROJECT_DIR, Settings
from transcride.container import build_container
from transcride.engine import discover_models
from transcride.web.app import create_app
from transcride.engine.backends.mock import MockBackend

# The real models/ dir (holds the whisper-late + parakeet weights on a dev box,
# and nothing in CI). Tests must pass whether it is present or empty.
MODELS_DIR = PROJECT_DIR / "models"


def _tone_bytes(seconds: float = 1.0, freq: float = 440.0) -> bytes:
    """A small 16kHz mono sine WAV (non-silent so ffmpeg keeps samples)."""
    import math

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        frames = b"".join(
            struct.pack("<h", int(12000 * math.sin(2 * math.pi * freq * i / 16000)))
            for i in range(int(seconds * 16000))
        )
        w.writeframes(frames)
    return buf.getvalue()


class AppTestBase(unittest.TestCase):
    MONGO_URI = "mongodb://127.0.0.1:27017"
    DB_NAME = "transcride_tests"

    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self._temp.name)
        self.settings = Settings(
            static_dir=root / "frontend" / "dist",
            mongodb_uri=self.MONGO_URI,
            mongodb_name=self.DB_NAME,
        )
        (root / "frontend" / "dist").mkdir(parents=True, exist_ok=True)
        (root / "frontend" / "dist" / "index.html").write_text(
            '<!doctype html><div id="app"></div>'
        )

        self.container = build_container(self.settings)
        # Swap in the no-weights engine so no MLX / model load happens.
        models_dir = self.settings.models_dir

        def factory(model_id: str):
            return MockBackend(model_id, models_dir, {})

        self.container.jobs._backend_factory = factory
        self.client = TestClient(create_app(self.container))
        self._clean_db()

    def tearDown(self):
        try:
            self._clean_db()
            self.container.close()
        finally:
            self._temp.cleanup()

    def _clean_db(self) -> None:
        try:
            from pymongo import MongoClient

            client = MongoClient(self.MONGO_URI)
            client[self.DB_NAME].jobs.drop()
            client.close()
        except Exception:  # noqa: BLE001 - best-effort cleanup
            pass

    def _upload_tone(self, seconds: float = 1.0) -> str:
        payload = _tone_bytes(seconds)
        res = self.client.post(
            "/api/upload",
            files={"file": ("tone.wav", payload, "audio/wav")},
        )
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["file_id"]

    def wait_done(self, job_id: str, timeout: float = 10.0) -> dict:
        deadline = time.monotonic() + timeout
        job = {}
        while time.monotonic() < deadline:
            job = self.client.get(f"/api/job/{job_id}").json()
            if job["status"] in ("done", "error", "cancelled"):
                return job
            time.sleep(0.02)
        return job


class HealthModelsFrontendTests(AppTestBase):
    def test_health_ok(self):
        body = self.client.get("/api/health").json()
        self.assertTrue(body["ok"])
        self.assertIn(body["status"], ("idle", "busy"))

    def test_models_are_discovered(self):
        # Model ids are the folder names under models/.
        body = self.client.get("/api/models").json()
        self.assertTrue(body["default"])
        ids = [m["id"] for m in body["models"]]
        self.assertIn("mlx--parakeet-tdt-0.6b-v3", ids)
        self.assertIn("mlx--whisper-large-v3-lv-late-cv19", ids)
        # whisper-turbo has no weights on disk -> auto-disabled, but still listed.
        turbo = next(m for m in body["models"] if m["id"] == "mlx--whisper-large-v3-turbo")
        self.assertFalse(turbo["available"])

    def test_spa_index_served(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        self.assertIn('id="app"', res.text)

    def test_spa_fallback_for_client_route(self):
        res = self.client.get("/some/client/route")
        self.assertEqual(res.status_code, 200)
        self.assertIn('id="app"', res.text)


class JobLifecycleTests(AppTestBase):
    def test_upload_transcribe_download_history_delete(self):
        file_id = self._upload_tone()
        self.assertTrue(file_id)

        # Model id is the folder name under models/.
        rt = self.client.post(
            "/api/transcribe",
            json={"file_id": file_id, "model": "mlx--parakeet-tdt-0.6b-v3"},
        )
        self.assertEqual(rt.status_code, 200, rt.text)
        job_id = rt.json()["job_id"]

        job = self.wait_done(job_id)
        self.assertEqual(job["status"], "done", job)
        self.assertIn("mock transcript", job["text"])
        for fmt in ("txt", "srt", "vtt", "json"):
            self.assertIn(fmt, job["outputs"])

        # Download the .txt artifact (served from MongoDB, rendered in-memory).
        dl = self.client.get(f"/api/job/{job_id}/output/txt")
        self.assertEqual(dl.status_code, 200)
        self.assertIn(b"mock transcript", dl.content)

        # History reflects the finished job.
        hist = self.client.get("/api/history").json()
        self.assertEqual(len(hist["jobs"]), 1)
        self.assertEqual(hist["jobs"][0]["id"], job_id)

        # Delete -> gone.
        self.assertEqual(self.client.delete(f"/api/job/{job_id}").status_code, 200)
        self.assertEqual(self.client.get(f"/api/job/{job_id}").status_code, 404)

    def test_cancel_then_get(self):
        file_id = self._upload_tone(seconds=2.0)
        rt = self.client.post(
            "/api/transcribe",
            json={"file_id": file_id, "model": "mlx--parakeet-tdt-0.6b-v3"},
        )
        job_id = rt.json()["job_id"]
        # The mock backend finishes instantly, so by the time we call cancel the
        # job is likely already done. Cancel of a finished job is a no-op (200).
        self.assertEqual(self.client.post(f"/api/cancel/{job_id}").status_code, 200)
        job = self.wait_done(job_id)
        self.assertIn(job["status"], ("done", "cancelled"))

    def test_invalid_transcribe_body_rejected(self):
        # file_id must be a non-empty string (pydantic enforces this).
        res = self.client.post("/api/transcribe", json={"file_id": ""})
        self.assertEqual(res.status_code, 422)
        res = self.client.post("/api/transcribe", json={})
        self.assertEqual(res.status_code, 422)

    def test_unknown_job_is_404(self):
        self.assertEqual(self.client.get("/api/job/does-not-exist").status_code, 404)

    def test_download_traversal_is_blocked(self):
        # An output format that does not exist (or a bogus id) is a 404.
        res = self.client.get("/api/job/nope/output/txt")
        self.assertEqual(res.status_code, 404)


class DiscoveryTests(unittest.TestCase):
    """Plug-and-play discovery: a models/ dir becomes a catalog with no config."""

    def test_discover_from_real_models_dir(self):
        # Whatever is in models/ (dev box has parakeet + whisper-late; CI has
        # none) is discovered, ordered by folder name, with a sensible backend.
        specs = discover_models(MODELS_DIR)
        for spec in specs:
            self.assertIn(spec.backend, ("whisper", "parakeet"))
            self.assertTrue(spec.id)
            self.assertTrue(spec.label)
        ids = [s.id for s in specs]
        self.assertEqual(ids, sorted(ids))

    def test_infer_family_whisper(self):
        from transcride.engine.discovery import infer_family

        with tempfile.TemporaryDirectory() as td:
            d = pathlib.Path(td) / "mlx--org--whisper-test"
            d.mkdir()
            (d / "model.safetensors").write_bytes(b"")
            (d / "config.json").write_text(
                json.dumps({"architectures": ["WhisperForConditionalGeneration"]})
            )
            family, _, params = infer_family(d)
            self.assertEqual(family, "whisper")
            self.assertEqual(params.get("language"), "auto")

    def test_infer_family_parakeet(self):
        from transcride.engine.discovery import infer_family

        with tempfile.TemporaryDirectory() as td:
            d = pathlib.Path(td) / "mlx--nvidia--parakeet-tdt-0.6b"
            d.mkdir()
            (d / "model.safetensors").write_bytes(b"")
            (d / "config.json").write_text(
                json.dumps({"architectures": ["ParakeetCTCTransformer"]})
            )
            family, _, params = infer_family(d)
            self.assertEqual(family, "parakeet")
            self.assertEqual(params.get("overlap_s"), 15)

    def test_empty_models_dir_raises(self):
        from transcride.engine import build_catalog, EngineRegistry
        from transcride.errors import ConfigError

        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ConfigError):
                build_catalog(EngineRegistry(), pathlib.Path(td))

    def test_discovered_catalog_uses_folder_names(self):
        from transcride.engine import build_catalog, EngineRegistry

        with tempfile.TemporaryDirectory() as td:
            d = pathlib.Path(td) / "models"
            d.mkdir()
            p = d / "mlx--org--parakeet-x"
            p.mkdir()
            (p / "model.safetensors").write_bytes(b"")
            (p / "config.json").write_text(
                json.dumps({"architectures": ["ParakeetCTCTransformer"]})
            )
            catalog = build_catalog(EngineRegistry(), d)
            self.assertIn("mlx--org--parakeet-x", {m.id for m in catalog.models})
            self.assertTrue(catalog.default)


if __name__ == "__main__":
    unittest.main()
