from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace

from scripts.align_photo_narration import extract_word_timestamps, find_local_model_dir


class AlignNarrationTests(unittest.TestCase):
    def test_extracts_ordered_word_times_and_clamps_model_overhang(self):
        segments = [
            SimpleNamespace(words=[
                SimpleNamespace(word=" Hola", start=-0.1, end=0.25),
                SimpleNamespace(word=" mundo.", start=0.25, end=1.1),
            ]),
        ]
        self.assertEqual(
            extract_word_timestamps(segments, duration_seconds=1.0),
            [
                {"text": "Hola", "start": 0.0, "end": 0.25},
                {"text": "mundo.", "start": 0.25, "end": 1.0},
            ],
        )

    def test_finds_only_complete_cached_local_model_snapshots(self):
        with tempfile.TemporaryDirectory() as temporary:
            snapshots = Path(temporary) / "whisper" / "models--Systran--faster-whisper-small" / "snapshots"
            good = snapshots / "cached-revision"
            bad = snapshots / "incomplete-revision"
            good.mkdir(parents=True)
            bad.mkdir(parents=True)
            (good / "model.bin").write_bytes(b"weights")
            (good / "config.json").write_text("{}")
            (bad / "model.bin").write_bytes(b"weights")
            self.assertEqual(find_local_model_dir(temporary), good)

    def test_rejects_transcriptions_without_word_level_timestamps(self):
        with self.assertRaisesRegex(ValueError, "word-level timestamps"):
            extract_word_timestamps([SimpleNamespace(words=[])], duration_seconds=4.0)


if __name__ == "__main__":
    unittest.main()
