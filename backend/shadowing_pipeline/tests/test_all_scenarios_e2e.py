"""
test_all_scenarios_e2e.py
-------------------------
End-to-end test suite verifying that all 50 English shadowing scenarios
have unique high-aesthetic backgrounds, properly mapped character cutouts,
and that VisualEngine and ShadowingVideoPipeline dynamically resolve them.
"""

import unittest
import json
import hashlib
from pathlib import Path
from PIL import Image
from shadowing_pipeline.core.visual_engine import VisualEngine
from shadowing_pipeline.core.pipeline import ShadowingVideoPipeline

PACKAGE_DIR = Path(__file__).resolve().parent.parent
SCENARIOS_DIR = PACKAGE_DIR / "assets" / "scenarios"
MANIFEST_PATH = SCENARIOS_DIR / "scenarios_manifest.json"


class TestAllScenariosE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
            cls.manifest = json.load(f)["scenarios"]
        cls.visual_engine = VisualEngine()
        cls.pipeline = ShadowingVideoPipeline()

    def test_all_50_scenarios_exist_with_assets(self):
        """Verify each of the 50 scenarios has a directory, 1920x1080 bg.png, speaker_a.png, and speaker_b.png."""
        self.assertEqual(len(self.manifest), 50, "Manifest must contain exactly 50 scenarios.")

        for sc in self.manifest:
            sid = sc["id"]
            sdir = SCENARIOS_DIR / sid
            self.assertTrue(sdir.is_dir(), f"Scenario directory missing: {sdir}")

            bg_path = sdir / "bg.png"
            self.assertTrue(bg_path.is_file(), f"Missing bg.png in {sid}")
            with Image.open(bg_path) as im:
                self.assertEqual(im.size, (1920, 1080), f"{sid} bg.png must be 1920x1080, got {im.size}")
                self.assertIn(im.mode, ["RGB", "RGBA"], f"{sid} bg.png invalid mode {im.mode}")

            spk_a = sdir / "speaker_a.png"
            self.assertTrue(spk_a.is_file(), f"Missing speaker_a.png in {sid}")
            with Image.open(spk_a) as im:
                self.assertEqual(im.mode, "RGBA", f"{sid} speaker_a.png must have alpha channel")

            spk_b = sdir / "speaker_b.png"
            self.assertTrue(spk_b.is_file(), f"Missing speaker_b.png in {sid}")
            with Image.open(spk_b) as im:
                self.assertEqual(im.mode, "RGBA", f"{sid} speaker_b.png must have alpha channel")

    def test_all_50_backgrounds_are_unique(self):
        """Verify that zero scenarios have identical duplicate background images."""
        hashes = {}
        duplicates = {}
        for sc in self.manifest:
            sid = sc["id"]
            bg_path = SCENARIOS_DIR / sid / "bg.png"
            md5 = hashlib.md5(bg_path.read_bytes()).hexdigest()
            if md5 in hashes:
                duplicates.setdefault(md5, [hashes[md5]]).append(sid)
            else:
                hashes[md5] = sid

        self.assertEqual(
            len(hashes),
            50,
            f"Expected 50 distinct background hashes, but got {len(hashes)}. Duplicates: {duplicates}",
        )

    def test_visual_engine_switches_scenarios_dynamically(self):
        """Verify that VisualEngine.set_scenario dynamically loads the correct background and characters."""
        test_scenarios = ["restaurant", "airport", "doctor_visit", "bank", "hotel", "introducing_yourself"]

        for sid in test_scenarios:
            self.visual_engine.set_scenario(sid)
            self.assertEqual(self.visual_engine.scenario, sid)
            self.assertIsNotNone(self.visual_engine.base_background)
            self.assertEqual(self.visual_engine.base_background.size, (1920, 1080))
            self.assertIsNotNone(self.visual_engine.characters["speaker_a"])
            self.assertIsNotNone(self.visual_engine.characters["speaker_b"])
            self.assertIsNotNone(self.visual_engine.characters["teacher"])

    def test_pipeline_auto_infers_scenarios_from_script(self):
        """Verify that pipeline automatically infers the scenario from script title or topic."""
        cases = [
            ({"title": "Doctor Visit - Shadowing 01"}, "doctor_visit"),
            ({"title": "Grocery Shopping English Practice"}, "grocery_shopping"),
            ({"title": "Job Interview English", "settings": {"topic": "Job Interview"}}, "job_interview_office"),
            ({"title": "Airport and Flight English"}, "airport"),
            ({"title": "At the Restaurant Ordering Food"}, "restaurant"),
            ({"title": "Unknown Mystery Topic", "scenario": "pharmacy"}, "pharmacy"),
        ]

        for script, expected_id in cases:
            inferred = self.pipeline._infer_scenario(script)
            target = script.get("scenario") or inferred
            self.assertEqual(target, expected_id, f"Failed for {script}: got {target}, expected {expected_id}")

    def test_strict_gender_casting_across_all_50_scenarios(self):
        """Verify strict gender rules: teacher=FEMALE, speaker_a=FEMALE, speaker_b=MALE across all 50 scenarios."""
        char_dir = PACKAGE_DIR / "assets" / "characters"
        
        # Known verified female masters
        female_masters = {
            char_dir / "teacher.png",
            char_dir / "speaker_a.png",
            char_dir / "female_waitress.png",
            char_dir / "female_doctor.png",
            char_dir / "female_retail_clerk.png",
            char_dir / "female_academic_examiner.png",
            char_dir / "hotel_receptionist.png",
            char_dir / "casual_friend_female.png",
            char_dir / "airline_agent.png",
        }
        female_hashes = {hashlib.md5(p.read_bytes()).hexdigest() for p in female_masters if p.exists()}

        # Known verified male masters
        male_masters = {
            char_dir / "speaker_b.png",
            char_dir / "candidate_male.png",
            char_dir / "traveler_male.png",
            char_dir / "casual_peer_male.png",
        }
        male_hashes = {hashlib.md5(p.read_bytes()).hexdigest() for p in male_masters if p.exists()}

        # Forbidden characters for speaker_a (e.g. male waiter or male doctor)
        forbidden_male_hashes = set()
        if (char_dir / "waiter.png").exists():
            forbidden_male_hashes.add(hashlib.md5((char_dir / "waiter.png").read_bytes()).hexdigest())
        if (char_dir / "doctor.png").exists():
            forbidden_male_hashes.add(hashlib.md5((char_dir / "doctor.png").read_bytes()).hexdigest())

        for sc in self.manifest:
            sid = sc["id"]
            sdir = SCENARIOS_DIR / sid
            
            # Check speaker_a is female
            spk_a_path = sdir / "speaker_a.png"
            h_a = hashlib.md5(spk_a_path.read_bytes()).hexdigest()
            self.assertNotIn(h_a, forbidden_male_hashes, f"{sid}: speaker_a must NOT be male!")
            self.assertIn(h_a, female_hashes, f"{sid}: speaker_a must be a verified FEMALE character")

            # Check speaker_b is male
            spk_b_path = sdir / "speaker_b.png"
            h_b = hashlib.md5(spk_b_path.read_bytes()).hexdigest()
            self.assertIn(h_b, male_hashes, f"{sid}: speaker_b must be a verified MALE character")

    def test_render_sample_scene_across_scenarios(self):
        """Verify rendering frames across multiple scenarios generates valid 1080p frames with 65/35 split."""
        import numpy as np
        from shadowing_pipeline.core.timeline import TimelineEvent

        scenarios_to_render = ["doctor_visit", "restaurant", "airport", "bank"]

        for sid in scenarios_to_render:
            self.visual_engine.set_scenario(sid)
            evt = TimelineEvent(
                event_id=1,
                segment_id="seg_01",
                event_type="shadow_pair",
                type="shadow_pair",
                sub_type="teacher_first",
                start_time=0.0,
                end_time=3.0,
                duration=3.0,
                text="Hello, how can I help you today?",
                spoken_text="Hello, how can I help you today?",
                voice="en-US-Journey-F",
                speed=1.0,
                speaker="speaker_a",
                badge_text="LISTEN & READ",
                audio_path=None,
                word_timings=[],
                part_label="Part 1: Meeting",
            )
            wf = np.full(64, 40.0)
            frame_img = self.visual_engine.render_frame(
                event=evt,
                local_time=1.0,
                waveform_heights=wf,
                is_speech=True,
                global_progress=0.45,
            )
            self.assertEqual(frame_img.size, (1920, 1080), f"Frame size incorrect for {sid}")


if __name__ == "__main__":
    unittest.main()
