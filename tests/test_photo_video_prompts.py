import json
import unittest
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "vendor" / "maestro" / "app"))

from services.photo_video_prompts import generate_photo_visual_prompts  # noqa: E402


class PhotoVideoPromptTests(unittest.TestCase):
    def setUp(self):
        self.segments = [
            {"sequence": 1, "start": 0.0, "end": 25.0, "duration_seconds": 25.0, "narration_excerpt": "La luz viaja desde el Sol."},
            {"sequence": 2, "start": 25.0, "end": 40.0, "duration_seconds": 15.0, "narration_excerpt": "La atmósfera dispersa la luz azul."},
        ]

    def test_one_strictly_keyed_image_prompt_is_returned_per_ordered_segment(self):
        calls = []

        def fake_generate(**kwargs):
            calls.append(kwargs)
            return json.dumps({"prompts": {"segment_01": "A documentary photo of sunlight traveling through space.", "segment_02": "Blue light scattering through Earth's atmosphere."}})

        planned = generate_photo_visual_prompts("Guion completo", self.segments, fake_generate)

        self.assertEqual([item["sequence"] for item in planned], [1, 2])
        self.assertEqual([item["narration_excerpt"] for item in planned], [item["narration_excerpt"] for item in self.segments])
        self.assertEqual(planned[0]["image_prompt"], "A documentary photo of sunlight traveling through space.")
        self.assertEqual(planned[1]["image_prompt"], "Blue light scattering through Earth's atmosphere.")
        self.assertTrue(calls[0]["remote_json_schema"])
        schema = calls[0]["json_schema"]["properties"]["prompts"]
        self.assertEqual(schema["required"], ["segment_01", "segment_02"])
        self.assertIs(schema["additionalProperties"], False)

    def test_silent_segments_preserve_continuity_without_advancing_script(self):
        from services.photo_video_prompts import build_photo_prompt_request
        segments = [{"sequence": 1, "start": 0, "end": 10, "duration_seconds": 10, "narration_excerpt": ""}]
        prompt, _schema, normalized = build_photo_prompt_request("Guion completo", segments)
        self.assertEqual(normalized[0]["narration_excerpt"], "")
        self.assertIn("No spoken words were detected", prompt)
        self.assertIn("do not advance the narrative", prompt)

    def test_requested_cartoon_style_is_preserved_in_each_image_prompt(self):
        calls = []
        direction = "Explica con dibujos animados cómo funciona un ajolote."

        def fake_generate(**kwargs):
            calls.append(kwargs)
            return json.dumps({"prompts": {
                "segment_01": "An axolotl swims in a clear lake.",
                "segment_02": "Its external gills absorb oxygen in the water.",
            }})

        planned = generate_photo_visual_prompts(
            "Guion educativo del ajolote", self.segments, fake_generate,
            visual_direction=direction,
        )

        self.assertIn(direction, calls[0]["prompt"])
        self.assertIn("requested visual style is binding", calls[0]["system_prompt"].lower())
        self.assertTrue(all("cartoon" in item["image_prompt"].lower() for item in planned))
        self.assertTrue(all("non-photorealistic" in item["image_prompt"].lower() for item in planned))

    def test_rejects_missing_or_empty_visual_prompts(self):
        for response in ('{"prompts":{"segment_01":"only one"}}', '{"prompts":{"segment_01":" ","segment_02":"valid prompt"}}'):
            with self.subTest(response=response), self.assertRaises(ValueError):
                generate_photo_visual_prompts("Guion", self.segments, lambda **_: response)

    def test_rejects_non_contiguous_or_overlong_input_segments(self):
        invalid = [dict(self.segments[0]), dict(self.segments[1])]
        invalid[1]["start"] = 26.0
        with self.assertRaisesRegex(ValueError, "contiguous"):
            generate_photo_visual_prompts("Guion", invalid, lambda **_: "{}")


if __name__ == "__main__":
    unittest.main()
