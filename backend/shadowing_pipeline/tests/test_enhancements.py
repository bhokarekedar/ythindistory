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


class TestPhase2ScriptValidator(unittest.TestCase):
    def test_validator_detects_blocking_errors(self):
        from shadowing_pipeline.core.validator import validate_script_content

        # Missing spoken for section title chapter
        bad_script_1 = {
            "title": "Bad 1",
            "segments": [
                {"id": "sec1", "type": "section_title", "text": "Part 1: Office", "chapter": True}
            ],
        }
        rep1 = validate_script_content(bad_script_1)
        self.assertFalse(rep1.is_valid)
        self.assertTrue(any("missing required 'spoken'" in e for e in rep1.errors))

        # Missing spoken on currency ($50)
        bad_script_2 = {
            "title": "Bad 2",
            "segments": [
                {"id": "p1", "type": "shadow", "text": "I paid $50 for this book."}
            ],
        }
        rep2 = validate_script_content(bad_script_2)
        self.assertFalse(rep2.is_valid)
        self.assertTrue(any("currency ($)" in e for e in rep2.errors))

        # Duplicate ID
        bad_script_3 = {
            "title": "Bad 3",
            "segments": [
                {"id": "same_id", "type": "narration", "text": "Hello."},
                {"id": "same_id", "type": "shadow", "text": "Repeat this."},
            ],
        }
        rep3 = validate_script_content(bad_script_3)
        self.assertFalse(rep3.is_valid)
        self.assertTrue(any("Duplicate segment id" in e for e in rep3.errors))

        # shadow_pair with < 2 lines
        bad_script_4 = {
            "title": "Bad 4",
            "segments": [
                {"id": "sp1", "type": "shadow_pair", "lines": [{"text": "Single line"}]}
            ],
        }
        rep4 = validate_script_content(bad_script_4)
        self.assertFalse(rep4.is_valid)
        self.assertTrue(any("must contain at least 2 lines" in e for e in rep4.errors))

    def test_validator_detects_warnings(self):
        from shadowing_pipeline.core.validator import validate_script_content

        script = {
            "title": "Valid With Warnings",
            "segments": [
                {
                    "id": "s1",
                    "type": "shadow",
                    "text": "The weather is very pleasant today.",
                    "stress": ["rainy"],  # 'rainy' not in text!
                }
            ],
        }
        rep = validate_script_content(script, config={"expected_shadow_lines": 50})
        self.assertTrue(rep.is_valid)  # Still valid (warnings do not block)
        self.assertTrue(any("stress word 'rainy' not found" in w for w in rep.warnings))
        self.assertTrue(any("Shadow line count (1) is below expected" in w for w in rep.warnings))
        self.assertTrue(any("Estimated script duration" in w for w in rep.warnings))


if __name__ == "__main__":
    unittest.main()
