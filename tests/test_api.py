import json
import threading
import time
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer

from app.main import Handler, SESSION_COOKIE, SESSION_TTL, SESSIONS


class StubResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self.payload


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.session_token = "feymanfield-api-test-session"
        SESSIONS[cls.session_token] = {
            "username": "test",
            "display_name": "API Test",
            "gpu_id": 0,
            "is_admin": False,
            "expires": time.time() + SESSION_TTL,
        }
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.port = cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def request(self, method, path, payload=None):
        conn = HTTPConnection("127.0.0.1", self.port)
        body = json.dumps(payload).encode() if payload is not None else None
        headers = {"Content-Type": "application/json"} if body else {}
        headers["Cookie"] = f"{SESSION_COOKIE}={self.session_token}"
        conn.request(method, path, body, headers)
        response = conn.getresponse()
        data = response.read()
        return response.status, json.loads(data)

    def test_health_and_models(self):
        status, health = self.request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(health["status"], "ok")
        status, models = self.request("GET", "/api/models")
        self.assertEqual(status, 200)
        self.assertTrue(any(m["id"] == "demo-image" for m in models["models"]))

    def test_ffprobe_binary_uses_bundled_wrapper_without_system_ffprobe(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from app import main

        with TemporaryDirectory() as temp:
            app_root = Path(temp)
            wrapper = app_root / "ffmpeg_wrappers" / "ffprobe"
            wrapper.parent.mkdir()
            wrapper.touch()
            ffmpeg = wrapper.with_name("ffmpeg")
            ffmpeg.touch()
            with patch("app.main.ENGINE_APP_DIR", app_root), patch("app.main.shutil.which", return_value=None):
                self.assertEqual(main._ffprobe_binary(), wrapper)
                self.assertEqual(main._ffmpeg_binary(), ffmpeg)

    def test_music_generation_validates_before_charge_and_queues_owned_job(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from app import main

        with patch("app.main.change_credits") as charge:
            status, result = self.request("POST", "/api/audio/music/generate", {"prompt": "  ", "instrumental": True})
            self.assertEqual(status, 400)
            charge.assert_not_called()

        valid_payload = {"prompt": "Soft piano", "instrumental": True, "duration_seconds": 5}
        with patch("app.main.music_model_status", return_value={"status": "not-installed"}), \
             patch("app.main.change_credits") as charge:
            status, result = self.request("POST", "/api/audio/music/generate", valid_payload)
            self.assertEqual(status, 409)
            charge.assert_not_called()

        with patch("app.main.music_model_status", return_value={"status": "ready"}), \
             patch("app.main.change_credits", return_value=None) as charge, \
             patch("app.main.credit_snapshot", return_value={"balance": 0}), \
             patch("app.main.spawn_user_task") as spawn:
            status, result = self.request("POST", "/api/audio/music/generate", valid_payload)
            self.assertEqual(status, 402)
            charge.assert_called_once()
            spawn.assert_not_called()

        with TemporaryDirectory() as temp:
            jobs_file = Path(temp) / "music-jobs.json"
            with patch("app.main.MUSIC_JOBS_FILE", jobs_file), \
                 patch("app.main.MUSIC_JOBS", {}), \
                 patch("app.main.music_model_status", return_value={"model_id": main.MUSIC_MODEL_ID, "status": "ready"}), \
                 patch("app.main.change_credits", return_value={"balance": 8}) as charge, \
                 patch("app.main.spawn_user_task") as spawn:
                status, result = self.request("POST", "/api/audio/music/generate", {
                    "prompt": "Gentle cinematic ambient synth", "instrumental": True,
                    "duration_seconds": 5, "seed": 17,
                })
                self.assertEqual(status, 202, result)
                self.assertEqual(result["credit_cost"], 1)
                charge.assert_called_once()
                self.assertEqual(charge.call_args.args[1], -1)
                spawn.assert_called_once_with(main._run_music_generation, result["id"])
                saved = json.loads(jobs_file.read_text(encoding="utf-8"))[0]
                self.assertEqual(saved["owner"], "test")
                self.assertEqual(saved["status"], "queued")
                self.assertEqual(saved["duration_requested"], 5)
                status, public = self.request("GET", f"/api/audio/music/jobs/{result['id']}")
                self.assertEqual(status, 200)
                self.assertEqual(public["owner"], "test")
                from app.main import SESSIONS
                original_user = SESSIONS[self.session_token]["username"]
                SESSIONS[self.session_token]["username"] = "other-test-user"
                try:
                    status, _ = self.request("GET", f"/api/audio/music/jobs/{result['id']}")
                    self.assertEqual(status, 404)
                finally:
                    SESSIONS[self.session_token]["username"] = original_user

    def test_sound_effects_validate_before_charge_and_queue_owned_job(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from app import main

        valid = {
            "prompt": "Ocean waves and distant seabirds, no music",
            "negative_prompt": "speech, music",
            "duration_seconds": 5,
            "seed": 25,
        }
        with patch("app.main.change_credits") as charge, patch("app.main.engine_request") as maestro:
            status, result = self.request("POST", "/api/audio/sfx/generate", {**valid, "prompt": " "})
            self.assertEqual(status, 400)
            charge.assert_not_called()
            maestro.assert_not_called()

        with patch("app.main.engine_request", return_value={"status": "missing"}), \
             patch("app.main.change_credits") as charge:
            status, result = self.request("POST", "/api/audio/sfx/generate", valid)
            self.assertEqual(status, 409)
            charge.assert_not_called()

        with patch("app.main.engine_request", return_value={"status": "ready"}), \
             patch("app.main.change_credits", return_value=None) as charge, \
             patch("app.main.credit_snapshot", return_value={"balance": 0}), \
             patch("app.main.spawn_user_task") as spawn:
            status, result = self.request("POST", "/api/audio/sfx/generate", valid)
            self.assertEqual(status, 402)
            charge.assert_called_once()
            spawn.assert_not_called()

        with TemporaryDirectory() as temp:
            jobs_file = Path(temp) / "sfx-jobs.json"
            with patch("app.main.SFX_JOBS_FILE", jobs_file), \
                 patch("app.main.SFX_JOBS", {}), \
                 patch("app.main.engine_request", return_value={"status": "ready"}), \
                 patch("app.main.change_credits", return_value={"balance": 8}) as charge, \
                 patch("app.main.spawn_user_task") as spawn:
                status, result = self.request("POST", "/api/audio/sfx/generate", valid)
                self.assertEqual(status, 202, result)
                self.assertEqual(result["credit_cost"], 1)
                charge.assert_called_once()
                self.assertEqual(charge.call_args.args[1], -1)
                spawn.assert_called_once_with(main._run_sound_effect_job, result["id"])
                saved = json.loads(jobs_file.read_text(encoding="utf-8"))[0]
                self.assertEqual(saved["owner"], "test")
                self.assertEqual(saved["status"], "queued")
                self.assertEqual(saved["duration_requested"], 5)
                status, public = self.request("GET", f"/api/audio/sfx/jobs/{result['id']}")
                self.assertEqual(status, 200)
                self.assertEqual(public["owner"], "test")
                original_user = SESSIONS[self.session_token]["username"]
                SESSIONS[self.session_token]["username"] = "other-test-user"
                try:
                    status, _ = self.request("GET", f"/api/audio/sfx/jobs/{result['id']}")
                    self.assertEqual(status, 404)
                finally:
                    SESSIONS[self.session_token]["username"] = original_user

    def test_sound_effects_menu_is_connected_to_accessible_ui(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        html = (root / "frontend" / "index.html").read_text(encoding="utf-8")
        script = (root / "frontend" / "audio-sound-effects.js").read_text(encoding="utf-8")
        self.assertIn('data-audio-workflow="Sound Effects"', html)
        self.assertNotIn('data-audio-workflow="Sound Effects" data-pending="true"', html)
        self.assertIn("audio-sound-effects.js", html)
        self.assertIn('role="dialog" aria-modal="true"', script)
        self.assertIn("/api/audio/sfx/generate", script)
        self.assertIn('accept="video/mp4,video/quicktime,video/webm,video/x-matroska,video/x-msvideo"', script)

    def test_mixer_combines_owned_tracks_into_valid_wav_without_charging(self):
        import subprocess
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from app import main

        ffmpeg = main._ffmpeg_binary()
        ffprobe = main._ffprobe_binary()
        if not ffmpeg or not ffprobe:
            self.skipTest("FFmpeg wrappers are not installed")
        with TemporaryDirectory() as temp:
            base = Path(temp)
            first, second = base / "first.wav", base / "second.wav"
            for path, frequency, duration in ((first, 330, 1), (second, 660, 1.5)):
                subprocess.run([str(ffmpeg), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", f"sine=frequency={frequency}:duration={duration}", "-c:a", "pcm_s16le", str(path)], check=True)
            with patch("app.main.DATA_DIR", base), \
                 patch("app.main.upload_belongs_to", side_effect=lambda path, owner: owner == "test" and Path(path).is_file()), \
                 patch("app.main.register_output") as register, \
                 patch("app.main.credit_snapshot", side_effect=AssertionError("offline mixer must not consult or charge Fotons")):
                status, result = self.request("POST", "/api/audio/mixer/generate", {"tracks": [{"path": str(first), "gain": 1}, {"path": str(second), "gain": 0.5}]})
            self.assertEqual(status, 200, result)
            self.assertEqual(result["status"], "completed")
            self.assertAlmostEqual(result["duration_seconds"], 1.5, places=2)
            output = base / "outputs" / Path(result["output"]).name
            self.assertTrue(output.is_file())
            self.assertGreater(output.stat().st_size, 44)
            metadata = subprocess.run([str(ffprobe), "-v", "error", "-show_entries", "stream=codec_name,sample_rate,channels", "-of", "json", str(output)], capture_output=True, text=True, check=True)
            stream = json.loads(metadata.stdout)["streams"][0]
            self.assertEqual(stream["codec_name"], "pcm_s16le")
            self.assertEqual(stream["sample_rate"], "48000")
            self.assertEqual(stream["channels"], 2)
            register.assert_called_once()

    def test_mixer_rejects_wrong_track_count_before_processing(self):
        status, result = self.request("POST", "/api/audio/mixer/generate", {"tracks": []})
        self.assertEqual(status, 400)
        self.assertIn("2 y 4", result["detail"])

    def test_revoice_validates_uploads_and_queues_owner_scoped_job(self):
        import subprocess
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from app import main

        ffmpeg = main._ffmpeg_binary()
        if not ffmpeg:
            self.skipTest("FFmpeg wrapper is unavailable")
        with TemporaryDirectory() as temp:
            root = Path(temp); video = root / "source.mp4"; voice = root / "reference.wav"
            subprocess.run([str(ffmpeg), "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=96x64:r=24:d=1", "-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-shortest", "-c:v", "libx264", "-c:a", "aac", str(video)], check=True)
            subprocess.run([str(ffmpeg), "-v", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=1", "-c:a", "pcm_s16le", str(voice)], check=True)
            payload = {"video_path": str(video), "voice_ref_path": str(voice), "diffusion_steps": 8, "cfg_rate": 0.5}
            with patch("app.main.upload_belongs_to", return_value=False), patch("app.main.change_credits") as charge:
                status, result = self.request("POST", "/api/audio/revoice/generate", payload)
                self.assertEqual(status, 400)
                charge.assert_not_called()
            jobs_file = root / "jobs.json"
            with patch("app.main.upload_belongs_to", side_effect=lambda path, owner: Path(path).is_file() and owner == "test"), \
                 patch("app.main.REVOICE_JOBS_FILE", jobs_file), patch("app.main.REVOICE_JOBS", {}), \
                 patch("app.main.change_credits", return_value={"balance": 5}) as charge, \
                 patch("app.main.spawn_user_task") as spawn:
                status, result = self.request("POST", "/api/audio/revoice/generate", payload)
                self.assertEqual(status, 202, result)
                self.assertEqual(result["credit_cost"], 5)
                charge.assert_called_once()
                self.assertEqual(charge.call_args.args[1], -5)
                spawn.assert_called_once_with(main._run_revoice_job, result["id"])
                saved = json.loads(jobs_file.read_text(encoding="utf-8"))[0]
                self.assertEqual(saved["owner"], "test")
                self.assertEqual(saved["status"], "queued")
                status, public = self.request("GET", f"/api/audio/revoice/jobs/{result['id']}")
                self.assertEqual(status, 200)
                self.assertEqual(public["owner"] if "owner" in public else saved["owner"], "test")
                from app.main import SESSIONS
                original = SESSIONS[self.session_token]["username"]
                SESSIONS[self.session_token]["username"] = "other-test-user"
                try:
                    status, _ = self.request("GET", f"/api/audio/revoice/jobs/{result['id']}")
                    self.assertEqual(status, 404)
                finally:
                    SESSIONS[self.session_token]["username"] = original

    def test_revoice_menu_has_real_workflow_and_not_placeholder(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        html = (root / "frontend" / "index.html").read_text(encoding="utf-8")
        script = (root / "frontend" / "audio-revoice.js").read_text(encoding="utf-8")
        self.assertIn('data-audio-module="DoblajeVideos">Revoice', html)
        self.assertIn("audio-revoice.js", html)
        self.assertIn("/api/audio/revoice/generate", script)
        self.assertIn("/api/audio/revoice/jobs/", script)

    def test_mixer_is_connected_and_not_marked_pending(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        html = (root / "frontend" / "index.html").read_text(encoding="utf-8")
        script = (root / "frontend" / "audio-mixer.js").read_text(encoding="utf-8")
        self.assertIn('data-audio-workflow="Mixer"', html)
        self.assertNotIn('data-audio-workflow="Mixer" data-pending="true"', html)
        self.assertIn("audio-mixer.js", html)
        self.assertIn("/api/audio/mixer/generate", script)

    def test_upload_endpoint_is_free_but_remains_authenticated(self):
        from unittest.mock import patch
        from app import main

        class UploadResponse:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def read(self): return b'{"path":"/tmp/source.wav"}'

        conn = HTTPConnection("127.0.0.1", self.port)
        body = b"--audit-boundary\r\nContent-Disposition: form-data; name=\"file\"; filename=\"source.wav\"\r\nContent-Type: audio/wav\r\n\r\nplaceholder\r\n--audit-boundary--\r\n"
        with patch("app.main.urlopen", return_value=UploadResponse()), \
             patch("app.main.register_upload", return_value="/owned/source.wav"), \
             patch("app.main.credit_snapshot", side_effect=AssertionError("upload must not require Fotons")):
            conn.request("POST", "/api/uploads", body, {"Cookie": f"{SESSION_COOKIE}={self.session_token}", "Content-Type": "multipart/form-data; boundary=audit-boundary", "Content-Length": str(len(body))})
            response = conn.getresponse()
            result = json.loads(response.read())
        self.assertEqual(response.status, 200, result)
        self.assertEqual(result["path"], "/owned/source.wav")

    def test_h3_reference_controls_match_frontend_selectors(self):
        from pathlib import Path
        html = (Path(__file__).resolve().parents[1] / "frontend" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="h3-reference-control"', html)
        self.assertIn('id="h3-reference-inputs"', html)
        self.assertIn('id="h3-reference-capability-note"', html)

    def test_removed_studio_audio_and_editor_are_not_exposed(self):
        conn = HTTPConnection("127.0.0.1", self.port)
        conn.request("GET", "/")
        response = conn.getresponse()
        html = response.read().decode("utf-8")
        self.assertEqual(response.status, 200)
        self.assertNotIn('data-view="studio-audio"', html)
        self.assertNotIn('data-view="editor"', html)
        self.assertNotIn("audio-studio.js", html)
        self.assertNotIn("editor-studio.js", html)
        status, result = self.request("GET", "/api/editor/projects")
        self.assertEqual(status, 404)
        self.assertEqual(result["detail"], "Ruta no encontrada")

    def test_generation_and_canvas(self):
        status, job = self.request("POST", "/api/generations", {"prompt": "prueba", "model_id": "demo-image", "kind": "image"})
        self.assertEqual(status, 202)
        self.assertEqual(job["status"], "queued")
        status, project = self.request("POST", "/api/canvas/projects", {"name": "test"})
        self.assertEqual(status, 201)
        status, node = self.request("POST", f"/api/canvas/projects/{project['id']}/nodes", {"type": "prompt", "data": {"prompt": "Una escena cinematográfica"}})
        self.assertEqual(status, 201)
        self.assertEqual(node["type"], "prompt")
        status, result = self.request("GET", "/api/canvas/projects")
        self.assertEqual(status, 200)
        saved = next(item for item in result["projects"] if item["id"] == project["id"])
        self.assertEqual(saved["nodes"], [node])
        status, updated = self.request("POST", f"/api/canvas/projects/{project['id']}/nodes/{node['id']}/save", {"data": {"prompt": "Instrucción guardada"}})
        self.assertEqual(status, 200)
        self.assertEqual(updated["data"]["prompt"], "Instrucción guardada")
        status, model_node = self.request("POST", f"/api/canvas/projects/{project['id']}/nodes", {"type": "model"})
        self.assertEqual(status, 201)
        status, edge = self.request("POST", f"/api/canvas/projects/{project['id']}/edges", {"source": node["id"], "target": model_node["id"]})
        self.assertEqual(status, 201)
        status, result = self.request("GET", "/api/canvas/projects")
        saved = next(item for item in result["projects"] if item["id"] == project["id"])
        self.assertEqual(saved["edges"], [edge])
        original_user = SESSIONS[self.session_token]["username"]
        SESSIONS[self.session_token]["username"] = "other-test-user"
        try:
            status, result = self.request("GET", "/api/canvas/projects")
            self.assertEqual(status, 200)
            self.assertNotIn(project["id"], [item["id"] for item in result["projects"]])
            status, result = self.request("POST", f"/api/canvas/projects/{project['id']}/nodes", {"type": "prompt"})
            self.assertEqual(status, 404)
        finally:
            SESSIONS[self.session_token]["username"] = original_user

    def test_canvas_project_and_node_writes_do_not_require_fotons(self):
        from unittest.mock import patch
        with patch("app.main.credit_snapshot", return_value={"balance": 0}):
            status, project = self.request("POST", "/api/canvas/projects", {"name": "Sin costo"})
            self.assertEqual(status, 201)
            status, node = self.request("POST", f"/api/canvas/projects/{project['id']}/nodes", {"type": "prompt"})
            self.assertEqual(status, 201)

    def test_canvas_frontend_exposes_project_node_edit_and_connection_controls(self):
        from pathlib import Path
        html = (Path(__file__).resolve().parents[1] / "frontend" / "index.html").read_text(encoding="utf-8")
        for control in ("canvas-project-select", "canvas-project-name", "canvas-add-prompt", "canvas-add-model", "canvas-edge-source", "canvas-edge-target", "canvas-connect-button", "canvas-edge-list", "canvas-run-button", "canvas-result"):
            self.assertIn(f'id="{control}"', html)
        script = (Path(__file__).resolve().parents[1] / "frontend" / "app.js").read_text(encoding="utf-8")
        self.assertIn("function renderCanvasProject", script)
        self.assertIn("saveCanvasPrompt", script)
        self.assertIn("saveCanvasModel", script)
        self.assertIn("connectCanvasNodes", script)
        self.assertIn("runCanvasProject", script)
        self.assertIn('api("/api/generations"', script)

    def test_canvas_validates_projects_and_node_payloads(self):
        status, result = self.request("POST", "/api/canvas/projects", {"name": " "})
        self.assertEqual(status, 400)
        status, project = self.request("POST", "/api/canvas/projects", {"name": "<script>alert(1)</script>"})
        self.assertEqual(status, 201)
        self.assertEqual(project["name"], "<script>alert(1)</script>")
        for payload in (
            {"type": "unknown"},
            {"type": "prompt", "x": float("nan")},
            {"type": "prompt", "x": -1},
            {"type": "prompt", "data": []},
        ):
            status, _ = self.request("POST", f"/api/canvas/projects/{project['id']}/nodes", payload)
            self.assertEqual(status, 400, payload)
        status, _ = self.request("POST", f"/api/canvas/projects/{project['id']}/edges", {"source": "unknown", "target": "also-unknown"})
        self.assertEqual(status, 400)

    def test_photo_video_plan_writes_script_without_planning_images_early(self):
        from unittest.mock import patch
        written = {"script": "Guion de narración completo.", "planner_model": "gpt-4o-mini"}
        preliminary_plan = {"script": written["script"], "clip_plans": [{"image_prompt": "discarded"}], "planner_model": "gpt-4o-mini"}
        with patch("app.main.urlopen", side_effect=[StubResponse(written), StubResponse(preliminary_plan)]) as request:
            status, result = self.request("POST", "/api/youtube/photo-videos/plan", {"idea": "La luz del Sol"})
        self.assertEqual(status, 200)
        self.assertEqual(result["developed"], written["script"])
        self.assertEqual(result["word_count"], 4)
        self.assertNotIn("clip_plans", result)
        self.assertEqual(request.call_count, 1)

    def test_photo_prompts_are_one_to_one_with_measured_audio_segments(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        words = [
            {"text": "Inicio", "start": 0.1, "end": 0.6},
            {"text": "primero.", "start": 24.7, "end": 25.1},
            {"text": "Después", "start": 25.2, "end": 25.7},
            {"text": "cierre.", "start": 51.9, "end": 52.2},
        ]
        with tempfile.TemporaryDirectory() as temp:
            data_dir = Path(temp)
            outputs = data_dir / "outputs"
            outputs.mkdir()
            narration = outputs / "narration.wav"
            narration.write_bytes(b"test wav placeholder")
            aligned = [
                {"sequence": 1, "start": 0.0, "end": 25.0, "duration_seconds": 25.0, "image_prompt": "A documentary image for the first spoken segment."},
                {"sequence": 2, "start": 25.0, "end": 50.0, "duration_seconds": 25.0, "image_prompt": "A documentary image for the second spoken segment."},
                {"sequence": 3, "start": 50.0, "end": 52.4, "duration_seconds": 2.4, "image_prompt": "A documentary image for the final spoken segment."},
            ]
            with patch("app.main.DATA_DIR", data_dir), \
                 patch("app.main._measure_audio_duration", return_value=52.4), \
                 patch("app.main._align_photo_narration", return_value=words), \
                 patch("app.main.engine_request", return_value={"segments": aligned, "planner_model": "gpt-4o-mini"}) as planner:
                status, result = self.request("POST", "/api/youtube/photo-videos/prompts", {
                    "script": "Guion completo de prueba.",
                    "visual_direction": "Explica con dibujos animados cómo funciona un ajolote.",
                    "narration_audio_path": str(narration),
                    "duration_seconds": 600,
                })
        self.assertEqual(status, 200)
        self.assertEqual(result["duration_seconds"], 52.4)
        self.assertEqual(result["image_count"], 3)
        self.assertEqual([clip["narration_excerpt"] for clip in result["clips"]], ["Inicio primero.", "Después", "cierre."])
        payload = planner.call_args.kwargs["payload"]
        self.assertEqual(planner.call_args.args[0], "/api/v1/photo-videos/visual-prompts")
        self.assertEqual(len(payload["segments"]), 3)
        self.assertEqual(payload["segments"][1]["narration_excerpt"], "Después")
        self.assertEqual(payload["visual_direction"], "Explica con dibujos animados cómo funciona un ajolote.")
        self.assertEqual([plan["sequence"] for plan in result["clip_plans"]], [1, 2, 3])

    def test_photo_prompts_reject_audio_paths_outside_outputs(self):
        from unittest.mock import patch
        with patch("app.main._align_photo_narration") as align, \
             patch("app.main.engine_request") as planner:
            status, result = self.request("POST", "/api/youtube/photo-videos/prompts", {
                "script": "Guion", "narration_audio_path": "/etc/passwd",
            })
        self.assertEqual(status, 400)
        self.assertIn("carpeta de salidas", result["detail"])
        align.assert_not_called()
        planner.assert_not_called()

    def test_photo_assembly_rejects_gapped_timeline_before_ffmpeg(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            data_dir = Path(temp)
            outputs = data_dir / "outputs"
            outputs.mkdir()
            narration = outputs / "narration.wav"
            narration.write_bytes(b"audio fixture")
            image = data_dir / "still.jpg"
            image.write_bytes(b"image fixture")
            images = [
                {"sequence": 1, "start": 0, "end": 24, "duration_seconds": 24, "image_path": "one.jpg"},
                {"sequence": 2, "start": 25, "end": 50, "duration_seconds": 25, "image_path": "two.jpg"},
                {"sequence": 3, "start": 50, "end": 52.4, "duration_seconds": 2.4, "image_path": "three.jpg"},
            ]
            with patch("app.main.DATA_DIR", data_dir), \
                 patch("app.main._measure_audio_duration", return_value=52.4), \
                 patch("app.main._find_engine_output", return_value=image), \
                 patch("app.main.subprocess.run") as ffmpeg:
                status, result = self.request("POST", "/api/youtube/photo-videos/assemble", {
                    "images": images, "narration_audio_path": str(narration),
                })
        self.assertEqual(status, 400)
        self.assertIn("gap", result["detail"])
        ffmpeg.assert_not_called()

    def test_photo_assembly_muxes_audio_and_real_duration(self):
        import subprocess
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            data_dir = Path(temp)
            outputs = data_dir / "outputs"
            outputs.mkdir()
            narration = outputs / "narration.wav"
            subprocess.run([
                "ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=2.4",
                "-c:a", "pcm_s16le", str(narration),
            ], capture_output=True, text=True, check=True, timeout=30)
            image = outputs / "still.ppm"
            image.write_text("P3\n2 2\n255\n255 0 0 0 255 0 0 0 255 255 255 0\n", encoding="ascii")
            with patch("app.main.DATA_DIR", data_dir):
                status, result = self.request("POST", "/api/youtube/photo-videos/assemble", {
                    "images": [{"sequence": 1, "start": 0, "end": 2.4, "duration_seconds": 2.4, "image_path": str(image)}],
                    "narration_audio_path": str(narration),
                })
            self.assertEqual(status, 201, result)
            final = outputs / result["output_url"].rsplit("/", 1)[-1]
            probe = subprocess.run([
                "ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,duration",
                "-of", "json", str(final),
            ], capture_output=True, text=True, check=True, timeout=30)
            media = json.loads(probe.stdout)
            self.assertEqual({stream["codec_type"] for stream in media["streams"]}, {"video", "audio"})
            video_duration = next(float(stream["duration"]) for stream in media["streams"] if stream["codec_type"] == "video")
            audio_duration = next(float(stream["duration"]) for stream in media["streams"] if stream["codec_type"] == "audio")
            self.assertGreaterEqual(video_duration + 0.01, audio_duration)
            self.assertGreaterEqual(audio_duration + 0.02, float(result["duration_seconds"]))
            self.assertAlmostEqual(float(result["duration_seconds"]), 2.4, delta=0.03)
            self.assertAlmostEqual(float(media["format"]["duration"]), 2.4, delta=0.15)

    def test_install_rejects_http(self):
        status, _ = self.request("POST", "/api/models/sdxl-local/install", {"source_url": "http://example.com/model"})
        self.assertEqual(status, 400)

    def test_models_include_maestro_audio_catalog(self):
        from unittest.mock import patch
        catalog = {"models": [
            {"model_type": "qwen3_tts_customvoice", "name": "Qwen Voice", "family": "tts", "is_downloaded": True},
            {"model_type": "flux", "name": "Flux", "family": "flux", "is_downloaded": True},
        ]}
        with patch("app.main.engine_request", return_value=catalog):
            status, result = self.request("GET", "/api/models")
        self.assertEqual(status, 200)
        audio = [model for model in result["models"] if model.get("kind") == "audio"]
        self.assertEqual(len(audio), 1)
        self.assertEqual(audio[0]["id"], "maestro:qwen3_tts_customvoice")
        self.assertEqual(audio[0]["status"], "ready")

    def test_models_expose_active_maestro_download_state(self):
        from unittest.mock import patch

        catalog = {"models": [
            {"model_type": "flux", "name": "Flux", "family": "flux", "is_downloaded": False},
        ]}

        def maestro_response(path, **kwargs):
            if path == "/api/v1/models":
                return catalog
            if path == "/api/v1/models/downloads/status":
                return {"downloads": {"flux": {"status": "downloading"}}}
            raise AssertionError(f"Unexpected Maestro request: {path}")

        with patch("app.main.engine_request", side_effect=maestro_response):
            status, result = self.request("GET", "/api/models")

        self.assertEqual(status, 200)
        flux = next(model for model in result["models"] if model["id"] == "maestro:flux")
        self.assertEqual(flux["status"], "downloading")

    def test_audio_job_uses_maestro_audio_contract(self):
        from unittest.mock import patch
        from app.main import run_maestro_job
        model = {"id": "maestro:index_tts2", "maestro_model_type": "index_tts2", "name": "Index TTS", "status": "ready"}
        job = {"id": "audio-test", "prompt": "Hola, mundo.", "model_id": model["id"], "kind": "audio", "duration": 4, "audio_guide": "/tmp/reference.wav", "audio_guide2": "/tmp/reference2.wav", "audio_prompt_type": "AB2", "temperature": 0.6, "seed": 42, "status": "queued"}
        calls = []
        def maestro_call(path, method="GET", payload=None, timeout=10):
            calls.append((path, method, payload))
            if path == "/api/v1/generate": return {"job_id": "upstream-audio"}
            if path == "/api/v1/status/upstream-audio": return {"status": "completed", "output_files": []}
            return {}
        with patch("app.main.engine_image_models", return_value=[]), \
             patch("app.main.engine_video_models", return_value=[]), \
             patch("app.main.engine_audio_models", return_value=[{**model, "status": "ready"}]), \
             patch("app.main.engine_request", side_effect=maestro_call), \
             patch("app.main.release_engine_model"), \
             patch("app.main.time.time", side_effect=[10000, 20000]):
            run_maestro_job(job, model)
        payload = next(call[2] for call in calls if call[0] == "/api/v1/generate")
        self.assertEqual(payload["generation_mode"], "audio")
        self.assertEqual(payload["model_type"], "index_tts2")
        self.assertEqual(payload["prompt"], "Hola, mundo.")
        self.assertEqual(payload["audio_guide"], "/tmp/reference.wav")
        self.assertEqual(payload["audio_prompt_type"], "AB2")
        self.assertEqual(payload["audio_guide2"], "/tmp/reference2.wav")
        self.assertEqual(payload["temperature"], 0.6)
        self.assertEqual(payload["seed"], 42)
        self.assertEqual(job["status"], "completed")

    def _capture_ltx25_generation_payload(self, mode, references):
        from unittest.mock import patch
        from app.main import run_maestro_job
        model = {"id": "maestro:ltx2_25", "maestro_model_type": "ltx2_25", "name": "LTX-2.5", "status": "ready"}
        job = {"id": f"ltx25-{mode}", "prompt": "A documentary test shot", "model_id": model["id"], "mode": mode, "kind": "video", "duration": 5, "references": references, "ratio": "16:9", "resolution": "720p", "status": "queued"}
        calls = []
        def maestro_call(path, method="GET", payload=None, timeout=10):
            calls.append((path, method, payload))
            if path == "/api/v1/generate": return {"job_id": f"upstream-{mode}"}
            if path == f"/api/v1/status/upstream-{mode}": return {"status": "completed", "output_files": []}
            return {}
        with patch("app.main.engine_image_models", return_value=[]), \
             patch("app.main.engine_video_models", return_value=[model]), \
             patch("app.main.engine_audio_models", return_value=[]), \
             patch("app.main.engine_request", side_effect=maestro_call), \
             patch("app.main.release_engine_model"), \
             patch("app.main.update_job"):
            run_maestro_job(job, model)
        return next(call[2] for call in calls if call[0] == "/api/v1/generate")

    def test_ltx25_text_to_video_requests_nad_decoder(self):
        payload = self._capture_ltx25_generation_payload("Text2Video", [])
        self.assertEqual(payload["ltx25_video_vae"], "nad")

    def test_ltx25_image_to_video_requests_nad_decoder(self):
        payload = self._capture_ltx25_generation_payload("Image2Video", ["/tmp/photo-reference.png"])
        self.assertEqual(payload["ltx25_video_vae"], "nad")
        self.assertEqual(payload["image_start"], "/tmp/photo-reference.png")

    def test_ltx25_msr_api_requires_references_before_charging_or_queueing(self):
        from unittest.mock import patch
        model = {"id": "maestro:ltx2_25", "name": "LTX-2.5 Distilled", "provider": "maestro", "kind": "video", "maestro_model_type": "ltx2_25"}
        with patch("app.main.model_by_id", return_value=model), \
             patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}), \
             patch("app.main.change_credits", return_value={"balance": 10}) as charge, \
             patch("app.main.spawn_user_task") as enqueue:
            status, result = self.request("POST", "/api/generations", {
                "prompt": "Use multiple visual references", "model_id": model["id"], "kind": "video",
                "mode": "LTX25MSR", "references": [],
            })
        self.assertEqual(status, 400)
        self.assertIn("requiere de 1 a 5", result["detail"])
        charge.assert_not_called()
        enqueue.assert_not_called()

    def test_ltx25_msr_api_rejects_too_many_references_before_charge(self):
        from unittest.mock import patch
        model = {"id": "maestro:ltx2_25", "name": "LTX-2.5 Distilled", "provider": "maestro", "kind": "video", "maestro_model_type": "ltx2_25"}
        with patch("app.main.model_by_id", return_value=model), \
             patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}), \
             patch("app.main.change_credits", return_value={"balance": 10}) as charge, \
             patch("app.main.spawn_user_task") as enqueue:
            status, result = self.request("POST", "/api/generations", {
                "prompt": "Use multiple visual references", "model_id": model["id"], "kind": "video",
                "mode": "LTX25MSR", "references": [f"/tmp/reference-{i}.png" for i in range(6)],
            })
        self.assertEqual(status, 400)
        self.assertIn("requiere de 1 a 5", result["detail"])
        charge.assert_not_called()
        enqueue.assert_not_called()

    def test_ltx25_msr_api_rejects_unowned_path_before_charge(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        model = {"id": "maestro:ltx2_25", "name": "LTX-2.5 Distilled", "provider": "maestro", "kind": "video", "maestro_model_type": "ltx2_25"}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); outside = root / "outside.png"; outside.write_bytes(b"not an image")
            with patch("app.main.ENGINE_APP_DIR", root), \
                 patch("app.main.model_by_id", return_value=model), \
                 patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}), \
                 patch("app.main.change_credits", return_value={"balance": 10}) as charge, \
                 patch("app.main.spawn_user_task") as enqueue:
                status, result = self.request("POST", "/api/generations", {
                    "prompt": "Use multiple visual references", "model_id": model["id"], "kind": "video",
                    "mode": "LTX25MSR", "references": [str(outside)],
                })
        self.assertEqual(status, 400)
        self.assertIn("ya no está disponible", result["detail"])
        charge.assert_not_called()
        enqueue.assert_not_called()

    def test_ltx25_msr_api_accepts_owned_reference_images(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from PIL import Image
        model = {"id": "maestro:ltx2_25", "name": "LTX-2.5 Distilled", "provider": "maestro", "kind": "video", "maestro_model_type": "ltx2_25"}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); uploads = root / "uploads"; uploads.mkdir(); refs=[]
            for i in range(2):
                ref=uploads/f"reference-{i}.png"; Image.new("RGB",(32,32),(i*30,40,80)).save(ref); refs.append(str(ref))
            with patch("app.main.ENGINE_APP_DIR", root), \
                 patch("app.main.upload_belongs_to", return_value=True), \
                 patch("app.main.model_by_id", return_value=model), \
                 patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}), \
                 patch("app.main.change_credits", return_value={"balance": 5}) as charge, \
                 patch("app.main.spawn_user_task") as enqueue:
                status, result = self.request("POST", "/api/generations", {
                    "prompt": "Use the references to animate the same character", "model_id": model["id"],
                    "kind": "video", "mode": "LTX25MSR", "references": refs,
                })
        self.assertEqual(status, 202)
        self.assertEqual(result["references"], refs)
        charge.assert_called_once()
        enqueue.assert_called_once()

    def test_ltx25_msr_builds_maestro_payload_with_all_reference_images(self):
        payload = self._capture_ltx25_generation_payload("LTX25MSR", ["/tmp/a.png", "/tmp/b.png"])
        from app.main import LTX25_MSR_FILENAME, LTX25_MSR_PATH
        self.assertTrue(payload["custom_settings"]["ltx25_msr_enabled"])
        self.assertEqual(payload["custom_settings"]["ltx25_msr_images"], ["/tmp/a.png", "/tmp/b.png"])
        self.assertEqual(payload["custom_settings"]["ltx25_msr_lora_path"], str(LTX25_MSR_PATH))
        self.assertIn(LTX25_MSR_FILENAME, payload["activated_loras"])
        self.assertEqual(payload["image_start"], "/tmp/a.png")

    def test_video_extend_requires_source_before_charge_or_queue(self):
        from unittest.mock import patch
        model = {"id": "maestro:ltx2_25", "name": "LTX-2.5 Distilled", "provider": "maestro", "kind": "video", "maestro_model_type": "ltx2_25", "status": "ready"}
        with patch("app.main.model_by_id", return_value=model), \
             patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}), \
             patch("app.main.engine_request", return_value={"video_continuation": True}), \
             patch("app.main.change_credits") as charge, \
             patch("app.main.spawn_user_task") as enqueue:
            status, result = self.request("POST", "/api/generations", {
                "prompt": "Continue the scene naturally", "model_id": model["id"], "kind": "video",
                "mode": "Video2Extend", "video_source": "",
            })
        self.assertEqual(status, 400)
        self.assertIn("Selecciona el video", result["detail"])
        charge.assert_not_called()
        enqueue.assert_not_called()

    def test_video_source_cannot_be_injected_into_other_generation_modes(self):
        from unittest.mock import patch
        model = {"id": "maestro:ltx2_25", "name": "LTX-2.5 Distilled", "provider": "maestro", "kind": "video", "maestro_model_type": "ltx2_25", "status": "ready"}
        with patch("app.main.model_by_id", return_value=model), \
             patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}), \
             patch("app.main.change_credits") as charge, \
             patch("app.main.spawn_user_task") as enqueue:
            status, result = self.request("POST", "/api/generations", {
                "prompt": "Generate from text", "model_id": model["id"], "kind": "video",
                "mode": "Text2Video", "video_source": "/etc/passwd",
            })
        self.assertEqual(status, 400)
        self.assertIn("solo se admite", result["detail"])
        charge.assert_not_called()
        enqueue.assert_not_called()

    def test_text2video_frontend_requires_a_prompt(self):
        from pathlib import Path
        script = (Path(__file__).resolve().parents[1] / "frontend" / "app.js").read_text(encoding="utf-8")
        self.assertIn('selectedMode==="Text2Video"&&!$("#prompt").value.trim()', script)
        self.assertIn("Escribe una descripción para generar el video", script)

    def test_audio_image2video_requires_image_and_audio_before_charge(self):
        from unittest.mock import patch
        model = {"id": "maestro:ltx2_25", "name": "LTX-2.5 Distilled", "provider": "maestro", "kind": "video", "maestro_model_type": "ltx2_25", "supports_audio_image2video": True, "status": "ready"}
        with patch("app.main.model_by_id", return_value=model), \
             patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}), \
             patch("app.main.change_credits") as charge, \
             patch("app.main.spawn_user_task") as enqueue:
            status, result = self.request("POST", "/api/generations", {
                "prompt": "Animate the image to the sound", "model_id": model["id"], "kind": "video",
                "mode": "Audio+Imagen2Video", "references": [], "audio_guide": "",
            })
        self.assertEqual(status, 400)
        self.assertIn("imagen inicial y un archivo de audio", result["detail"])
        charge.assert_not_called()
        enqueue.assert_not_called()

    def test_audio_image2video_queues_valid_owned_image_and_measured_audio(self):
        import json
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch
        from PIL import Image
        model = {"id": "maestro:ltx2_25", "name": "LTX-2.5 Distilled", "provider": "maestro", "kind": "video", "maestro_model_type": "ltx2_25", "supports_audio_image2video": True, "supports_start_frame": False, "supports_ref_images": False, "status": "ready"}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); uploads = root / "uploads"; uploads.mkdir(); image = uploads / "start.png"; Image.new("RGB", (32, 32), "blue").save(image); audio = uploads / "guide.mp3"; audio.write_bytes(b"test audio")
            jobs_file = root / "jobs.json"; jobs_file.write_text("[]", encoding="utf-8")
            probe = SimpleNamespace(returncode=0, stdout=json.dumps({"format": {"duration": "5.0"}, "streams": [{"codec_type": "audio", "duration": "5.0"}]}))
            with patch("app.main.ENGINE_APP_DIR", root), \
                 patch("app.main.JOB_FILE", jobs_file), \
                 patch("app.main.upload_belongs_to", return_value=True), \
                 patch("app.main.subprocess.run", return_value=probe) as ffprobe, \
                 patch("app.main.shutil.which", return_value="/tmp/feymanfield/vendor/feyman-engine/app/ffmpeg_wrappers/ffprobe"), \
                 patch("app.main.model_by_id", return_value=model), \
                 patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}), \
                 patch("app.main.change_credits", return_value={"balance": 5}) as charge, \
                 patch("app.main.spawn_user_task") as enqueue:
                status, result = self.request("POST", "/api/generations", {
                    "prompt": "Animate the image to the sound", "model_id": model["id"], "kind": "video",
                    "mode": "Audio+Imagen2Video", "duration": 5, "references": [str(image)],
                    "audio_guide": str(audio), "audio_duration_seconds": 999,
                })
            self.assertEqual(status, 202)
            self.assertEqual(result["references"], [str(image)])
            self.assertEqual(result["audio_guide"], str(audio))
            self.assertEqual(result["audio_duration_seconds"], 5.0)
            ffprobe.assert_called_once()
            charge.assert_called_once()
            enqueue.assert_called_once()

    def test_audio_image2video_rejects_unowned_audio_before_charge(self):
        import tempfile
        from pathlib import Path
        from PIL import Image
        from unittest.mock import patch
        model = {"id": "maestro:ltx2_25", "name": "LTX-2.5 Distilled", "provider": "maestro", "kind": "video", "maestro_model_type": "ltx2_25", "supports_audio_image2video": True, "status": "ready"}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); uploads = root / "uploads"; uploads.mkdir(); image = uploads / "start.png"; Image.new("RGB", (32, 32), "blue").save(image); audio = root / "outside.mp3"; audio.write_bytes(b"not owned")
            with patch("app.main.ENGINE_APP_DIR", root), \
                 patch("app.main.upload_belongs_to", return_value=True), \
                 patch("app.main.model_by_id", return_value=model), \
                 patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}), \
                 patch("app.main.change_credits") as charge, \
                 patch("app.main.spawn_user_task") as enqueue:
                status, result = self.request("POST", "/api/generations", {
                    "prompt": "Animate the image to the sound", "model_id": model["id"], "kind": "video",
                    "mode": "Audio+Imagen2Video", "duration": 5, "references": [str(image)],
                    "audio_guide": str(audio), "audio_duration_seconds": 5,
                })
        self.assertEqual(status, 400)
        self.assertIn("deben estar en las cargas", result["detail"])
        charge.assert_not_called()
        enqueue.assert_not_called()

    def test_video_extend_rejects_model_without_continuation_before_charge(self):
        from unittest.mock import patch
        model = {"id": "maestro:wan-test", "name": "Wan test", "provider": "maestro", "kind": "video", "maestro_model_type": "wan_test", "status": "ready"}
        with patch("app.main.model_by_id", return_value=model), \
             patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}), \
             patch("app.main.engine_request", return_value={"video_continuation": False}), \
             patch("app.main.change_credits") as charge, \
             patch("app.main.spawn_user_task") as enqueue:
            status, result = self.request("POST", "/api/generations", {
                "prompt": "Continue the scene naturally", "model_id": model["id"], "kind": "video",
                "mode": "Video2Extend", "video_source": "/tmp/source.mp4",
            })
        self.assertEqual(status, 400)
        self.assertIn("no admite continuar", result["detail"])
        charge.assert_not_called()
        enqueue.assert_not_called()

    def test_video_extend_rejects_unowned_video_before_charge(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        model = {"id": "maestro:ltx2_25", "name": "LTX-2.5 Distilled", "provider": "maestro", "kind": "video", "maestro_model_type": "ltx2_25", "status": "ready"}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); outside = root / "outside.mp4"; outside.write_bytes(b"not a video")
            with patch("app.main.ENGINE_APP_DIR", root), \
                 patch("app.main.model_by_id", return_value=model), \
                 patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}), \
                 patch("app.main.engine_request", return_value={"video_continuation": True}), \
                 patch("app.main.change_credits") as charge, \
                 patch("app.main.spawn_user_task") as enqueue:
                status, result = self.request("POST", "/api/generations", {
                    "prompt": "Continue the scene naturally", "model_id": model["id"], "kind": "video",
                    "mode": "Video2Extend", "video_source": str(outside),
                })
        self.assertEqual(status, 400)
        self.assertIn("ya no está disponible", result["detail"])
        charge.assert_not_called()
        enqueue.assert_not_called()

    def test_video_extend_queues_only_owned_valid_continuation_video(self):
        import json
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch
        model = {"id": "maestro:ltx2_25", "name": "LTX-2.5 Distilled", "provider": "maestro", "kind": "video", "maestro_model_type": "ltx2_25", "status": "ready"}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); uploads = root / "uploads"; uploads.mkdir(); video = uploads / "source.mp4"; video.write_bytes(b"test video")
            jobs_file = root / "jobs.json"; jobs_file.write_text("[]", encoding="utf-8")
            probe = SimpleNamespace(returncode=0, stdout=json.dumps({"streams": [{"codec_type": "video"}]}))
            with patch("app.main.ENGINE_APP_DIR", root), \
                 patch("app.main.JOB_FILE", jobs_file), \
                 patch("app.main.upload_belongs_to", return_value=True), \
                 patch("app.main.subprocess.run", return_value=probe) as ffprobe, \
                 patch("app.main.shutil.which", return_value="/tmp/feymanfield/vendor/feyman-engine/app/ffmpeg_wrappers/ffprobe"), \
                 patch("app.main.model_by_id", return_value=model), \
                 patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}), \
                 patch("app.main.engine_request", return_value={"video_continuation": True}), \
                 patch("app.main.change_credits", return_value={"balance": 5}) as charge, \
                 patch("app.main.spawn_user_task") as enqueue:
                status, result = self.request("POST", "/api/generations", {
                    "prompt": "Continue the scene naturally", "model_id": model["id"], "kind": "video",
                    "mode": "Video2Extend", "duration": 5, "video_source": str(video),
                })
            self.assertEqual(status, 202)
            self.assertEqual(result["video_source"], str(video))
            charge.assert_called_once()
            enqueue.assert_called_once()
            ffprobe.assert_called_once()

    def test_image2video_routes_start_frame_for_supported_maestro_model(self):
        from unittest.mock import patch
        from app.main import run_maestro_job
        model = {"id": "maestro:minimax_h3_singularity_gguf_q4_k_m", "maestro_model_type": "minimax_h3_singularity_gguf_q4_k_m",
                 "name": "H3 Singularity Frames", "status": "ready", "supports_start_frame": True}
        job = {"id": "image2video-start-frame", "prompt": "A simple movement", "model_id": model["id"],
               "mode": "Image2Video", "kind": "video", "duration": 1, "references": ["/tmp/reference.png"],
               "ratio": "16:9", "resolution": "480p", "status": "queued"}
        calls = []
        def maestro_call(path, method="GET", payload=None, timeout=10):
            calls.append((path, method, payload))
            if path == "/api/v1/generate": return {"job_id": "upstream-image2video"}
            if path == "/api/v1/status/upstream-image2video": return {"status": "completed", "output_files": []}
            return {}
        with patch("app.main.engine_image_models", return_value=[]), \
             patch("app.main.engine_video_models", return_value=[model]), \
             patch("app.main.engine_audio_models", return_value=[]), \
             patch("app.main.engine_request", side_effect=maestro_call), \
             patch("app.main.release_engine_model"), \
             patch("app.main.update_job"):
            run_maestro_job(job, model)
        payload = next(call[2] for call in calls if call[0] == "/api/v1/generate")
        self.assertEqual(payload["image_start"], "/tmp/reference.png")
        self.assertEqual(payload["image_prompt_type"], "S")
        self.assertNotIn("image_refs", payload)

    def test_ltx25_legacy_video_workflow_uses_nad_decoder(self):
        payload = self._capture_ltx25_generation_payload(None, [])
        self.assertEqual(payload["ltx25_video_vae"], "nad")

    def test_model_options_are_fetched_from_maestro(self):
        from unittest.mock import patch
        responses = [
            {"model_type": "index_tts2", "audio_only": True},
            {"duration_seconds": 25},
        ]
        with patch("app.main.model_by_id", return_value={"id": "maestro:index_tts2"}), \
             patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}), \
             patch("app.main.engine_request", side_effect=responses) as request:
            status, result = self.request("GET", "/api/model-options/index_tts2")
        self.assertEqual(status, 200)
        self.assertTrue(result["audio_only"])
        self.assertEqual(result["defaults"]["duration_seconds"], 25)
        self.assertEqual(request.call_args_list[0].args, ("/api/v1/model-options/index_tts2",))
        self.assertEqual(request.call_args_list[1].args, ("/api/v1/defaults/index_tts2",))

    def test_generation_rejects_kind_incompatible_with_model(self):
        from unittest.mock import patch
        image_model = {"id": "maestro:flux", "provider": "maestro", "kind": "image"}
        with patch("app.main.model_by_id", return_value=image_model), patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}):
            status, result = self.request("POST", "/api/generations", {
                "prompt": "test", "model_id": "maestro:flux", "kind": "audio",
            })
        self.assertEqual(status, 400)
        self.assertIn("solo admite image", result["detail"])


    def test_maestro_image_catalog_exposes_inpaint_capability(self):
        from unittest.mock import patch
        from app.main import engine_image_models
        catalog = {"models": [{"model_type": "qwen_image_21_7B_turbo", "family": "qwen_image", "supports_image_inpaint": True, "supports_image_outpaint": True, "is_downloaded": True}]}
        with patch("app.main.engine_request", return_value=catalog):
            models = engine_image_models()
        model = next(item for item in models if item["id"] == "maestro:qwen_image_21_7B_turbo")
        self.assertTrue(model["supports_image_inpaint"])
        self.assertTrue(model["supports_image_outpaint"])

    def test_image_outpaint_rejects_invalid_expansion_before_charging(self):
        from unittest.mock import patch
        model = {"id": "maestro:qwen", "provider": "maestro", "kind": "image", "supports_image_outpaint": True}
        with patch("app.main.model_by_id", return_value=model), patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}), patch("app.main.change_credits") as charge:
            status, result = self.request("POST", "/api/generations", {"prompt": "expandir", "model_id": model["id"], "kind": "image", "mode": "ImageOutpaint", "references": ["/tmp/source.png"], "outpainting_dims": [0, 0, 0, 0]})
        self.assertEqual(status, 400)
        self.assertIn("expande al menos un lado", result["detail"])
        charge.assert_not_called()

    def test_image_outpaint_queues_valid_source_and_expansion(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from PIL import Image
        model = {"id": "maestro:qwen", "name": "Qwen Outpaint", "provider": "maestro", "kind": "image", "supports_image_outpaint": True}
        with tempfile.TemporaryDirectory() as root:
            root = Path(root); uploads = root / "uploads"; uploads.mkdir(); source = uploads / "source.png"
            Image.new("RGBA", (32, 32), (255, 255, 255, 255)).save(source)
            owners_file = root / "upload_owners.json"
            with patch("app.main.ENGINE_APP_DIR", root), patch("app.main.UPLOAD_OWNER_FILE", owners_file), patch("app.main.model_by_id", return_value=model), patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}), patch("app.main.upload_belongs_to", return_value=True), patch("app.main.change_credits", return_value={"balance": 4}), patch("app.main.spawn_user_task") as spawn:
                status, result = self.request("POST", "/api/generations", {"prompt": "continúa el horizonte", "model_id": model["id"], "kind": "image", "mode": "ImageOutpaint", "references": [str(source)], "outpainting_dims": [0, 0, 10, 10]})
                job = spawn.call_args.args[1]
                normalized = Image.open(job["references"][0])
                normalized_mode = normalized.mode
                normalized.close()
                original = Image.open(source)
                original_mode = original.mode
                original.close()
        self.assertEqual(status, 202)
        self.assertEqual(job["outpainting_dims"], [0.0, 0.0, 10.0, 10.0])
        self.assertNotEqual(job["references"], [str(source)])
        self.assertEqual(normalized_mode, "RGB")
        self.assertEqual(original_mode, "RGBA")

    def test_image_outpaint_builds_maestro_native_payload(self):
        from unittest.mock import patch
        from app.main import run_maestro_job
        model = {"id": "maestro:qwen", "name": "Qwen Outpaint", "provider": "maestro", "kind": "image", "maestro_model_type": "qwen_image_21_7B_turbo", "status": "ready"}
        job = {"id": "outpaint-test", "prompt": "continúa el horizonte", "model_id": model["id"], "mode": "ImageOutpaint", "kind": "image", "references": ["/tmp/source.png"], "outpainting_dims": [0.0, 0.0, 10.0, 10.0], "ratio": "16:9", "resolution": "720p"}
        calls = []
        def maestro_call(path, method="GET", payload=None, timeout=10):
            calls.append((path, method, payload))
            if path == "/api/v1/generate": return {"job_id": "upstream-outpaint"}
            if path == "/api/v1/status/upstream-outpaint": return {"status": "completed", "output_files": []}
            return {}
        with patch("app.main.engine_image_models", return_value=[model]), patch("app.main.engine_video_models", return_value=[]), patch("app.main.engine_audio_models", return_value=[]), patch("app.main.engine_request", side_effect=maestro_call), patch("app.main.release_engine_model"), patch("app.main.update_job"):
            run_maestro_job(job, model)
        payload = next(call[2] for call in calls if call[0] == "/api/v1/generate")
        self.assertEqual(payload["image_mode"], 2)
        self.assertEqual(payload["video_prompt_type"], "V")
        self.assertEqual(payload["video_guide_outpainting"], "0.0 0.0 10.0 10.0")
        self.assertEqual(payload["image_guide"], "/tmp/source.png")


    def test_video_upscale_queues_owned_video_with_server_cost(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);uploads=root/"uploads";uploads.mkdir();video=uploads/"clip.mp4";video.write_bytes(b"video")
            with patch("app.main.ENGINE_APP_DIR",root),patch("app.main.JOB_FILE",root/"jobs.json"), \
                 patch("app.main._session_user",return_value={"username":"test","gpu_id":0}),patch("app.main.credit_snapshot",return_value={"balance":10}), \
                 patch("app.main.upload_belongs_to",return_value=True),patch("app.main._video_stream_info",return_value={"fps":24,"frames":120,"width":360,"height":456,"has_audio":False}), \
                 patch("app.main.change_credits",return_value={"balance":5}) as charge,patch("app.main.spawn_user_task") as enqueue:
                status,result=self.request("POST","/api/video-upscale",{"video_path":str(video),"method":"lanczos2"})
                job=json.loads((root/"jobs.json").read_text())[0]
        self.assertEqual(status,202);self.assertEqual(job["mode"],"Upscale");self.assertEqual(job["upscale_method"],"lanczos2")
        self.assertEqual(job["credit_cost"],5);charge.assert_called_once();enqueue.assert_called_once()

    def test_video_upscale_route_accepts_each_rtx_vsr_factor(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);uploads=root/"uploads";uploads.mkdir();video=uploads/"clip.mp4";video.write_bytes(b"video")
            for method in ("rtx_vsr_1.5","rtx_vsr_2","rtx_vsr_3"):
                jobs=root/f"{method}.json"
                with self.subTest(method=method),patch("app.main.ENGINE_APP_DIR",root),patch("app.main.JOB_FILE",jobs), \
                     patch("app.main._session_user",return_value={"username":"test","gpu_id":0}), \
                     patch("app.main.upload_belongs_to",return_value=True),patch("app.main._video_stream_info",return_value={"fps":24,"frames":120,"width":360,"height":456,"has_audio":False}), \
                     patch("app.main.change_credits",return_value={"balance":5}) as charge,patch("app.main.spawn_user_task") as enqueue:
                    status,result=self.request("POST","/api/video-upscale",{"video_path":str(video),"method":method})
                    job=json.loads(jobs.read_text())[0]
                self.assertEqual(status,202);self.assertEqual(job["upscale_method"],method)
                self.assertEqual(job["credit_cost"],5);charge.assert_called_once();enqueue.assert_called_once()

    def test_video_upscale_worker_calls_native_tool_and_persists_valid_video(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from app.main import run_maestro_video_upscale
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/"source.mp4";output=root/"output.mp4";source.write_bytes(b"source");output.write_bytes(b"output")
            jobs=root/"jobs.json";jobs.write_text(json.dumps([{"id":"video-scale","owner":"test","references":[str(source)],"upscale_method":"flashvsr2"}]))
            calls=[]
            def request(path,method="GET",payload=None,timeout=10):
                calls.append((path,payload))
                if path=="/api/v1/tools/upscale":return {"job_id":"scale-upstream"}
                if path=="/api/v1/status/scale-upstream":return {"status":"completed","output_files":["output.mp4"]}
                return {}
            with patch("app.main.JOB_FILE",jobs),patch("app.main.engine_request",side_effect=request), \
                 patch("app.main._find_engine_output",return_value=None),patch("app.main._download_engine_output",return_value=output) as download,patch("app.main._video_stream_info",side_effect=[
                     {"fps":24,"frames":120,"width":360,"height":456,"has_audio":True},
                     {"fps":24,"frames":120,"width":720,"height":912,"has_audio":True}]), \
                 patch("app.main.register_output") as register,patch("app.main.update_job") as update:
                run_maestro_video_upscale("video-scale")
            payload=next(body for path,body in calls if path=="/api/v1/tools/upscale")
        self.assertEqual(payload,{"media_path":str(source),"media_type":"video","method":"flashvsr2"})
        register.assert_called_once_with(output,"test")
        download.assert_called_once_with("output.mp4")
        self.assertTrue(any(call.kwargs.get("status")=="completed" for call in update.call_args_list))

    def test_download_engine_output_streams_workspace_file_into_local_outputs(self):
        import io
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from app.main import _download_engine_output
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);requests=[]
            def open_url(request,timeout):
                requests.append((request.full_url,timeout))
                return io.BytesIO(b"real-maestro-video")
            with patch("app.main.DATA_DIR",root),patch("app.main.engine_url",return_value="http://maestro.test"),patch("app.main.urlopen",side_effect=open_url):
                result=_download_engine_output("clip name.mp4")
            self.assertEqual(result,root/"outputs"/"clip name.mp4")
            self.assertEqual(result.read_bytes(),b"real-maestro-video")
            self.assertEqual(requests,[ ("http://maestro.test/api/v1/file/clip%20name.mp4",180) ])

    def test_video_upscale_worker_runs_rtx_vsr_without_maestro_tool(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from app.main import run_maestro_video_upscale
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/"source.mp4";source.write_bytes(b"video source")
            jobs=root/"jobs.json";jobs.write_text(json.dumps([{"id":"rtx-scale-123456789","owner":"test","gpu_id":0,"references":[str(source)],"upscale_method":"rtx_vsr_1.5"}]))
            with patch("app.main.DATA_DIR",root),patch("app.main.JOB_FILE",jobs),patch("app.main.engine_request") as maestro, \
                 patch("app.main._apply_nvidia_rtx_vsr") as rtx,patch("app.main._video_stream_info",side_effect=[
                     {"fps":24,"frames":120,"width":360,"height":456,"has_audio":True},
                     {"fps":24,"frames":120,"width":544,"height":688,"has_audio":True}]), \
                 patch("app.main.register_output") as register,patch("app.main.update_job") as update:
                run_maestro_video_upscale("rtx-scale-123456789")
            output=root/"outputs"/"feymanfield-rtx-vsr-rtx-scale-12.mp4"
        rtx.assert_called_once();self.assertEqual(rtx.call_args.args[1],1.5);maestro.assert_not_called()
        register.assert_called_once_with(output,"test")
        self.assertTrue(any(call.kwargs.get("status")=="completed" for call in update.call_args_list))

    def test_rtx_vsr_worker_passes_bundled_ffmpeg_tools_to_comfy_runtime(self):
        import io
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from app.main import _apply_nvidia_rtx_vsr
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);wrappers=root/"ffmpeg_wrappers";wrappers.mkdir()
            for name in ("ffmpeg","ffprobe"):(wrappers/name).write_text("#!/bin/sh\nexit 0\n")
            source=root/"clip.mp4";source.write_bytes(b"input");python=root/"python";python.touch();worker=root/"worker.py";worker.touch()
            captured={}
            class Process:
                stdout=io.StringIO("")
                def wait(self,timeout=None):return 0
                def poll(self):return 0
            def popen(command,**kwargs):
                captured.update(kwargs["env"])
                Path(command[command.index("--output")+1]).write_bytes(b"processed")
                return Process()
            with patch("app.main.ENGINE_APP_DIR",root),patch("app.main.RTX_VSR_PYTHON",python), \
                 patch("app.main.RTX_VSR_WORKER",worker),patch("app.main.subprocess.Popen",side_effect=popen),patch("app.main.update_job"):
                _apply_nvidia_rtx_vsr(source,1.5,{"id":"rtx-env","gpu_id":0})
            self.assertEqual(captured["FFMPEG_BINARY"],str(wrappers/"ffmpeg"))
            self.assertEqual(captured["FFPROBE_BINARY"],str(wrappers/"ffprobe"))
            self.assertEqual(source.read_bytes(),b"processed")

    def test_generic_video_generation_publishes_local_rtx_vsr_result(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from app.main import run_maestro_job
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);output=root/"rtx-final.mp4";output.write_bytes(b"before")
            model={"id":"maestro:demo-video","maestro_model_type":"demo-video","name":"Film Grain","status":"ready"}
            job={"id":"film-grain-rtx","owner":"test","prompt":"test","model_id":model["id"],"model_name":"Film Grain",
                 "mode":"FilmGrain","kind":"video","duration":6.58,"references":[],"film_grain_video":"/tmp/source.mp4",
                 "film_grain_intensity":0.035,"film_grain_saturation":0.5,"rtx_video_super_resolution":"1.5","status":"queued"}
            def request(path,method="GET",payload=None,timeout=10):
                if path=="/api/v1/tools/film-grain":return {"job_id":"grain-upstream"}
                if path=="/api/v1/status/grain-upstream":return {"status":"completed","output_files":["maestro-grain.mp4"]}
                raise AssertionError(path)
            def apply_rtx(path,scale,job):
                self.assertEqual(scale,"1.5");path.write_bytes(b"after")
            with patch("app.main.engine_image_models",return_value=[]),patch("app.main.engine_video_models",return_value=[model]), \
                 patch("app.main.engine_audio_models",return_value=[]),patch("app.main.engine_request",side_effect=request), \
                 patch("app.main._download_engine_output",return_value=output),patch("app.main._apply_nvidia_rtx_vsr",side_effect=apply_rtx), \
                 patch("app.main.register_output") as register,patch("app.main.update_job"),patch("app.main.release_engine_model"):
                run_maestro_job(job,model)
            self.assertEqual(job["status"],"completed")
            self.assertEqual(job["rtx_postprocess_status"],"completed")
            self.assertEqual(job["output_files"],["rtx-final.mp4"])
            self.assertEqual(job["output_url"],"/api/outputs/rtx-final.mp4")
            register.assert_called_once_with(output,"test")

    def test_image_upscale_rejects_unavailable_method_without_charge(self):
        from unittest.mock import patch
        with patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}), patch("app.main.change_credits") as charge:
            status, result = self.request("POST", "/api/image-upscale", {"image_path": "/tmp/image.png", "method": "flashvsr2"})
        self.assertEqual(status, 400)
        self.assertIn("no disponible", result["detail"])
        charge.assert_not_called()

    def test_image_upscale_queues_owned_image_for_native_maestro_tool(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from PIL import Image
        with tempfile.TemporaryDirectory() as root:
            root = Path(root); uploads = root / "uploads"; uploads.mkdir(); source = uploads / "photo.png"
            Image.new("RGB", (24, 16), "white").save(source)
            with patch("app.main.ENGINE_APP_DIR", root), patch("app.main.JOB_FILE", root / "jobs.json"), patch("app.main.model_by_id", return_value=None), patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}), patch("app.main.upload_belongs_to", return_value=True), patch("app.main.credit_snapshot", return_value={"balance": 5}), patch("app.main.change_credits", return_value={"balance": 4}) as charge, patch("app.main.spawn_user_task") as spawn:
                status, result = self.request("POST", "/api/image-upscale", {"image_path": str(source), "method": "lanczos2"})
                saved = json.loads((root / "jobs.json").read_text())[0]
        self.assertEqual(status, 202)
        self.assertEqual(result["status"], "queued")
        self.assertEqual(saved["mode"], "Upscale")
        self.assertEqual(saved["references"], [str(source)])
        self.assertEqual(saved["upscale_method"], "lanczos2")
        charge.assert_called_once()
        spawn.assert_called_once()

    def test_image_upscale_worker_persists_maestro_result(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from app.main import run_maestro_image_upscale
        with tempfile.TemporaryDirectory() as root:
            root = Path(root); outputs = root / "outputs"; outputs.mkdir(); image = outputs / "photo_upscaled.png"; image.write_bytes(b"png")
            job = {"id": "upscale-test", "owner": "test", "references": ["/tmp/photo.png"], "upscale_method": "lanczos2"}
            jobs = root / "jobs.json"; jobs.write_text(json.dumps([job]))
            responses = [{"job_id": "maestro-upscale"}, {"status": "completed", "output_files": [str(image)]}]
            with patch("app.main.JOB_FILE", jobs), patch("app.main.engine_request", side_effect=responses) as request, patch("app.main.ENGINE_APP_DIR", root), patch("app.main.register_output") as register, patch("app.main.update_job") as update:
                run_maestro_image_upscale(job["id"])
        self.assertEqual(request.call_args_list[0].args[0], "/api/v1/tools/upscale")
        self.assertEqual(request.call_args_list[0].kwargs["payload"]["method"], "lanczos2")
        self.assertEqual(update.call_args.kwargs["status"], "completed")
        register.assert_called_once()

    def test_image_inpaint_rejects_missing_source_or_mask_before_charging(self):
        from unittest.mock import patch
        model = {"id": "maestro:qwen", "provider": "maestro", "kind": "image", "supports_image_inpaint": True}
        with patch("app.main.model_by_id", return_value=model), patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}):
            status, result = self.request("POST", "/api/generations", {"prompt": "editar", "model_id": model["id"], "kind": "image", "mode": "ImageInpaint", "references": [], "image_mask": ""})
        self.assertEqual(status, 400)
        self.assertIn("imagen de origen", result["detail"])

    def test_image_inpaint_rejects_model_without_inpaint_capability(self):
        from unittest.mock import patch
        model = {"id": "maestro:qwen", "provider": "maestro", "kind": "image", "supports_image_inpaint": False}
        with patch("app.main.model_by_id", return_value=model), patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}):
            status, result = self.request("POST", "/api/generations", {"prompt": "editar", "model_id": model["id"], "kind": "image", "mode": "ImageInpaint", "references": ["/tmp/source.png"], "image_mask": "/tmp/mask.png"})
        self.assertEqual(status, 400)
        self.assertIn("no admite inpainting", result["detail"])

    def test_image_inpaint_rejects_mismatched_mask_before_charging(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from PIL import Image, ImageDraw
        model = {"id": "maestro:qwen", "provider": "maestro", "kind": "image", "supports_image_inpaint": True}
        with tempfile.TemporaryDirectory() as root:
            uploads = Path(root) / "uploads"
            uploads.mkdir()
            source = uploads / "source.png"
            mask = uploads / "mask.png"
            Image.new("RGB", (16, 16), "black").save(source)
            mask_image = Image.new("RGB", (8, 8), "black")
            ImageDraw.Draw(mask_image).rectangle((2, 2, 5, 5), fill="white")
            mask_image.save(mask)
            with patch("app.main.ENGINE_APP_DIR", Path(root)), patch("app.main.model_by_id", return_value=model), patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}), patch("app.main.upload_belongs_to", return_value=True), patch("app.main.change_credits") as charge:
                status, result = self.request("POST", "/api/generations", {"prompt": "zona", "model_id": model["id"], "kind": "image", "mode": "ImageInpaint", "references": [str(source)], "image_mask": str(mask)})
        self.assertEqual(status, 400)
        self.assertIn("mismas dimensiones", result["detail"])
        charge.assert_not_called()

    def test_image_inpaint_queues_valid_uploaded_image_and_mask(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from PIL import Image, ImageDraw
        from app.main import run_maestro_job
        model = {"id": "maestro:qwen", "name": "Qwen Inpaint", "provider": "maestro", "kind": "image", "maestro_model_type": "qwen_image_21_7B_turbo", "supports_image_inpaint": True}
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            uploads = root / "uploads"
            uploads.mkdir()
            source = uploads / "source.png"
            mask = uploads / "mask.png"
            Image.new("RGB", (32, 32), "black").save(source)
            mask_image = Image.new("RGB", (32, 32), "black")
            ImageDraw.Draw(mask_image).rectangle((10, 10, 20, 20), fill="white")
            mask_image.save(mask)
            jobs_file = root / "jobs.json"
            owners_file = root / "upload_owners.json"
            owners_file.write_text(json.dumps({str(source.resolve()): "test", str(mask.resolve()): "test"}))
            with patch("app.main.ENGINE_APP_DIR", root), patch("app.main.UPLOAD_OWNER_FILE", owners_file), patch("app.main.JOB_FILE", jobs_file), patch("app.main.model_by_id", return_value=model), patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}), patch("app.main.upload_belongs_to", return_value=True), patch("app.main.change_credits", return_value={"balance": 4}), patch("app.main.spawn_user_task") as spawn:
                status, result = self.request("POST", "/api/generations", {"prompt": "pinta un girasol", "model_id": model["id"], "kind": "image", "mode": "ImageInpaint", "references": [str(source)], "image_mask": str(mask)})
                job = spawn.call_args.args[1]
                with Image.open(job["image_mask"]) as normalized_mask:
                    normalized_mask_mode = normalized_mask.mode
                with Image.open(mask) as original_mask:
                    original_mask_mode = original_mask.mode
        self.assertEqual(status, 202)
        self.assertEqual(result["status"], "queued")
        self.assertEqual(job["mode"], "ImageInpaint")
        self.assertEqual(job["references"], [str(source)])
        self.assertNotEqual(job["image_mask"], str(mask))
        self.assertEqual(normalized_mask_mode, "L")
        self.assertEqual(original_mask_mode, "RGB")
        self.assertIs(spawn.call_args.args[0], run_maestro_job)

    def test_upload_ownership_is_scoped_to_the_authenticated_user(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from app.main import register_upload, upload_belongs_to
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            uploads = root / "uploads"
            uploads.mkdir()
            file = uploads / "private.png"
            file.write_bytes(b"audit upload")
            owners = root / "owners.json"
            with patch("app.main.ENGINE_APP_DIR", root), patch("app.main.UPLOAD_OWNER_FILE", owners):
                registered = register_upload(file, "alice")
                self.assertTrue(upload_belongs_to(registered, "alice"))
                self.assertFalse(upload_belongs_to(registered, "bob"))
                with self.assertRaises(ValueError):
                    register_upload(root / "outside.png", "alice")

    def test_image_inpaint_frontend_contract_has_mask_and_prompt_controls(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1] / "frontend"
        html = (root / "index.html").read_text(encoding="utf-8")
        script = (root / "image-inpaint.js").read_text(encoding="utf-8")
        for control in ('id="image-inpaint-source"', 'id="image-inpaint-preview"', 'id="image-inpaint-mask"', 'id="image-inpaint-prompt"', 'id="image-inpaint-model"'):
            self.assertIn(control, html)
        self.assertIn('mode:"ImageInpaint"', script)
        self.assertIn('image_mask:uploaded.path', script)

    def test_image2image_requires_reference_before_charging_or_queueing(self):
        from unittest.mock import patch
        image_model = {"id": "maestro:qwen", "provider": "maestro", "kind": "image", "supports_image_edit": True}
        with patch("app.main.model_by_id", return_value=image_model), patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}):
            status, result = self.request("POST", "/api/generations", {
                "prompt": "editar", "model_id": "maestro:qwen", "kind": "image", "mode": "Image2Image", "references": [],
            })
        self.assertEqual(status, 400)
        self.assertIn("requiere al menos una imagen", result["detail"])

    def test_image2video_requires_owned_image_before_charging_or_queueing(self):
        from unittest.mock import patch
        model = {"id": "maestro:h3-frames", "name": "H3 Fused Frames", "provider": "maestro", "kind": "video",
                 "maestro_model_type": "minimax_h3_fused_turbo", "supports_start_frame": True}
        with patch("app.main.model_by_id", return_value=model), \
             patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}), \
             patch("app.main.change_credits", return_value={"balance": 10}) as charge, \
             patch("app.main.spawn_user_task") as enqueue:
            status, result = self.request("POST", "/api/generations", {
                "prompt": "Animate the reference image", "model_id": model["id"], "kind": "video",
                "mode": "Image2Video", "references": [],
            })
        self.assertEqual(status, 400)
        self.assertIn("requiere exactamente una imagen", result["detail"])
        charge.assert_not_called()
        enqueue.assert_not_called()

    def test_image2video_rejects_reference_outside_maestro_uploads_before_charge(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        model = {"id": "maestro:h3-frames", "name": "H3 Fused Frames", "provider": "maestro", "kind": "video",
                 "maestro_model_type": "minimax_h3_fused_turbo", "supports_start_frame": True}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            outside = root / "outside.png"
            outside.write_bytes(b"not an image")
            with patch("app.main.ENGINE_APP_DIR", root), \
                 patch("app.main.model_by_id", return_value=model), \
                 patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}), \
                 patch("app.main.upload_belongs_to", return_value=True), \
                 patch("app.main.change_credits", return_value={"balance": 10}) as charge, \
                 patch("app.main.spawn_user_task") as enqueue:
                status, result = self.request("POST", "/api/generations", {
                    "prompt": "Animate the reference image", "model_id": model["id"], "kind": "video",
                    "mode": "Image2Video", "references": [str(outside)],
                })
        self.assertEqual(status, 400)
        self.assertIn("ya no está disponible", result["detail"])
        charge.assert_not_called()
        enqueue.assert_not_called()

    def test_image2video_rejects_model_without_start_frame_before_charge(self):
        from unittest.mock import patch
        model = {"id": "maestro:t2v", "name": "Text to Video", "provider": "maestro", "kind": "video",
                 "maestro_model_type": "t2v_model", "supports_start_frame": False}
        with patch("app.main.model_by_id", return_value=model), \
             patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}), \
             patch("app.main.change_credits", return_value={"balance": 10}) as charge, \
             patch("app.main.spawn_user_task") as enqueue:
            status, result = self.request("POST", "/api/generations", {
                "prompt": "Animate the reference image", "model_id": model["id"], "kind": "video",
                "mode": "Image2Video", "references": ["/tmp/not-used.png"],
            })
        self.assertEqual(status, 400)
        self.assertIn("no admite un fotograma inicial", result["detail"])
        charge.assert_not_called()
        enqueue.assert_not_called()

    def test_image2video_frontend_requires_one_reference_and_filters_models(self):
        from pathlib import Path
        script = (Path(__file__).resolve().parents[1] / "frontend" / "app.js").read_text(encoding="utf-8")
        self.assertIn('selectedMode==="Image2Video"&&referencePaths.length!==1', script)
        self.assertIn('selectedMode!=="Image2Video"||(m.provider==="maestro"&&(m.supports_start_frame===true||msrTypes.has(m.maestro_model_type)))', script)
        self.assertIn('selectedMode==="Image2Video"?1:10', script)
        self.assertIn('class="stage-result-download"', script)

    def test_image2image_rejects_reference_outside_maestro_uploads(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        image_model = {"id": "maestro:qwen", "provider": "maestro", "kind": "image", "supports_image_edit": True}
        with tempfile.TemporaryDirectory() as outside:
            outside_image = Path(outside) / "reference.png"
            outside_image.write_bytes(b"not needed: ownership check precedes decode")
            with patch("app.main.model_by_id", return_value=image_model), patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}):
                status, result = self.request("POST", "/api/generations", {
                    "prompt": "editar", "model_id": "maestro:qwen", "kind": "image", "mode": "Image2Image", "references": [str(outside_image)],
                })
        self.assertEqual(status, 400)
        self.assertIn("ya no está disponible", result["detail"])

    def test_maestro_image_catalog_exposes_image_edit_capability(self):
        from unittest.mock import patch
        from app.main import engine_image_models
        catalog = {"models": [{"model_type": "qwen_image_21_7B_turbo", "family": "qwen_image", "supports_image_edit": True, "supports_ref_images": True}]}
        with patch("app.main.engine_request", return_value=catalog):
            models = engine_image_models()
        model = next(item for item in models if item["id"] == "maestro:qwen_image_21_7B_turbo")
        self.assertTrue(model["supports_image_edit"])
        self.assertTrue(model["supports_ref_images"])

    def test_image2image_rejects_more_than_ten_references(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        image_model = {"id": "maestro:qwen", "provider": "maestro", "kind": "image", "supports_image_edit": True}
        with tempfile.TemporaryDirectory() as root:
            upload_dir = Path(root) / "uploads"
            upload_dir.mkdir()
            refs = []
            for index in range(11):
                path = upload_dir / f"ref-{index}.png"
                path.write_bytes(b"test")
                refs.append(str(path))
            with patch("app.main.ENGINE_APP_DIR", Path(root)), patch("app.main.model_by_id", return_value=image_model), patch("app.main._session_user", return_value={"username": "test", "gpu_id": 0}):
                status, result = self.request("POST", "/api/generations", {
                    "prompt": "editar", "model_id": "maestro:qwen", "kind": "image", "mode": "Image2Image", "references": refs,
                })
        self.assertEqual(status, 400)
        self.assertIn("hasta 10", result["detail"])

    def test_image2image_filters_models_without_edit_capability(self):
        from pathlib import Path
        script = (Path(__file__).resolve().parents[1] / "frontend" / "app.js").read_text(encoding="utf-8")
        self.assertIn('selectedMode!=="Image2Image"||(m.provider==="maestro"&&m.supports_image_edit===true)', script)
        self.assertIn('selectedMode==="Image2Image"&&!referencePaths.length', script)


    def test_frames_requires_a_control_before_charge(self):
        from unittest.mock import patch
        model={"id":"maestro:ltx2_25","name":"LTX-2.5 Distilled","provider":"maestro","kind":"video","maestro_model_type":"ltx2_25","supports_start_frame":True,"status":"ready"}
        options={"supports_end_frame":True,"any_audio_prompt":True,"audio_prompt_type_sources":{"selection":["A","K"]}}
        with patch("app.main.model_by_id",return_value=model),patch("app.main.engine_request",return_value=options), \
             patch("app.main._session_user",return_value={"username":"test","gpu_id":0}), \
             patch("app.main.change_credits") as charge,patch("app.main.spawn_user_task") as enqueue:
            status,result=self.request("POST","/api/generations",{"prompt":"Frames test","model_id":model["id"],"kind":"video","mode":"Frames","duration":5})
        self.assertEqual(status,400); self.assertIn("Añade al menos un fotograma",result["detail"])
        charge.assert_not_called(); enqueue.assert_not_called()

    def test_frames_queues_owned_start_end_and_measured_audio(self):
        import json,tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch
        from PIL import Image
        model={"id":"maestro:ltx2_25","name":"LTX-2.5 Distilled","provider":"maestro","kind":"video","maestro_model_type":"ltx2_25","supports_start_frame":False,"supports_end_frame":True,"supports_audio_input":True,"status":"ready"}
        options={"supports_end_frame":True,"any_audio_prompt":True,"audio_prompt_type_sources":{"selection":["A","K"]}}
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); uploads=root/"uploads"; uploads.mkdir(); wrapper=root/"ffmpeg_wrappers"; wrapper.mkdir(); (wrapper/"ffprobe").touch(); start=uploads/"first.png"; end=uploads/"last.png"
            Image.new("RGB",(32,32),"blue").save(start); Image.new("RGB",(32,32),"green").save(end)
            audio=uploads/"guide.mp3"; audio.write_bytes(b"test audio"); jobfile=root/"jobs.json"; jobfile.write_text("[]")
            probe=SimpleNamespace(stdout=json.dumps({"format":{"duration":"5"},"streams":[{"codec_type":"audio"}]}))
            with patch("app.main.ENGINE_APP_DIR",root),patch("app.main.JOB_FILE",jobfile),patch("app.main.upload_belongs_to",return_value=True), \
                 patch("app.main.subprocess.run",return_value=probe) as ffprobe,patch("app.main.shutil.which",return_value="/fake/ffprobe"), \
                 patch("app.main.model_by_id",return_value=model),patch("app.main.engine_request",return_value=options), \
                 patch("app.main._session_user",return_value={"username":"test","gpu_id":0}), \
                 patch("app.main.change_credits",return_value={"balance":5}) as charge,patch("app.main.spawn_user_task") as enqueue:
                status,result=self.request("POST","/api/generations",{"prompt":"Transition between frames","model_id":model["id"],"kind":"video","mode":"Frames","duration":5,"image_start":str(start),"image_end":str(end),"audio_guide":str(audio)})
        self.assertEqual(status,202); self.assertEqual(result["image_start"],str(start)); self.assertEqual(result["image_end"],str(end))
        self.assertEqual(result["audio_guide"],str(audio)); self.assertEqual(result["audio_duration_seconds"],5.0)
        self.assertEqual(ffprobe.call_count,1); charge.assert_called_once(); enqueue.assert_called_once()

    def test_frames_rejects_unowned_control_before_charge(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from PIL import Image
        model={"id":"maestro:ltx2_25","name":"LTX-2.5 Distilled","provider":"maestro","kind":"video","maestro_model_type":"ltx2_25","supports_start_frame":True,"status":"ready"}
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); (root/"uploads").mkdir(); outside=root/"outside.png"; Image.new("RGB",(32,32),"blue").save(outside)
            with patch("app.main.ENGINE_APP_DIR",root),patch("app.main.model_by_id",return_value=model), \
                 patch("app.main.engine_request",return_value={"supports_end_frame":True}),patch("app.main._session_user",return_value={"username":"test","gpu_id":0}), \
                 patch("app.main.change_credits") as charge,patch("app.main.spawn_user_task") as enqueue:
                status,result=self.request("POST","/api/generations",{"prompt":"Frames test","model_id":model["id"],"kind":"video","mode":"Frames","duration":5,"image_start":str(outside)})
        self.assertEqual(status,400); self.assertIn("no está disponible",result["detail"])
        charge.assert_not_called(); enqueue.assert_not_called()

    def test_frames_rejects_end_frame_when_model_lacks_capability(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from PIL import Image
        model={"id":"maestro:ltx2_25","name":"LTX-2.5","provider":"maestro","kind":"video","maestro_model_type":"ltx2_25","supports_start_frame":True,"status":"ready"}
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); uploads=root/"uploads"; uploads.mkdir(); image=uploads/"last.png"; Image.new("RGB",(16,16),"red").save(image)
            with patch("app.main.ENGINE_APP_DIR",root),patch("app.main.model_by_id",return_value=model), \
                 patch("app.main.engine_request",return_value={"supports_end_frame":False}),patch("app.main._session_user",return_value={"username":"test","gpu_id":0}), \
                 patch("app.main.change_credits") as charge,patch("app.main.spawn_user_task") as enqueue:
                status,result=self.request("POST","/api/generations",{"prompt":"Frames test","model_id":model["id"],"kind":"video","mode":"Frames","duration":5,"image_end":str(image)})
        self.assertEqual(status,400); self.assertIn("no admite un fotograma final",result["detail"])
        charge.assert_not_called(); enqueue.assert_not_called()

    def test_frames_worker_sends_native_start_end_and_audio_controls(self):
        from unittest.mock import patch
        from app.main import run_maestro_job
        model={"id":"maestro:ltx2_25","maestro_model_type":"ltx2_25","name":"LTX-2.5 Distilled","status":"ready"}
        job={"id":"frames-payload","prompt":"Transition between keyframes","model_id":model["id"],"mode":"Frames","kind":"video","duration":5,"references":[],"image_start":"/uploads/first.png","image_end":"/uploads/last.png","audio_guide":"/uploads/guide.wav","audio_prompt_type":"A","ratio":"16:9","resolution":"480p","status":"queued"}
        calls=[]
        def request(path,method="GET",payload=None,timeout=10):
            calls.append((path,payload))
            if path=="/api/v1/generate": return {"job_id":"upstream-frames"}
            if path=="/api/v1/status/upstream-frames": return {"status":"completed","output_files":[]}
            return {}
        with patch("app.main.engine_image_models",return_value=[]),patch("app.main.engine_video_models",return_value=[model]), \
             patch("app.main.engine_audio_models",return_value=[]),patch("app.main.engine_request",side_effect=request), \
             patch("app.main.release_engine_model"),patch("app.main.update_job"):
            run_maestro_job(job,model)
        payload=next(body for path,body in calls if path=="/api/v1/generate")
        self.assertEqual(payload["image_prompt_type"],"SE"); self.assertEqual(payload["image_start"],"/uploads/first.png")
        self.assertEqual(payload["image_end"],"/uploads/last.png"); self.assertEqual(payload["audio_prompt_type"],"A")
        self.assertEqual(payload["audio_guide"],"/uploads/guide.wav")

    def test_frames_worker_uses_control_video_audio_mode_k(self):
        from unittest.mock import patch
        from app.main import run_maestro_job
        model={"id":"maestro:ltx2_25","maestro_model_type":"ltx2_25","name":"LTX-2.5 Distilled","status":"ready"}
        job={"id":"frames-video-control","prompt":"Use the control video","model_id":model["id"],"mode":"Frames","kind":"video","duration":5,"references":[],"video_guide":"/uploads/control.mp4","audio_prompt_type":"K","ratio":"16:9","resolution":"480p","status":"queued"}
        calls=[]
        def request(path,method="GET",payload=None,timeout=10):
            calls.append((path,payload))
            if path=="/api/v1/generate": return {"job_id":"upstream-frames-video"}
            if path=="/api/v1/status/upstream-frames-video": return {"status":"completed","output_files":[]}
            return {}
        with patch("app.main.engine_image_models",return_value=[]),patch("app.main.engine_video_models",return_value=[model]), \
             patch("app.main.engine_audio_models",return_value=[]),patch("app.main.engine_request",side_effect=request), \
             patch("app.main.release_engine_model"),patch("app.main.update_job"):
            run_maestro_job(job,model)
        payload=next(body for path,body in calls if path=="/api/v1/generate")
        self.assertEqual(payload["audio_prompt_type"],"K"); self.assertEqual(payload["video_guide"],"/uploads/control.mp4")
        self.assertEqual(payload["video_prompt_type"],"VG")

    def test_frames_frontend_exposes_conditioning_inputs_and_is_not_stubbed(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]; html=(root/"frontend"/"index.html").read_text(encoding="utf-8"); js=(root/"frontend"/"app.js").read_text(encoding="utf-8")
        for element_id in ("frames-start-input","frames-end-input","frames-audio-input","frames-video-input"):
            self.assertIn(f'id="{element_id}"',html)
        self.assertIn('if(pendingModes.has(selectedMode))',js)
        self.assertNotIn('new Set(["Frames"',js)


    def test_references_requires_visual_reference_before_charge(self):
        from unittest.mock import patch
        model={"id":"maestro:minimax_h3_ref2va_fused_turbo","name":"H3 Fused References","provider":"maestro","kind":"video","maestro_model_type":"minimax_h3_ref2va_fused_turbo","omni_reference":True,"status":"ready"}
        with patch("app.main.model_by_id",return_value=model),patch("app.main._session_user",return_value={"username":"test","gpu_id":0}), \
             patch("app.main.change_credits") as charge,patch("app.main.spawn_user_task") as enqueue:
            status,result=self.request("POST","/api/generations",{"prompt":"A portrait using references","model_id":model["id"],"kind":"video","mode":"References","duration":5,"h3_references":[]})
        self.assertEqual(status,400); self.assertIn("requiere al menos una imagen o video",result["detail"])
        charge.assert_not_called(); enqueue.assert_not_called()

    def test_references_queues_owned_image_and_video(self):
        import json,tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch
        from PIL import Image
        model={"id":"maestro:minimax_h3_ref2va_fused_turbo","name":"H3 Fused References","provider":"maestro","kind":"video","maestro_model_type":"minimax_h3_ref2va_fused_turbo","omni_reference":True,"status":"ready"}
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); uploads=root/"uploads"; uploads.mkdir(); wrapper=root/"ffmpeg_wrappers"; wrapper.mkdir(); (wrapper/"ffprobe").touch(); image=uploads/"person.png"; Image.new("RGB",(32,32),"blue").save(image); video=uploads/"motion.mp4"; video.write_bytes(b"video fixture"); jobs=root/"jobs.json"; jobs.write_text("[]")
            probe=SimpleNamespace(stdout=json.dumps({"format":{"duration":"5"},"streams":[{"codec_type":"video"}]}))
            refs=[{"type":"image","path":str(image)},{"type":"video","path":str(video),"video_audio_role":"ignore"}]
            with patch("app.main.ENGINE_APP_DIR",root),patch("app.main.JOB_FILE",jobs),patch("app.main.upload_belongs_to",return_value=True), \
                 patch("app.main.subprocess.run",return_value=probe) as ffprobe,patch("app.main.model_by_id",return_value=model), \
                 patch("app.main._session_user",return_value={"username":"test","gpu_id":0}),patch("app.main.change_credits",return_value={"balance":5}) as charge, \
                 patch("app.main.spawn_user_task") as enqueue:
                status,result=self.request("POST","/api/generations",{"prompt":"Use <Picture 1> for identity and <Video 1> for motion","model_id":model["id"],"kind":"video","mode":"References","duration":5,"h3_references":refs})
        self.assertEqual(status,202)
        self.assertEqual(result["minimax_h3_references"],[
            {"type":"image","path":str(image),"image_intent":"identity","remove_background":False},
            {"type":"video","path":str(video),"video_intent":"motion","video_audio_role":"ignore"},
        ])
        self.assertEqual(ffprobe.call_count,1); charge.assert_called_once(); enqueue.assert_called_once()

    def test_references_rejects_unowned_image_before_charge(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from PIL import Image
        model={"id":"maestro:minimax_h3_ref2va_fused_turbo","name":"H3 Fused References","provider":"maestro","kind":"video","maestro_model_type":"minimax_h3_ref2va_fused_turbo","omni_reference":True,"status":"ready"}
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); uploads=root/"uploads"; uploads.mkdir(); image=uploads/"person.png"; Image.new("RGB",(32,32),"blue").save(image)
            with patch("app.main.ENGINE_APP_DIR",root),patch("app.main.upload_belongs_to",return_value=False),patch("app.main.model_by_id",return_value=model), \
                 patch("app.main._session_user",return_value={"username":"test","gpu_id":0}),patch("app.main.change_credits") as charge,patch("app.main.spawn_user_task") as enqueue:
                status,result=self.request("POST","/api/generations",{"prompt":"Use <Picture 1>","model_id":model["id"],"kind":"video","mode":"References","duration":5,"h3_references":[{"type":"image","path":str(image)}]})
        self.assertEqual(status,403); self.assertIn("no pertenece a esta sesión",result["detail"])
        charge.assert_not_called(); enqueue.assert_not_called()

    def test_references_worker_sends_multimodal_refs_to_maestro(self):
        from unittest.mock import patch
        from app.main import run_maestro_job
        model={"id":"maestro:minimax_h3_ref2va_fused_turbo","maestro_model_type":"minimax_h3_ref2va_fused_turbo","name":"H3 Fused References","status":"ready","omni_reference":True}
        refs=[{"type":"image","path":"/uploads/person.png","image_intent":"identity","remove_background":False},{"type":"video","path":"/uploads/motion.mp4","video_intent":"motion","video_audio_role":"ignore"}]
        job={"id":"references-payload","prompt":"Use <Picture 1> and <Video 1>","model_id":model["id"],"mode":"References","kind":"video","duration":5,"references":[],"minimax_h3_references":refs,"ratio":"16:9","resolution":"480p","status":"queued"}
        calls=[]
        def request(path,method="GET",payload=None,timeout=10):
            calls.append((path,payload))
            if path=="/api/v1/generate":return {"job_id":"upstream-references"}
            if path=="/api/v1/status/upstream-references":return {"status":"completed","output_files":[]}
            return {}
        with patch("app.main.engine_image_models",return_value=[]),patch("app.main.engine_video_models",return_value=[model]), \
             patch("app.main.engine_audio_models",return_value=[]),patch("app.main.engine_request",side_effect=request), \
             patch("app.main.release_engine_model"),patch("app.main.update_job"):
            run_maestro_job(job,model)
        payload=next(body for path,body in calls if path=="/api/v1/generate")
        self.assertEqual(payload["minimax_h3_references"],refs)

    def test_references_frontend_filters_ready_models_and_uses_h3_inputs(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]; html=(root/"frontend"/"index.html").read_text(encoding="utf-8"); js=(root/"frontend"/"app.js").read_text(encoding="utf-8")
        for item in ("h3-image-input","h3-video-input","h3-audio-input"):
            self.assertIn(f'id="{item}"',html)
        self.assertNotIn('new Set(["References"',js)
        self.assertIn('selectedMode!=="References"||(m.provider==="maestro"&&m.kind==="video"&&m.status==="ready"&&m.omni_reference===true)',js)

    def test_animate_requires_exact_subject_and_motion_references_before_charge(self):
        from unittest.mock import patch
        model={"id":"maestro:minimax_h3_ref2va_fused_turbo","name":"H3 Fused References","provider":"maestro","kind":"video","maestro_model_type":"minimax_h3_ref2va_fused_turbo","omni_reference":True,"status":"ready"}
        with patch("app.main.model_by_id",return_value=model),patch("app.main._session_user",return_value={"username":"test","gpu_id":0}), \
             patch("app.main.change_credits") as charge,patch("app.main.spawn_user_task") as enqueue:
            status,result=self.request("POST","/api/generations",{"prompt":"Use <Picture 1> as identity and <Video 1> for movement","model_id":model["id"],"kind":"video","mode":"Animate","duration":5,"h3_references":[]})
        self.assertEqual(status,400); self.assertIn("exactamente una imagen del sujeto y un video de movimiento",result["detail"])
        charge.assert_not_called(); enqueue.assert_not_called()

    def test_animate_queues_owned_subject_image_and_motion_video(self):
        import json,tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch
        from PIL import Image
        model={"id":"maestro:minimax_h3_ref2va_fused_turbo","name":"H3 Fused References","provider":"maestro","kind":"video","maestro_model_type":"minimax_h3_ref2va_fused_turbo","omni_reference":True,"status":"ready"}
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); uploads=root/"uploads"; uploads.mkdir(); wrapper=root/"ffmpeg_wrappers"; wrapper.mkdir(); (wrapper/"ffprobe").touch(); image=uploads/"subject.png"; Image.new("RGB",(32,32),"green").save(image); video=uploads/"movement.mp4"; video.write_bytes(b"video fixture"); jobs=root/"jobs.json"; jobs.write_text("[]")
            probe=SimpleNamespace(stdout=json.dumps({"format":{"duration":"5"},"streams":[{"codec_type":"video"}]}))
            refs=[{"type":"image","path":str(image)},{"type":"video","path":str(video),"video_audio_role":"ignore"}]
            with patch("app.main.ENGINE_APP_DIR",root),patch("app.main.JOB_FILE",jobs),patch("app.main.upload_belongs_to",return_value=True), \
                 patch("app.main.subprocess.run",return_value=probe),patch("app.main.model_by_id",return_value=model), \
                 patch("app.main._session_user",return_value={"username":"test","gpu_id":0}),patch("app.main.change_credits",return_value={"balance":5}) as charge, \
                 patch("app.main.spawn_user_task") as enqueue:
                status,result=self.request("POST","/api/generations",{"prompt":"Use <Picture 1> as identity and <Video 1> for movement","model_id":model["id"],"kind":"video","mode":"Animate","duration":5,"h3_references":refs})
        self.assertEqual(status,202)
        self.assertEqual(result["mode"],"Animate")
        self.assertEqual(result["minimax_h3_references"],[
            {"type":"image","path":str(image),"image_intent":"identity","remove_background":False},
            {"type":"video","path":str(video),"video_intent":"motion","video_audio_role":"ignore"},
        ])
        charge.assert_called_once(); enqueue.assert_called_once()

    def test_animate_frontend_requires_owned_roles_and_ready_omni_model(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]; html=(root/"frontend"/"index.html").read_text(encoding="utf-8"); js=(root/"frontend"/"app.js").read_text(encoding="utf-8")
        self.assertIn('data-mode="Animate"',html); self.assertNotIn('data-mode="Animate" data-pending="true"',html)
        self.assertNotIn('"Animate"',js[js.index('const pendingModes='):js.index('const outputUrl=')])
        self.assertIn('selectedMode!=="Animate"||(m.provider==="maestro"&&m.kind==="video"&&m.status==="ready"&&m.omni_reference===true)',js)
        self.assertIn('Animate requiere exactamente una imagen del sujeto y un video de movimiento',js)

    def test_avatar_requires_image_and_voice_before_charging(self):
        from unittest.mock import patch
        model={"id":"maestro:minimax_h3_ref2va_fused_turbo","name":"H3 Fused References","provider":"maestro","kind":"video","maestro_model_type":"minimax_h3_ref2va_fused_turbo","omni_reference":True,"status":"ready"}
        with patch("app.main.model_by_id",return_value=model),patch("app.main._session_user",return_value={"username":"test","gpu_id":0}), \
             patch("app.main.change_credits") as charge,patch("app.main.spawn_user_task") as enqueue:
            status,result=self.request("POST","/api/generations",{"prompt":"Animate this avatar","model_id":model["id"],"kind":"video","mode":"Avatar","duration":5,"h3_references":[]})
        self.assertEqual(status,400); self.assertIn("imagen del avatar y una referencia de voz",result["detail"])
        charge.assert_not_called(); enqueue.assert_not_called()

    def test_avatar_queues_owned_image_and_voice_reference(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from PIL import Image
        model={"id":"maestro:minimax_h3_ref2va_fused_turbo","name":"H3 Fused References","provider":"maestro","kind":"video","maestro_model_type":"minimax_h3_ref2va_fused_turbo","omni_reference":True,"status":"ready"}
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); uploads=root/"uploads"; uploads.mkdir(); image=uploads/"avatar.png"; Image.new("RGB",(32,32),"blue").save(image)
            voices=root/"voices"/"test"; voices.mkdir(parents=True); voice_id="a"*32; voice=voices/(voice_id+".mp3"); voice.write_bytes(b"test voice")
            jobs=root/"jobs.json"; jobs.write_text("[]")
            refs=[{"type":"image","path":str(image)},{"type":"audio","reference_id":voice_id}]
            def authenticated_test_session(_handler):
                import app.main as main
                main.ACTIVE_USER.set("test"); main.ACTIVE_GPU.set(0)
                return {"username":"test","gpu_id":0}
            with patch("app.main.ENGINE_APP_DIR",root),patch("app.main.VOICE_REFERENCE_ROOT",root/"voices"),patch("app.main.JOB_FILE",jobs), \
                 patch("app.main.upload_belongs_to",return_value=True),patch("app.main.model_by_id",return_value=model), \
                 patch("app.main._session_user",side_effect=authenticated_test_session),patch("app.main.change_credits",return_value={"balance":5}) as charge, \
                 patch("app.main.spawn_user_task") as enqueue:
                status,result=self.request("POST","/api/generations",{"prompt":"Use <Picture 1> as the avatar and <Audio 1> as its voice","model_id":model["id"],"kind":"video","mode":"Avatar","duration":5,"h3_references":refs})
        self.assertEqual(status,202,result)
        self.assertEqual(result["minimax_h3_references"],[
            {"type":"image","path":str(image),"image_intent":"identity","remove_background":False},
            {"type":"audio","path":str(voice),"audio_intent":"voice"},
        ])
        charge.assert_called_once(); enqueue.assert_called_once()

    def test_avatar_rejects_another_users_voice_reference_before_charge(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from PIL import Image
        model={"id":"maestro:minimax_h3_ref2va_fused_turbo","name":"H3 Fused References","provider":"maestro","kind":"video","maestro_model_type":"minimax_h3_ref2va_fused_turbo","omni_reference":True,"status":"ready"}
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); uploads=root/"uploads"; uploads.mkdir(); image=uploads/"avatar.png"; Image.new("RGB",(32,32),"blue").save(image)
            other=root/"voices"/"another-user"; other.mkdir(parents=True); voice_id="b"*32; (other/(voice_id+".mp3")).write_bytes(b"private voice")
            with patch("app.main.ENGINE_APP_DIR",root),patch("app.main.VOICE_REFERENCE_ROOT",root/"voices"), \
                 patch("app.main.upload_belongs_to",return_value=True),patch("app.main.model_by_id",return_value=model), \
                 patch("app.main._session_user",return_value={"username":"test","gpu_id":0}),patch("app.main.change_credits") as charge,patch("app.main.spawn_user_task") as enqueue:
                status,result=self.request("POST","/api/generations",{"prompt":"Use <Picture 1> and <Audio 1>","model_id":model["id"],"kind":"video","mode":"Avatar","duration":5,"h3_references":[{"type":"image","path":str(image)},{"type":"audio","reference_id":voice_id}]})
        self.assertEqual(status,400); self.assertIn("ya no está disponible",result["detail"])
        charge.assert_not_called(); enqueue.assert_not_called()

    def test_avatar_frontend_exposes_voice_inputs_and_validates_required_references(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]; js=(root/"frontend"/"app.js").read_text(encoding="utf-8")
        self.assertNotIn('new Set(["Avatar"',js)
        self.assertIn('selectedMode!=="Avatar"||(m.provider==="maestro"&&m.kind==="video"&&m.status==="ready"&&m.omni_reference===true)',js)
        self.assertIn('selectedMode==="Avatar"&&!h3ReferenceItems.some(item=>item.type==="audio")',js)

    def test_blend_requires_two_images_before_charging(self):
        from unittest.mock import patch
        model={"id":"maestro:minimax_h3_ref2va_fused_turbo","name":"H3 Fused References","provider":"maestro","kind":"video","maestro_model_type":"minimax_h3_ref2va_fused_turbo","omni_reference":True,"status":"ready"}
        refs=[{"type":"image","path":"/tmp/one.png"}]
        with patch("app.main.model_by_id",return_value=model),patch("app.main._session_user",return_value={"username":"test","gpu_id":0}), \
             patch("app.main.change_credits") as charge,patch("app.main.spawn_user_task") as enqueue:
            status,result=self.request("POST","/api/generations",{"prompt":"Blend both identities","model_id":model["id"],"kind":"video","mode":"Blend","duration":5,"h3_references":refs})
        self.assertEqual(status,400); self.assertIn("exactamente dos imágenes",result["detail"])
        charge.assert_not_called(); enqueue.assert_not_called()

    def test_blend_queues_two_owned_images(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from PIL import Image
        model={"id":"maestro:minimax_h3_ref2va_fused_turbo","name":"H3 Fused References","provider":"maestro","kind":"video","maestro_model_type":"minimax_h3_ref2va_fused_turbo","omni_reference":True,"status":"ready"}
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); uploads=root/"uploads"; uploads.mkdir()
            images=[uploads/"one.png",uploads/"two.png"]
            for i,image in enumerate(images): Image.new("RGB",(32,32),(i*255,20,80)).save(image)
            jobs=root/"jobs.json"; jobs.write_text("[]")
            refs=[{"type":"image","path":str(image)} for image in images]
            with patch("app.main.ENGINE_APP_DIR",root),patch("app.main.JOB_FILE",jobs),patch("app.main.upload_belongs_to",return_value=True), \
                 patch("app.main.model_by_id",return_value=model),patch("app.main._session_user",return_value={"username":"test","gpu_id":0}), \
                 patch("app.main.change_credits",return_value={"balance":5}) as charge,patch("app.main.spawn_user_task") as enqueue:
                status,result=self.request("POST","/api/generations",{"prompt":"Blend both identities","model_id":model["id"],"kind":"video","mode":"Blend","duration":5,"h3_references":refs})
        self.assertEqual(status,202,result)
        self.assertEqual(result["minimax_h3_references"],[
            {"type":"image","path":str(images[0]),"image_intent":"identity","remove_background":False},
            {"type":"image","path":str(images[1]),"image_intent":"scene","remove_background":False},
        ])
        charge.assert_called_once(); enqueue.assert_called_once()

    def test_blend_frontend_uses_ready_omni_and_requires_two_images(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]; js=(root/"frontend"/"app.js").read_text(encoding="utf-8"); html=(root/"frontend"/"index.html").read_text(encoding="utf-8")
        self.assertNotIn('new Set(["Blend"',js)
        self.assertIn('selectedMode!=="Blend"||(m.provider==="maestro"&&m.kind==="video"&&m.status==="ready"&&m.omni_reference===true)',js)
        self.assertIn('selectedMode==="Blend"&&h3ReferenceItems.filter(item=>item.type==="image").length!==2',js)
        self.assertIn('image_intent:selectedMode==="Blend"?(h3ReferenceItems.filter(item=>item.type==="image").length===0?"identity":"scene")',js)
        self.assertIn('Blend asigna la primera imagen a identidad y la segunda a escena',js)
        self.assertIn('data-mode="Blend"',html)

    def test_retake_rejects_missing_or_invalid_video_range_before_charge(self):
        from unittest.mock import patch
        model={"id":"maestro:ltx2_25","name":"LTX-2.5 Distilled","provider":"maestro","kind":"video","maestro_model_type":"ltx2_25","status":"ready"}
        with patch("app.main.model_by_id",return_value=model),patch("app.main._session_user",return_value={"username":"test","gpu_id":0}), \
             patch("app.main.credit_snapshot",return_value={"balance":10}),patch("app.main.change_credits") as charge,patch("app.main.spawn_user_task") as enqueue:
            status,result=self.request("POST","/api/generations",{"prompt":"A different action","model_id":model["id"],"kind":"video","mode":"Retake","retake_start_time":3,"retake_end_time":2,"retake_strength":0.85})
        self.assertEqual(status,400); self.assertIn("creciente",result["detail"])
        charge.assert_not_called(); enqueue.assert_not_called()

    def test_retake_rejects_another_users_video_without_charge(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        model={"id":"maestro:ltx2_25","name":"LTX-2.5 Distilled","provider":"maestro","kind":"video","maestro_model_type":"ltx2_25","status":"ready"}
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);uploads=root/"uploads";uploads.mkdir();video=uploads/"private.mp4";video.write_bytes(b"private")
            with patch("app.main.ENGINE_APP_DIR",root),patch("app.main.model_by_id",return_value=model),patch("app.main._session_user",return_value={"username":"test","gpu_id":0}), \
                 patch("app.main.credit_snapshot",return_value={"balance":10}),patch("app.main.upload_belongs_to",return_value=False),patch("app.main.change_credits") as charge,patch("app.main.spawn_user_task") as enqueue:
                status,result=self.request("POST","/api/generations",{"prompt":"Change the action","model_id":model["id"],"kind":"video","mode":"Retake","retake_video":str(video),"retake_start_time":1,"retake_end_time":3,"retake_strength":0.8})
        self.assertEqual(status,403);self.assertIn("no pertenece a esta sesión",result["detail"])
        charge.assert_not_called();enqueue.assert_not_called()

    def test_retake_queues_owned_video_and_range_for_ltx_native_worker(self):
        import json,tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch
        model={"id":"maestro:ltx2_25","name":"LTX-2.5 Distilled","provider":"maestro","kind":"video","maestro_model_type":"ltx2_25","status":"ready"}
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); uploads=root/"uploads"; uploads.mkdir(); wrapper=root/"ffmpeg_wrappers"; wrapper.mkdir(); (wrapper/"ffprobe").touch(); video=uploads/"source.mp4"; video.write_bytes(b"video fixture"); jobs=root/"jobs.json"; jobs.write_text("[]")
            probe=SimpleNamespace(stdout=json.dumps({"format":{"duration":"6.58"},"streams":[{"codec_type":"video"}]}))
            with patch("app.main.ENGINE_APP_DIR",root),patch("app.main.JOB_FILE",jobs),patch("app.main.upload_belongs_to",return_value=True), \
                 patch("app.main.subprocess.run",return_value=probe),patch("app.main.model_by_id",return_value=model), \
                 patch("app.main._session_user",return_value={"username":"test","gpu_id":0}),patch("app.main.credit_snapshot",return_value={"balance":10}), \
                 patch("app.main.change_credits",return_value={"balance":5}) as charge,patch("app.main.spawn_user_task") as enqueue:
                status,result=self.request("POST","/api/generations",{"prompt":"A different action","model_id":model["id"],"kind":"video","mode":"Retake","duration":5,"retake_video":str(video),"retake_start_time":1.2,"retake_end_time":3.4,"retake_strength":0.8})
        self.assertEqual(status,202,result)
        self.assertEqual(result["retake_video"],str(video)); self.assertEqual(result["retake_start_time"],1.2); self.assertEqual(result["retake_end_time"],3.4); self.assertEqual(result["retake_strength"],0.8)
        self.assertEqual(result["credit_cost"],5); charge.assert_called_once(); enqueue.assert_called_once()

    def test_retake_worker_calls_maestro_native_endpoint_and_polls_real_job(self):
        from unittest.mock import patch
        from app.main import run_maestro_job
        model={"id":"maestro:ltx2_25","name":"LTX-2.5 Distilled","provider":"maestro","kind":"video","maestro_model_type":"ltx2_25","status":"ready"}
        job={"id":"retake-test","owner":"test","mode":"Retake","kind":"video","model_id":model["id"],"prompt":"A woman turns toward camera","retake_video":"/tmp/source.mp4","retake_start_time":1.2,"retake_end_time":3.4,"retake_strength":0.8,"resolution":"480p","ratio":"16:9","duration":5,"seed":123,"loras":[]}
        from pathlib import Path
        with patch("app.main.engine_video_models",return_value=[model]),patch("app.main.engine_image_models",return_value=[]),patch("app.main.engine_audio_models",return_value=[]), \
             patch("app.main.engine_request",side_effect=[{"job_id":"native-retake-123"},{"status":"completed","output_files":["retake-output.mp4"]}]) as maestro, \
             patch("app.main._find_engine_output",return_value=Path("/tmp/retake-output.mp4")), \
             patch("app.main._restore_retake_source_duration",return_value=Path("/tmp/feymanfield-retake.mp4")), \
             patch("app.main.update_job"),patch("app.main.release_engine_model"):
            run_maestro_job(job,model)
        self.assertEqual(maestro.call_args_list[0].args[0],"/api/v1/retake")
        payload=maestro.call_args_list[0].kwargs["payload"]
        self.assertEqual((payload["start_time"],payload["end_time"],payload["retake_strength"]),(1.2,3.4,0.8))
        self.assertEqual(payload["model_type"],"ltx2_25")
        self.assertFalse(payload["regenerate_audio"])
        self.assertEqual(job["retake_output_file"],"feymanfield-retake.mp4")
        self.assertEqual(job["output_url"],"/api/outputs/feymanfield-retake.mp4")

    def test_prompt_edit_requires_video_and_valid_range_before_charge(self):
        from unittest.mock import patch
        model={"id":"maestro:ltx2_22B_distilled_gguf_q4_k_m","name":"LTX-2.3 Q4","provider":"maestro","kind":"video","maestro_model_type":"ltx2_22B_distilled_gguf_q4_k_m","status":"ready"}
        with patch("app.main.model_by_id",return_value=model),patch("app.main._session_user",return_value={"username":"test","gpu_id":0}), \
             patch("app.main.credit_snapshot",return_value={"balance":10}),patch("app.main.change_credits") as charge,patch("app.main.spawn_user_task") as enqueue:
            status,result=self.request("POST","/api/generations",{"prompt":"Add a red scarf around her shoulders","model_id":model["id"],"kind":"video","mode":"PromptEdit","prompt_edit_start_time":3,"prompt_edit_end_time":2,"prompt_edit_lora_strength":1.0})
        self.assertEqual(status,400);self.assertIn("rango",result["detail"])
        charge.assert_not_called();enqueue.assert_not_called()

    def test_prompt_edit_queues_owned_video_for_ltx23_q4(self):
        import json,tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch
        model={"id":"maestro:ltx2_22B_distilled_gguf_q4_k_m","name":"LTX-2.3 Q4","provider":"maestro","kind":"video","maestro_model_type":"ltx2_22B_distilled_gguf_q4_k_m","status":"ready"}
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);uploads=root/"uploads";uploads.mkdir();wrapper=root/"ffmpeg_wrappers";wrapper.mkdir();(wrapper/"ffprobe").touch();video=uploads/"source.mp4";video.write_bytes(b"video fixture");jobs=root/"jobs.json";jobs.write_text("[]")
            probe=SimpleNamespace(stdout=json.dumps({"format":{"duration":"6.58"},"streams":[{"codec_type":"video"}]}))
            with patch("app.main.ENGINE_APP_DIR",root),patch("app.main.JOB_FILE",jobs),patch("app.main.upload_belongs_to",return_value=True),patch("app.main.subprocess.run",return_value=probe),patch("app.main.prompt_edit_lora_ready",return_value=True),patch("app.main.model_by_id",return_value=model), \
                 patch("app.main._session_user",return_value={"username":"test","gpu_id":0}),patch("app.main.credit_snapshot",return_value={"balance":10}),patch("app.main.change_credits",return_value={"balance":5}) as charge,patch("app.main.spawn_user_task") as enqueue:
                status,result=self.request("POST","/api/generations",{"prompt":"Add a red scarf around her shoulders","model_id":model["id"],"kind":"video","mode":"PromptEdit","duration":5,"prompt_edit_video":str(video),"prompt_edit_start_time":1.2,"prompt_edit_end_time":3.4,"prompt_edit_lora_strength":1.1})
        self.assertEqual(status,202,result);self.assertEqual(result["prompt_edit_video"],str(video));self.assertEqual(result["prompt_edit_lora_strength"],1.1)
        self.assertEqual(result["credit_cost"],5);charge.assert_called_once();enqueue.assert_called_once()

    def test_prompt_edit_requires_installed_ltx23_lora_before_charge(self):
        from unittest.mock import patch
        model={"id":"maestro:ltx2_22B_distilled_gguf_q4_k_m","name":"LTX-2.3 Q4","provider":"maestro","kind":"video","maestro_model_type":"ltx2_22B_distilled_gguf_q4_k_m","status":"ready"}
        with patch("app.main.model_by_id",return_value=model),patch("app.main.prompt_edit_lora_ready",return_value=False),patch("app.main._session_user",return_value={"username":"test","gpu_id":0}), \
             patch("app.main.credit_snapshot",return_value={"balance":10}),patch("app.main.change_credits") as charge,patch("app.main.spawn_user_task") as enqueue:
            status,result=self.request("POST","/api/generations",{"prompt":"Add a red scarf around her shoulders","model_id":model["id"],"kind":"video","mode":"PromptEdit","prompt_edit_video":"/tmp/not-read.mp4","prompt_edit_start_time":1,"prompt_edit_end_time":2})
        self.assertEqual(status,409);self.assertIn("adaptador",result["detail"])
        charge.assert_not_called();enqueue.assert_not_called()

    def test_prompt_edit_worker_calls_maestro_native_edit_anything(self):
        from pathlib import Path
        from unittest.mock import patch
        from app.main import run_maestro_job
        model={"id":"maestro:ltx2_22B_distilled_gguf_q4_k_m","name":"LTX-2.3 Q4","provider":"maestro","kind":"video","maestro_model_type":"ltx2_22B_distilled_gguf_q4_k_m","status":"ready"}
        job={"id":"prompt-edit-test","owner":"test","mode":"PromptEdit","kind":"video","model_id":model["id"],"prompt":"Add a red scarf around her shoulders","prompt_edit_video":"/tmp/source.mp4","retake_video":"/tmp/source.mp4","retake_start_time":1.2,"retake_end_time":3.4,"retake_strength":1.0,"prompt_edit_lora_strength":1.1,"resolution":"480p","ratio":"16:9","duration":5,"seed":123,"loras":[]}
        with patch("app.main.engine_video_models",return_value=[model]),patch("app.main.engine_image_models",return_value=[]),patch("app.main.engine_audio_models",return_value=[]),patch("app.main.engine_request",side_effect=[{"job_id":"native-edit-123"},{"status":"completed","output_files":["edit-output.mp4"]}]) as maestro,patch("app.main._find_engine_output",return_value=Path("/tmp/edit-output.mp4")),patch("app.main._restore_retake_source_duration",return_value=Path("/tmp/feymanfield-prompt-edit.mp4")),patch("app.main.update_job"),patch("app.main.release_engine_model"):
            run_maestro_job(job,model)
        self.assertEqual(maestro.call_args_list[0].args[0],"/api/v1/edit-anything")
        payload=maestro.call_args_list[0].kwargs["payload"]
        self.assertEqual((payload["model_type"],payload["start_time"],payload["end_time"],payload["lora_strength"]),(model["maestro_model_type"],1.2,3.4,1.1))
        self.assertEqual(payload["guidance_scale"],1.0);self.assertEqual(payload["num_inference_steps"],8)

    def test_prompt_edit_frontend_exposes_upload_range_and_ready_model_filter(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1];html=(root/"frontend"/"index.html").read_text(encoding="utf-8");js=(root/"frontend"/"app.js").read_text(encoding="utf-8")
        self.assertIn('id="prompt-edit-video-input"',html);self.assertIn('id="prompt-edit-start"',html);self.assertIn('id="prompt-edit-end"',html);self.assertIn('id="prompt-edit-strength"',html)
        self.assertNotIn('new Set(["PromptEdit"',js);self.assertIn('selectedMode!=="PromptEdit"||(m.provider==="maestro"&&m.kind==="video"&&m.status==="ready"&&m.maestro_model_type==="ltx2_22B_distilled_gguf_q4_k_m")',js)
        self.assertIn('"/api/v1/edit-anything"', (root/"app"/"main.py").read_text(encoding="utf-8"))

    def test_video_outpaint_rejects_empty_padding_before_charge(self):
        from unittest.mock import patch
        model={"id":"maestro:ltx2_22B_distilled_gguf_q4_k_m","name":"LTX-2.3 Q4","provider":"maestro","kind":"video","maestro_model_type":"ltx2_22B_distilled_gguf_q4_k_m","status":"ready"}
        with patch("app.main.model_by_id",return_value=model),patch("app.main._session_user",return_value={"username":"test","gpu_id":0}),patch("app.main.credit_snapshot",return_value={"balance":10}),patch("app.main.change_credits") as charge,patch("app.main.spawn_user_task") as enqueue:
            status,result=self.request("POST","/api/generations",{"prompt":"Continue the scene naturally","model_id":model["id"],"kind":"video","mode":"Outpaint","video_outpaint_pads":[0,0,0,0]})
        self.assertEqual(status,400);self.assertIn("Añade entre 1 y 512",result["detail"])
        charge.assert_not_called();enqueue.assert_not_called()

    def test_video_outpaint_queues_owned_clip_and_pixel_padding(self):
        import json,tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch
        model={"id":"maestro:ltx2_22B_distilled_gguf_q4_k_m","name":"LTX-2.3 Q4","provider":"maestro","kind":"video","maestro_model_type":"ltx2_22B_distilled_gguf_q4_k_m","status":"ready"}
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);uploads=root/"uploads";uploads.mkdir();wrapper=root/"ffmpeg_wrappers";wrapper.mkdir();(wrapper/"ffprobe").touch();video=uploads/"source.mp4";video.write_bytes(b"video fixture");jobs=root/"jobs.json";jobs.write_text("[]")
            probe=SimpleNamespace(stdout=json.dumps({"format":{"duration":"4.0"},"streams":[{"codec_type":"video"},{"codec_type":"audio"}]}))
            with patch("app.main.ENGINE_APP_DIR",root),patch("app.main.JOB_FILE",jobs),patch("app.main.upload_belongs_to",return_value=True),patch("app.main.subprocess.run",return_value=probe),patch("app.main.model_by_id",return_value=model),patch("app.main._session_user",return_value={"username":"test","gpu_id":0}),patch("app.main.credit_snapshot",return_value={"balance":10}),patch("app.main.change_credits",return_value={"balance":5}) as charge,patch("app.main.spawn_user_task") as enqueue:
                status,result=self.request("POST","/api/generations",{"prompt":"Extend the scene with the same sunset beach","model_id":model["id"],"kind":"video","mode":"Outpaint","duration":4,"video_outpaint":str(video),"video_outpaint_pads":[0,0,96,96]})
        self.assertEqual(status,202,result);self.assertEqual(result["video_outpaint"],str(video));self.assertEqual(result["video_outpaint_pads"],[0,0,96,96]);self.assertEqual(result["credit_cost"],5)
        charge.assert_called_once();enqueue.assert_called_once()

    def test_video_outpaint_worker_calls_native_maestro_outpaint(self):
        from pathlib import Path
        from unittest.mock import patch
        from app.main import run_maestro_job
        model={"id":"maestro:ltx2_22B_distilled_gguf_q4_k_m","name":"LTX-2.3 Q4","provider":"maestro","kind":"video","maestro_model_type":"ltx2_22B_distilled_gguf_q4_k_m","status":"ready"}
        job={"id":"video-outpaint-test","owner":"test","mode":"Outpaint","kind":"video","model_id":model["id"],"prompt":"Continue the sunset beach beyond the frame","video_outpaint":"/tmp/source.mp4","video_outpaint_pads":[0,0,96,96],"duration":4,"seed":123,"loras":[]}
        with patch("app.main.engine_video_models",return_value=[model]),patch("app.main.engine_image_models",return_value=[]),patch("app.main.engine_audio_models",return_value=[]),patch("app.main.engine_request",side_effect=[{"job_id":"native-outpaint-123"},{"status":"completed","output_files":["outpaint-output.mp4"]}]) as maestro,patch("app.main.update_job"),patch("app.main.release_engine_model"):
            run_maestro_job(job,model)
        self.assertEqual(maestro.call_args_list[0].args[0],"/api/v1/outpaint")
        self.assertNotIn("/api/v1/generate",[call.args[0] for call in maestro.call_args_list])
        self.assertEqual(job.get("status"),"completed")
        payload=maestro.call_args_list[0].kwargs["payload"]
        self.assertEqual((payload["pad_top"],payload["pad_bottom"],payload["pad_left"],payload["pad_right"]),(0,0,96,96))
        self.assertTrue(payload["preserve_source_audio"]);self.assertTrue(payload["mask_preserving_outpaint"])

    def test_video_outpaint_frontend_exposes_upload_padding_and_ready_model(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1];html=(root/"frontend"/"index.html").read_text(encoding="utf-8");js=(root/"frontend"/"app.js").read_text(encoding="utf-8")
        for item in ("video-outpaint-input","video-outpaint-top","video-outpaint-bottom","video-outpaint-left","video-outpaint-right"):self.assertIn(f'id="{item}"',html)
        self.assertNotIn('new Set(["Outpaint"',js);self.assertIn('selectedMode!=="Outpaint"||(m.provider==="maestro"&&m.kind==="video"&&m.status==="ready"&&m.maestro_model_type==="ltx2_22B_distilled_gguf_q4_k_m")',js)
        self.assertIn('"/api/v1/outpaint"',(root/"app"/"main.py").read_text(encoding="utf-8"))

    def test_video_film_grain_rejects_invalid_intensity_before_charge(self):
        from unittest.mock import patch
        model={"id":"maestro:ltx2_25","name":"LTX-2.5","provider":"maestro","kind":"video","maestro_model_type":"ltx2_25","status":"ready"}
        with patch("app.main.model_by_id",return_value=model),patch("app.main._session_user",return_value={"username":"test","gpu_id":0}),patch("app.main.credit_snapshot",return_value={"balance":10}),patch("app.main.change_credits") as charge,patch("app.main.spawn_user_task") as enqueue:
            status,result=self.request("POST","/api/generations",{"prompt":"Film grain processing","model_id":model["id"],"kind":"video","mode":"FilmGrain","film_grain_intensity":0})
        self.assertEqual(status,400);self.assertIn("intensidad",result["detail"])
        charge.assert_not_called();enqueue.assert_not_called()

    def test_video_film_grain_queues_owned_clip_and_controls(self):
        import json,tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch
        model={"id":"maestro:ltx2_25","name":"LTX-2.5","provider":"maestro","kind":"video","maestro_model_type":"ltx2_25","status":"ready"}
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);uploads=root/"uploads";uploads.mkdir();wrapper=root/"ffmpeg_wrappers";wrapper.mkdir();(wrapper/"ffprobe").touch();video=uploads/"source.mp4";video.write_bytes(b"video fixture");jobs=root/"jobs.json";jobs.write_text("[]")
            probe=SimpleNamespace(stdout=json.dumps({"format":{"duration":"3.0"},"streams":[{"codec_type":"video"},{"codec_type":"audio"}]}))
            with patch("app.main.ENGINE_APP_DIR",root),patch("app.main.JOB_FILE",jobs),patch("app.main.upload_belongs_to",return_value=True),patch("app.main.subprocess.run",return_value=probe),patch("app.main.model_by_id",return_value=model),patch("app.main._session_user",return_value={"username":"test","gpu_id":0}),patch("app.main.credit_snapshot",return_value={"balance":10}),patch("app.main.change_credits",return_value={"balance":5}) as charge,patch("app.main.spawn_user_task") as enqueue:
                status,result=self.request("POST","/api/generations",{"prompt":"Film grain processing","model_id":model["id"],"kind":"video","mode":"FilmGrain","duration":3,"film_grain_video":str(video),"film_grain_intensity":0.04,"film_grain_saturation":0.65})
        self.assertEqual(status,202,result);self.assertEqual(result["film_grain_video"],str(video));self.assertEqual(result["film_grain_intensity"],0.04);self.assertEqual(result["film_grain_saturation"],0.65);self.assertEqual(result["credit_cost"],5)
        charge.assert_called_once();enqueue.assert_called_once()

    def test_video_film_grain_worker_calls_maestro_tool_and_never_generic_generation(self):
        from unittest.mock import patch
        from app.main import run_maestro_job
        model={"id":"maestro:ltx2_25","name":"LTX-2.5","provider":"maestro","kind":"video","maestro_model_type":"ltx2_25","status":"ready"}
        job={"id":"film-grain-test","owner":"test","mode":"FilmGrain","kind":"video","model_id":model["id"],"prompt":"Film grain processing","film_grain_video":"/tmp/source.mp4","film_grain_intensity":0.04,"film_grain_saturation":0.65,"duration":3,"ratio":"16:9","resolution":"480p","loras":[]}
        with patch("app.main.engine_video_models",return_value=[model]),patch("app.main.engine_image_models",return_value=[]),patch("app.main.engine_audio_models",return_value=[]),patch("app.main.engine_request",side_effect=[{"job_id":"native-film-grain-123"},{"status":"completed","output_files":["source_film_grain.mp4"]}]) as maestro,patch("app.main.update_job"),patch("app.main.release_engine_model"):
            run_maestro_job(job,model)
        self.assertEqual(maestro.call_args_list[0].args[0],"/api/v1/tools/film-grain")
        self.assertNotIn("/api/v1/generate",[call.args[0] for call in maestro.call_args_list])
        self.assertEqual(job.get("status"),"completed")
        payload=maestro.call_args_list[0].kwargs["payload"]
        self.assertEqual(payload,{"video_path":"/tmp/source.mp4","intensity":0.04,"saturation":0.65})

    def test_video_film_grain_frontend_exposes_upload_controls_and_local_tool(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1];html=(root/"frontend"/"index.html").read_text(encoding="utf-8");js=(root/"frontend"/"app.js").read_text(encoding="utf-8");backend=(root/"app"/"main.py").read_text(encoding="utf-8")
        for item in ("film-grain-input","film-grain-intensity","film-grain-saturation"):self.assertIn(f'id="{item}"',html)
        self.assertNotIn('new Set(["Repaint","Recast","Upscale","FilmGrain"])',js)
        self.assertIn('"/api/v1/tools/film-grain"',backend)

    def test_retake_restores_source_frame_count_and_audio_after_latent_rounding(self):
        import tempfile,subprocess
        from pathlib import Path
        from unittest.mock import patch
        from app.main import _restore_retake_source_duration,_video_stream_info
        ffmpeg=Path(__file__).resolve().parents[1]/"vendor"/"maestro"/"app"/"ffmpeg_wrappers"/"ffmpeg"
        if not ffmpeg.is_file(): self.skipTest("Maestro FFmpeg wrapper is unavailable")
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/"source.mp4";generated=root/"short-retake.mp4"
            subprocess.run([str(ffmpeg),"-hide_banner","-loglevel","error","-y","-f","lavfi","-i","testsrc2=duration=4:size=64x64:rate=24","-f","lavfi","-i","sine=frequency=440:duration=4","-c:v","libx264","-pix_fmt","yuv420p","-c:a","aac",str(source)],check=True,timeout=30)
            subprocess.run([str(ffmpeg),"-hide_banner","-loglevel","error","-y","-f","lavfi","-i","testsrc2=duration=3.666667:size=64x64:rate=24","-c:v","libx264","-pix_fmt","yuv420p",str(generated)],check=True,timeout=30)
            job={"id":"retake-frame-count","owner":"test","retake_video":str(source),"retake_start_time":1,"retake_end_time":3}
            with patch("app.main.DATA_DIR",root),patch("app.main.register_output"):
                output=_restore_retake_source_duration(generated,job)
            info=_video_stream_info(output)
            self.assertEqual(info["frames"],96);self.assertTrue(info["has_audio"])
            self.assertEqual(job["retake_generated_frames"],40);self.assertEqual(job["retake_final_frames"],96)

    def test_retake_recovery_and_worker_serialize_source_restoration(self):
        import threading,time
        from pathlib import Path
        from unittest.mock import patch
        from app.main import _restore_retake_source_duration
        active=0;peak=0;guard=threading.Lock();results=[]
        def assemble(_source, _job):
            nonlocal active,peak
            with guard: active+=1;peak=max(peak,active)
            time.sleep(0.04)
            with guard: active-=1
            return Path('/tmp/serialized-retake.mp4')
        job={'id':'retake-concurrent-recovery','retake_video':'/tmp/source.mp4'}
        with patch('app.main._restore_retake_source_duration_locked',side_effect=assemble):
            workers=[threading.Thread(target=lambda:results.append(_restore_retake_source_duration('/tmp/generated.mp4',job))) for _ in range(2)]
            for worker in workers:worker.start()
            for worker in workers:worker.join(timeout=2)
        self.assertEqual(len(results),2);self.assertEqual(peak,1)

    def test_retake_frontend_requires_source_range_and_ready_ltx25(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]; html=(root/"frontend"/"index.html").read_text(encoding="utf-8"); js=(root/"frontend"/"app.js").read_text(encoding="utf-8")
        self.assertIn('id="retake-video-input"',html); self.assertIn('id="retake-start"',html); self.assertIn('id="retake-end"',html); self.assertIn('id="retake-strength"',html)
        self.assertNotIn('new Set(["Retake"',js)
        self.assertIn('selectedMode!=="Retake"||(m.provider==="maestro"&&m.kind==="video"&&m.status==="ready"&&["ltx2_25","ltx2_25_dev"].includes(m.maestro_model_type))',js)
        self.assertIn('if(selectedMode==="Retake"&&!retakeVideoPath)',js)
        self.assertIn('"/api/v1/retake"', (root/"app"/"main.py").read_text(encoding="utf-8"))

    def test_titles_requires_overlay_text_before_charging(self):
        from unittest.mock import patch
        model={"id":"maestro:ltx2_25","name":"LTX-2.5 Distilled","provider":"maestro","kind":"video","status":"ready"}
        with patch("app.main.model_by_id",return_value=model),patch("app.main._session_user",return_value={"username":"test","gpu_id":0}), \
             patch("app.main.change_credits") as charge,patch("app.main.spawn_user_task") as enqueue:
            status,result=self.request("POST","/api/generations",{"prompt":"A cinematic sunset background","model_id":model["id"],"kind":"video","mode":"Titles","duration":5})
        self.assertEqual(status,400); self.assertIn("1 y 80 caracteres",result["detail"])
        charge.assert_not_called(); enqueue.assert_not_called()

    def test_titles_queues_video_and_persists_overlay_options(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        model={"id":"maestro:ltx2_25","name":"LTX-2.5 Distilled","provider":"maestro","kind":"video","status":"ready"}
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); jobs=root/"jobs.json"; jobs.write_text("[]")
            with patch("app.main.DATA_DIR",root),patch("app.main.JOB_FILE",jobs),patch("app.main.model_by_id",return_value=model), \
                 patch("app.main._session_user",return_value={"username":"test","gpu_id":0}),patch("app.main.credit_snapshot",return_value={"balance":10}), \
                 patch("app.main.change_credits",return_value={"balance":5}) as charge,patch("app.main.spawn_user_task") as enqueue:
                status,result=self.request("POST","/api/generations",{"prompt":"A cinematic sunset background","model_id":model["id"],"kind":"video","mode":"Titles","duration":5,"title_text":"Una nueva historia","title_position":"top"})
        self.assertEqual(status,202,result)
        self.assertEqual(result["title_text"],"Una nueva historia"); self.assertEqual(result["title_position"],"top")
        self.assertEqual(result["credit_cost"],5); charge.assert_called_once(); enqueue.assert_called_once()

    def test_titles_frontend_exposes_text_position_and_ready_video_models(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]; html=(root/"frontend"/"index.html").read_text(encoding="utf-8"); js=(root/"frontend"/"app.js").read_text(encoding="utf-8")
        self.assertIn('id="title-text"',html); self.assertIn('id="title-position"',html)
        self.assertIn('selectedMode!=="Titles"||(m.provider==="maestro"&&m.kind==="video"&&m.status==="ready")',js)
        self.assertIn('selectedMode==="Titles"?{title_text:$("#title-text").value.trim(),title_position:$("#title-position").value}',js)
        self.assertNotIn('new Set(["Titles"',js)


    def test_scail_repaint_route_queues_owner_scoped_job(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from PIL import Image
        model={"id":"maestro:scail2_14B_fast","name":"SCAIL Fast","provider":"maestro","kind":"video","maestro_model_type":"scail2_14B_fast","status":"ready"}
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);uploads=root/"uploads";uploads.mkdir()
            video=uploads/"source.mp4";video.write_bytes(b"video")
            target=uploads/"target.png";Image.new("RGB",(480,608),"green").save(target)
            with patch("app.main.ENGINE_APP_DIR",root),patch("app.main.JOB_FILE",root/"jobs.json"), \
                 patch("app.main._session_user",return_value={"username":"test","gpu_id":0}),patch("app.main.credit_snapshot",return_value={"balance":10}), \
                 patch("app.main.model_by_id",return_value=model),patch("app.main.upload_belongs_to",return_value=True), \
                 patch("app.main._video_stream_info",return_value={"fps":24,"frames":120,"width":480,"height":608}), \
                 patch("app.main.change_credits",return_value={"balance":5}) as charge,patch("app.main.spawn_user_task") as enqueue:
                status,result=self.request("POST","/api/video/repaint/generate",{"video_path":str(video),"target_frame_path":str(target),"prompt":"Replace the subject naturally."})
                job=json.loads((root/"jobs.json").read_text())[0]
        self.assertEqual(status,202);self.assertEqual(job["mode"],"Repaint");self.assertEqual(job["owner"],"test")
        self.assertEqual(job["repaint_video"],str(video));self.assertEqual(job["repaint_target_frame"],str(target))
        charge.assert_called_once();enqueue.assert_called_once()

    def test_scail_repaint_rejects_foreign_upload_before_charge(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        model={"id":"maestro:scail2_14B_fast","name":"SCAIL Fast","provider":"maestro","kind":"video","maestro_model_type":"scail2_14B_fast","status":"ready"}
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);uploads=root/"uploads";uploads.mkdir();video=uploads/"foreign.mp4";video.write_bytes(b"video")
            with patch("app.main.ENGINE_APP_DIR",root),patch("app.main._session_user",return_value={"username":"test","gpu_id":0}),patch("app.main.credit_snapshot",return_value={"balance":10}), \
                 patch("app.main.model_by_id",return_value=model),patch("app.main.upload_belongs_to",return_value=False) as belongs, \
                 patch("app.main.change_credits") as charge,patch("app.main.spawn_user_task") as enqueue:
                status,result=self.request("POST","/api/video/repaint/generate",{"video_path":str(video),"target_frame_path":"/tmp/foreign.png","prompt":"Replace the subject."})
        self.assertEqual(status,400);self.assertIn("video propio",result["detail"])
        belongs.assert_called_once();charge.assert_not_called();enqueue.assert_not_called()

    def test_scail_worker_publishes_assembled_clip_not_intermediate_window(self):
        from unittest.mock import patch
        from app.main import run_maestro_job
        model={"id":"maestro:scail2_14B_fast","name":"SCAIL Fast","provider":"maestro","kind":"video","maestro_model_type":"scail2_14B_fast","status":"ready"}
        intermediate="2026-11-12-08h25m04s_window-1.mp4";assembled="2026-11-12-08h31m39s_final.mp4"
        job={"id":"scail-final-output","prompt":"Replace naturally","model_id":model["id"],"mode":"Repaint","kind":"video","duration":5,"references":[],"ratio":"source","resolution":"480p","repaint_video":"/tmp/source.mp4","repaint_target_frame":"/tmp/target.png","status":"queued"}
        calls=[]
        def request(path,method="GET",payload=None,timeout=10):
            calls.append((path,payload))
            if path=="/api/v1/repaint":return {"job_id":"scail-complete"}
            if path=="/api/v1/status/scail-complete":return {"status":"completed","output_files":[intermediate,assembled]}
            return {}
        updates=[]
        with patch("app.main.engine_image_models",return_value=[]),patch("app.main.engine_video_models",return_value=[model]),              patch("app.main.engine_audio_models",return_value=[]),patch("app.main.engine_request",side_effect=request),              patch("app.main.release_engine_model"),patch("app.main.update_job",side_effect=lambda _id,**kw:updates.append(kw)):
            run_maestro_job(job,model)
        completed=next(item for item in updates if item.get("status")=="completed")
        self.assertEqual(completed["output_files"],[assembled])
        self.assertTrue(completed["output_url"].endswith(assembled))

    def test_scail_output_uses_last_assembled_artifact(self):
        from app.main import _final_scail_output
        intermediate="2026-11-12-08h25m04s_window-1.mp4"
        assembled="2026-11-12-08h31m39s_final.mp4"
        self.assertEqual(_final_scail_output([intermediate,assembled]),assembled)
        with self.assertRaises(RuntimeError):
            _final_scail_output([])

    def test_ltx_output_uses_complete_sliding_window_artifact(self):
        from app.main import _final_ltx_output
        windows = ["window-1.mp4", "window-2.mp4", "window-3.mp4", "window-4-full.mp4"]
        self.assertEqual(_final_ltx_output(windows, "ltx2_22B_10eros"), ["window-4-full.mp4"])
        self.assertEqual(_final_ltx_output(["single.mp4"], "ltx2_22B_10eros"), ["single.mp4"])
        self.assertEqual(_final_ltx_output(windows, "minimax_h3_fused_turbo"), windows)

    def test_scail_workers_use_native_maestro_endpoints(self):
        from unittest.mock import patch
        from app.main import run_maestro_job
        for mode,model_type,endpoint,job_fields in [
            ("Repaint","scail2_14B_fast","/api/v1/repaint",{"repaint_video":"/tmp/source.mp4","repaint_target_frame":"/tmp/target.png"}),
            ("Recast","scail2_14B_recast_fast","/api/v1/recast",{"recast_video":"/tmp/source.mp4","recast_reference":"/tmp/ref.png","recast_target":"the person","recast_preserve_bystanders":True}),
        ]:
            model={"id":"maestro:"+model_type,"name":mode,"provider":"maestro","kind":"video","maestro_model_type":model_type,"status":"ready"}
            job={"id":"scail-"+mode,"prompt":"Keep natural motion.","model_id":model["id"],"mode":mode,"kind":"video","duration":5,"references":[],"ratio":"source","resolution":"480p","status":"queued",**job_fields}
            calls=[]
            def request(path,method="GET",payload=None,timeout=10):
                calls.append((path,payload))
                if path==endpoint:return {"job_id":"upstream-scail"}
                if path=="/api/v1/status/upstream-scail":return {"status":"failed","error":"test stop"}
                return {}
            with patch("app.main.engine_image_models",return_value=[]),patch("app.main.engine_video_models",return_value=[model]), \
                 patch("app.main.engine_audio_models",return_value=[]),patch("app.main.engine_request",side_effect=request), \
                 patch("app.main.release_engine_model"),patch("app.main.update_job"):
                run_maestro_job(job,model)
            payload=next(body for path,body in calls if path==endpoint)
            self.assertEqual(payload["model_type"],model_type)
            self.assertEqual(payload["resolution_profile"],"480p")
            if mode=="Repaint":self.assertEqual(payload["target_frame_path"],"/tmp/target.png")
            else:self.assertEqual(payload["ref_image_path"],"/tmp/ref.png")


if __name__ == "__main__":
    unittest.main()
