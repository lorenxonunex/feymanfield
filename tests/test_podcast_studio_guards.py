import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.podcast_studio import (
    PodcastStudioManager,
    PODCAST_VIDEO_MODEL_MAP,
    _omnivoice_segment_timeout_seconds,
    _podcast_engine_timeout_seconds,
    _split_audio_text_at_word_boundary,
)


class PodcastStudioGuardTests(unittest.TestCase):
    def test_text_subdivision_preserves_all_words_in_order(self):
        source = "Primera idea. Segunda parte con contexto y cierre final."
        left, right = _split_audio_text_at_word_boundary(source)
        self.assertTrue(left)
        self.assertTrue(right)
        self.assertEqual((left + " " + right).split(), source.split())

    def test_h3_timeout_exceeds_the_observed_twenty_minute_job(self):
        self.assertGreaterEqual(
            _podcast_engine_timeout_seconds(
                "h3", "minimax_h3_ref2va_fused_turbo", 243, "1280x720"
            ),
            3600,
        )

    def test_omnivoice_timeout_is_not_the_old_five_minute_limit(self):
        self.assertGreaterEqual(_omnivoice_segment_timeout_seconds("texto corto"), 900)
        self.assertLessEqual(_omnivoice_segment_timeout_seconds("palabra " * 200), 1800)

    def test_fallback_script_respects_selected_model_window_size(self):
        manager = PodcastStudioManager.__new__(PodcastStudioManager)
        manager._call_openai_json = lambda *_args, **_kwargs: None
        for model_id in ("minimax_h3_dwd", "ltx2_25"):
            cfg = PODCAST_VIDEO_MODEL_MAP[model_id]
            plan = manager._generate_script_plan(
                topic="un tema suficientemente largo para activar el fallback local",
                tone="conversacional",
                duration_minutes=1,
                extra_notes="",
                model_cfg=cfg,
                n_hosts=1,
            )
            self.assertEqual(len(plan["segments"]), max(4, __import__("math").ceil(60 / cfg["clip_seconds"])))
            self.assertTrue(all(len(seg["text"].split()) <= cfg["words_per_clip"] for seg in plan["segments"]))

    def test_produce_request_persists_the_selected_ltx_model(self):
        project = {
            "id": "pod_test",
            "owner": "default",
            "status": "planned",
            "audio_mode": "omnivoice",
            "voice_id": "voice-test",
            "video_model": "minimax_h3_dwd",
            "segments": [{"index": 1, "text": "Hola", "status": "pending"}],
        }
        manager = PodcastStudioManager.__new__(PodcastStudioManager)
        manager._load_project = lambda _project_id: project
        manager._save_project = lambda _proj: None
        manager._public_project = lambda proj: dict(proj)
        manager.voice_profiles_fn = lambda _owner: [{"id": "voice-test", "name": "Voz"}]
        manager._cancel_flags = set()
        manager._running_threads = {}

        class FakeThread:
            def __init__(self, **_kwargs):
                pass

            def start(self):
                pass

        with patch("app.podcast_studio.threading.Thread", FakeThread):
            result = manager.start_production(
                "default", "pod_test", {"video_model": "ltx2_25", "steps": ""}
            )
        self.assertEqual(result["video_model"], "ltx2_25")
        self.assertEqual(result["video_model_name"], PODCAST_VIDEO_MODEL_MAP["ltx2_25"]["name"])
        self.assertEqual(result["clip_seconds"], PODCAST_VIDEO_MODEL_MAP["ltx2_25"]["clip_seconds"])
        self.assertGreater(
            _podcast_engine_timeout_seconds(
                "h3", "minimax_h3_ref2va_fused_turbo", 243, "1920x1080"
            ),
            3600,
        )

    def test_oversized_omnivoice_audio_is_resynthesized_as_ordered_windows(self):
        with tempfile.TemporaryDirectory() as temporary:
            manager = PodcastStudioManager.__new__(PodcastStudioManager)
            measured = {}

            def fake_synthesize(_owner, _voice, text, path):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"wav")
                measured[str(path)] = len(text.split()) * 0.52

            manager._synthesize_segment_audio = fake_synthesize
            manager._probe_duration = lambda path: measured[str(path)]
            source = "Hoy explicamos esta idea con calma porque merece una explicación clara y completa para todas las personas que nos están escuchando."
            pieces = manager._synthesize_bounded_audio_segment(
                "default", {}, source, Path(temporary), "seg_001", 9.65
            )
            self.assertGreater(len(pieces), 1)
            self.assertTrue(all(duration <= 9.65 for _, _, duration in pieces))
            self.assertEqual(" ".join(text for text, _, _ in pieces).split(), source.split())


if __name__ == "__main__":
    unittest.main()
