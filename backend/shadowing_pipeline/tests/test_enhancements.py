import unittest
from shadowing_pipeline.core.schema import (
    ShadowScript,
    parse_and_validate_script,
    merge_script_chunks,
)


class TestPhase1SchemaAndChunkMerge(unittest.TestCase):
    def test_schema_with_shorts_stress_scene(self):
        data = {
            "title": "Interview English",
            "shorts": [
                {
                    "title": "Short 1",
                    "hook_text": "How to answer Tell Me About Yourself",
                    "segment_ids": ["p1_01", "p1_02"],
                    "description": "Short practice clip #shorts",
                }
            ],
            "segments": [
                {
                    "id": "intro_sec",
                    "type": "section_title",
                    "text": "Part 1: Greetings",
                    "spoken": "Part one. Greetings.",
                    "chapter": True,
                    "scene": "A modern corporate office lobby with glass windows",
                },
                {
                    "id": "p1_01",
                    "type": "shadow",
                    "text": "Good morning, thank you for having me.",
                    "stress": ["morning", "having"],
                },
                {
                    "id": "p1_pair",
                    "type": "shadow_pair",
                    "lines": [
                        {
                            "voice": "speaker_a",
                            "text": "Did you find the office easily?",
                            "stress": ["easily"],
                        },
                        {
                            "voice": "speaker_b",
                            "text": "Yes, your directions were very clear.",
                            "stress": ["clear"],
                        },
                    ],
                },
            ],
        }
        script = parse_and_validate_script(data, require_youtube=False)
        self.assertEqual(len(script.shorts), 1)
        self.assertEqual(script.shorts[0].title, "Short 1")
        self.assertEqual(script.segments[0].scene, "A modern corporate office lobby with glass windows")
        self.assertEqual(script.segments[1].stress, ["morning", "having"])
        self.assertEqual(script.segments[2].lines[0].stress, ["easily"])

    def test_chunk_merge(self):
        chunk1 = {
            "title": "Lesson 01",
            "youtube": {"title": "Full Lesson"},
            "shorts": [
                {"title": "Short A", "hook_text": "Hook A", "segment_ids": ["s1"]}
            ],
            "segments": [
                {"id": "s1", "type": "shadow", "text": "Sentence one."}
            ],
        }
        chunk2 = {
            "shorts": [
                {"title": "Short B", "hook_text": "Hook B", "segment_ids": ["s2"]}
            ],
            "segments": [
                {"id": "s2", "type": "shadow", "text": "Sentence two."}
            ],
        }
        merged = merge_script_chunks(chunk1, chunk2)
        self.assertEqual(merged["title"], "Lesson 01")
        self.assertEqual(len(merged["segments"]), 2)
        self.assertEqual(merged["segments"][0]["id"], "s1")
        self.assertEqual(merged["segments"][1]["id"], "s2")
        self.assertEqual(len(merged["shorts"]), 2)
        self.assertEqual(merged["shorts"][0]["title"], "Short A")
        self.assertEqual(merged["shorts"][1]["title"], "Short B")


if __name__ == "__main__":
    unittest.main()
