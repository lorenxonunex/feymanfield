import unittest

from app.photo_video_timeline import build_photo_segments, photo_video_frame_count


class PhotoVideoTimelineTests(unittest.TestCase):
    def test_frame_counts_round_up_each_segment_to_cover_measured_audio(self):
        durations = [25.0] * 18 + [21.365]
        frame_counts = [photo_video_frame_count(duration, fps=24) for duration in durations]
        encoded_duration = sum(frame_counts) / 24
        measured_duration = sum(durations)
        self.assertEqual(frame_counts[-1], 513)
        self.assertGreaterEqual(encoded_duration, measured_duration)
        self.assertLess(encoded_duration - measured_duration, len(durations) / 24)

    def test_measured_audio_is_split_into_exactly_25_second_slots_without_losing_words(self):
        words = [
            {"text": "Inicio", "start": 0.1, "end": 0.6},
            {"text": "primero.", "start": 24.7, "end": 25.1},
            {"text": "Después", "start": 25.2, "end": 25.7},
            {"text": "cierre.", "start": 51.9, "end": 52.2},
        ]

        segments = build_photo_segments(52.4, words, max_seconds=25.0)

        self.assertEqual(len(segments), 3)
        self.assertEqual(
            [(segment["sequence"], segment["start"], segment["end"], segment["duration_seconds"]) for segment in segments],
            [(1, 0.0, 25.0, 25.0), (2, 25.0, 50.0, 25.0), (3, 50.0, 52.4, 2.4)],
        )
        self.assertEqual([segment["narration_excerpt"] for segment in segments], ["Inicio primero.", "Después", "cierre."])
        self.assertLessEqual(max(segment["duration_seconds"] for segment in segments), 25.0)

    def test_invalid_or_empty_alignment_is_rejected_instead_of_reusing_generic_prompts(self):
        with self.assertRaisesRegex(ValueError, "duration"):
            build_photo_segments(0, [{"text": "palabra", "start": 0, "end": 1}])
        with self.assertRaisesRegex(ValueError, "word timestamps"):
            build_photo_segments(30, [])

    def test_words_are_assigned_once_by_timestamp_midpoint(self):
        words = [
            {"text": "antes", "start": 24.8, "end": 25.2},
            {"text": "después", "start": 25.1, "end": 25.4},
        ]
        segments = build_photo_segments(50, words)
        self.assertEqual([segment["narration_excerpt"] for segment in segments], ["", "antes después"])


if __name__ == "__main__":
    unittest.main()
