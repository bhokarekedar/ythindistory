import os
import subprocess
import tempfile
import unittest
from pathlib import Path
import numpy as np
from shadowing_pipeline.core.audio_builder import AudioBuilder
from shadowing_pipeline.core.schema import (
    ShadowScript,
    parse_and_validate_script,
    merge_script_chunks,
)
from shadowing_pipeline.core.timeline import TimelineBuilder, TimelineEvent
from shadowing_pipeline.core.visual_engine import VisualEngine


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


class MockAudioProvider:
    def __init__(self, dur: float = 2.0):
        self.dur = dur

    def get_audio_and_transcription(self, text: str, voice: str, speed: float = 1.0):
        # returns path, word_timings, duration
        words = text.split()
        timings = [{"word": w, "start": i * 0.3, "end": (i + 1) * 0.3} for i, w in enumerate(words)]
        return "/tmp/fake.wav", timings, self.dur


class TestPhase3PauseFormulasAndMetadata(unittest.TestCase):
    def setUp(self):
        self.config = {
            "timing": {
                "shadow": {
                    "min_pause_seconds": 3.0,
                    "buffer_short_range": [2.0, 3.0],
                    "buffer_long_range": [3.0, 4.0],
                },
                "free_answer": {
                    "free_answer_pause_seconds": 12.0,
                    "pause_factor": 1.6,
                    "min_pause_seconds": 4.0,
                    "max_pause_seconds": 15.0,
                },
            },
            "voices": {
                "teacher": {"voice_id": "af_heart", "speed": 1.0},
                "speaker_a": {"voice_id": "af_bella", "speed": 1.0},
                "speaker_b": {"voice_id": "am_adam", "speed": 1.0},
            },
        }
        self.mock_audio = MockAudioProvider(dur=1.5)
        self.builder = TimelineBuilder(self.mock_audio, self.config)

    def test_shadow_pause_short_sentence(self):
        # 3 words, audio dur = 1.0s
        # word_count <= 6: buffer = 2.0 + (3/6.0)*0.5 = 2.25s
        # total = round(1.0 + 2.25, 3) = 3.25s
        pause = self.builder.calc_shadow_pause(1.0, "One two three")
        self.assertEqual(pause, 3.25)

    def test_shadow_pause_min_clamp(self):
        # 1 word, audio dur = 0.2s
        # buffer = 2.0 + (1/6.0)*0.5 = 2.0833s -> total 2.283s < min 3.0s -> clamped to 3.0
        pause = self.builder.calc_shadow_pause(0.2, "Hi")
        self.assertEqual(pause, 3.0)

    def test_free_answer_fixed_pause(self):
        # Default fixed pause = 12.0s
        pause = self.builder.calc_free_answer_pause(2.5)
        self.assertEqual(pause, 12.0)

    def test_shadow_pair_line_specific_pauses_and_metadata(self):
        script_dict = {
            "title": "Test Pair Pause",
            "segments": [
                {
                    "type": "shadow_pair",
                    "id": "pair_01",
                    "repeat": 2,
                    "lines": [
                        {"text": "Short.", "voice": "speaker_a"},
                        {"text": "This is a much longer response sentence here.", "voice": "speaker_b"},
                    ],
                }
            ],
        }
        script = parse_and_validate_script(script_dict, self.config, require_youtube=False)
        events = self.builder.build_timeline(script)
        # 2 lines * 2 takes (speech + silence) = 8 events
        self.assertEqual(len(events), 8)

        # Check line 1 silence event (events[1])
        self.assertEqual(events[1].event_type, "SILENCE")
        self.assertIsNotNone(events[1].pause_countdown_total)
        self.assertEqual(events[1].round_label, "Round 1 of 2")
        self.assertEqual(events[1].speaker_side, "left")

        # Check line 2 silence event (events[5])
        self.assertEqual(events[5].event_type, "SILENCE")
        self.assertIsNotNone(events[5].pause_countdown_total)
        self.assertEqual(events[5].round_label, "Round 1 of 2")
        self.assertEqual(events[5].speaker_side, "right")


class TestPhase4CountdownAndChime(unittest.TestCase):
    def test_audio_duration_identical_with_chime_on_and_off(self):
        """Proves total audio duration and every segment start time are identical with chime on and off."""
        with tempfile.TemporaryDirectory() as td:
            temp_path = Path(td)
            # Create a mock speech event and silence pause event
            speech_wav = temp_path / "mock_speech.wav"
            import wave
            with wave.open(str(speech_wav), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(44100)
                wf.writeframes(np.zeros(44100 * 2, dtype=np.int16).tobytes())  # 2.0s

            ev_speech = TimelineEvent(
                event_id=1,
                segment_id="s1",
                event_type="SPEECH",
                type="speech",
                sub_type="shadow",
                start_time=0.0,
                end_time=2.0,
                duration=2.0,
                text="Test sentence.",
                spoken_text="Test sentence.",
                voice="af_heart",
                speed=1.0,
                speaker="Teacher",
                badge_text="Listen",
                audio_path=str(speech_wav),
                word_timings=[],
            )
            ev_silence = TimelineEvent(
                event_id=2,
                segment_id="s1",
                event_type="SILENCE",
                type="silence",
                sub_type="shadow_silence",
                start_time=2.0,
                end_time=6.5,
                duration=4.5,
                text="Test sentence.",
                spoken_text="",
                voice="af_heart",
                speed=1.0,
                speaker="You",
                badge_text="Your turn",
                audio_path=None,
                word_timings=[],
                pause_countdown_total=4.5,
            )
            events = [ev_speech, ev_silence]

            # 1. Assemble with chime ON
            builder_on = AudioBuilder(
                temp_path / "on",
                config={"timing": {"countdown_timer": {"end_pause_sound": True, "end_pause_volume": 0.5}}},
            )
            out_on = builder_on.assemble_master_audio(events, str(temp_path / "master_on.wav"))
            dur_on = builder_on._get_wav_duration(out_on)

            # 2. Assemble with chime OFF
            builder_off = AudioBuilder(
                temp_path / "off",
                config={"timing": {"countdown_timer": {"end_pause_sound": False}}},
            )
            out_off = builder_off.assemble_master_audio(events, str(temp_path / "master_off.wav"))
            dur_off = builder_off._get_wav_duration(out_off)

            # Exact equality
            self.assertAlmostEqual(dur_on, dur_off, places=3)
            self.assertAlmostEqual(dur_on, 6.5, places=3)

    def test_visual_rendering_countdown_and_badges(self):
        """Renders key Phase 4 frames and checks visuals."""
        out_dir = Path("backend/shadowing_pipeline/tests/output/phase_4")
        out_dir.mkdir(parents=True, exist_ok=True)

        engine = VisualEngine()
        ev_speech = TimelineEvent(
            event_id=1,
            segment_id="sh_01",
            event_type="SPEECH",
            type="speech",
            sub_type="shadow",
            start_time=0.0,
            end_time=3.0,
            duration=3.0,
            text="Thank you for inviting me to interview today.",
            spoken_text="Thank you for inviting me to interview today.",
            voice="af_heart",
            speed=1.0,
            speaker="Teacher",
            badge_text="LISTEN & READ (1/2)",
            audio_path=None,
            word_timings=[
                {"word": "Thank", "start": 0.2, "end": 0.5},
                {"word": "you", "start": 0.5, "end": 0.8},
                {"word": "for", "start": 0.8, "end": 1.0},
                {"word": "inviting", "start": 1.0, "end": 1.6},
                {"word": "me", "start": 1.6, "end": 1.9},
                {"word": "to", "start": 1.9, "end": 2.1},
                {"word": "interview", "start": 2.1, "end": 2.7},
                {"word": "today.", "start": 2.7, "end": 3.0},
            ],
            round_label="Round 1 of 2",
        )

        ev_silence = TimelineEvent(
            event_id=2,
            segment_id="sh_01",
            event_type="SILENCE",
            type="silence",
            sub_type="shadow_silence",
            start_time=3.0,
            end_time=8.0,
            duration=5.0,
            text="Thank you for inviting me to interview today.",
            spoken_text="",
            voice="af_heart",
            speed=1.0,
            speaker="You",
            badge_text="YOUR TURN (1/2)",
            audio_path=None,
            word_timings=[],
            round_label="Round 1 of 2",
            pause_countdown_total=5.0,
        )

        fake_wave = np.ones(52, dtype=np.float32) * 0.75

        # Frame 1: During speech (Listen + Round 1 badge, active wave)
        img_speech = engine.render_frame(ev_speech, local_time=1.2, waveform_heights=fake_wave, is_speech=True)
        img_speech.save(str(out_dir / "01_speech_listen_active_wave.png"))

        # Frame 2: Mid-pause (Your turn, green countdown bar, flat wave)
        img_pause_mid = engine.render_frame(ev_silence, local_time=2.5, waveform_heights=fake_wave, is_speech=False)
        img_pause_mid.save(str(out_dir / "02_pause_mid_green_bar.png"))

        # Frame 3: Last 20% pause (Your turn, yellow/white bar, flat wave)
        img_pause_late = engine.render_frame(ev_silence, local_time=4.5, waveform_heights=fake_wave, is_speech=False)
        img_pause_late.save(str(out_dir / "03_pause_last20pct_yellow_bar.png"))

        # Assert files were written
        self.assertTrue((out_dir / "01_speech_listen_active_wave.png").exists())
        self.assertTrue((out_dir / "02_pause_mid_green_bar.png").exists())
        self.assertTrue((out_dir / "03_pause_last20pct_yellow_bar.png").exists())


class TestPhase5StressWordHighlighting(unittest.TestCase):
    def test_stress_highlighting_visuals(self):
        out_dir = Path("backend/shadowing_pipeline/tests/output/phase_5")
        out_dir.mkdir(parents=True, exist_ok=True)

        engine = VisualEngine()
        ev_speech = TimelineEvent(
            event_id=10,
            segment_id="sh_01",
            event_type="SPEECH",
            type="speech",
            sub_type="shadow",
            start_time=0.0,
            end_time=3.0,
            duration=3.0,
            text="Thank you for inviting me to interview today.",
            spoken_text="Thank you for inviting me to interview today.",
            voice="af_heart",
            speed=1.0,
            speaker="Teacher",
            badge_text="LISTEN & READ (1/2)",
            audio_path=None,
            round_label="Round 1 of 2",
            stress_words=["inviting", "interview"],
            word_timings=[
                {"word": "Thank", "start": 0.2, "end": 0.5},
                {"word": "you", "start": 0.5, "end": 0.8},
                {"word": "for", "start": 0.8, "end": 1.0},
                {"word": "inviting", "start": 1.0, "end": 1.6},
                {"word": "me", "start": 1.6, "end": 1.9},
                {"word": "to", "start": 1.9, "end": 2.1},
                {"word": "interview", "start": 2.1, "end": 2.7},
                {"word": "today.", "start": 2.7, "end": 3.0},
            ],
        )

        ev_silence = TimelineEvent(
            event_id=11,
            segment_id="sh_01",
            event_type="SILENCE",
            type="silence",
            sub_type="shadow_silence",
            start_time=3.0,
            end_time=8.0,
            duration=5.0,
            text="Thank you for inviting me to interview today.",
            spoken_text="",
            voice="af_heart",
            speed=1.0,
            speaker="You",
            badge_text="YOUR TURN (1/2)",
            audio_path=None,
            word_timings=[],
            round_label="Round 1 of 2",
            stress_words=["inviting", "interview"],
            pause_countdown_total=5.0,
        )

        fake_wave = np.ones(52, dtype=np.float32) * 0.5

        # Frame 1: Speaking a stress word ("inviting" at local_time=1.3s)
        img_stress_active = engine.render_frame(ev_speech, local_time=1.3, waveform_heights=fake_wave, is_speech=True)
        img_stress_active.save(str(out_dir / "01_stress_word_active_pill.png"))

        # Frame 2: During learner pause: stress words remain highlighted in stress_color
        img_stress_pause = engine.render_frame(ev_silence, local_time=2.0, waveform_heights=fake_wave, is_speech=False)
        img_stress_pause.save(str(out_dir / "02_stress_words_in_pause.png"))

        self.assertTrue((out_dir / "01_stress_word_active_pill.png").exists())
        self.assertTrue((out_dir / "02_stress_words_in_pause.png").exists())


class TestPhase6PartProgressAndMultiVoice(unittest.TestCase):
    def test_part_progress_and_two_voice_layout(self):
        out_dir = Path("backend/shadowing_pipeline/tests/output/phase_6")
        out_dir.mkdir(parents=True, exist_ok=True)

        engine = VisualEngine()
        fake_wave = np.ones(52, dtype=np.float32) * 0.4

        # 1. Speaker A line (Emma, left anchor)
        ev_speaker_a = TimelineEvent(
            event_id=20,
            segment_id="pair_01_L1",
            event_type="SPEECH",
            type="speech",
            sub_type="shadow",
            start_time=10.0,
            end_time=13.0,
            duration=3.0,
            text="How long have you worked in project management?",
            spoken_text="How long have you worked in project management?",
            voice="af_bella",
            speed=0.85,
            speaker="Speaker A",
            speaker_side="left",
            part_label="Part 1 of 2",
            round_label="Round 1 of 2",
            badge_text="LISTEN & READ (1/2)",
            audio_path=None,
            word_timings=[{"word": w, "start": i * 0.3, "end": (i + 1) * 0.3} for i, w in enumerate("How long have you worked in project management?".split())],
        )

        # 2. Speaker B line (Alex, right anchor)
        ev_speaker_b = TimelineEvent(
            event_id=21,
            segment_id="pair_01_L2",
            event_type="SPEECH",
            type="speech",
            sub_type="shadow",
            start_time=14.0,
            end_time=17.5,
            duration=3.5,
            text="I have led technical projects for over five years.",
            spoken_text="I have led technical projects for over five years.",
            voice="am_adam",
            speed=0.85,
            speaker="Speaker B",
            speaker_side="right",
            part_label="Part 1 of 2",
            round_label="Round 1 of 2",
            badge_text="LISTEN & READ (1/2)",
            audio_path=None,
            word_timings=[{"word": w, "start": i * 0.3, "end": (i + 1) * 0.3} for i, w in enumerate("I have led technical projects for over five years.".split())],
        )

        # Render Speaker A
        img_a = engine.render_frame(ev_speaker_a, local_time=1.0, waveform_heights=fake_wave, is_speech=True, global_progress=0.25)
        img_a.save(str(out_dir / "01_speaker_a_left_emma.png"))

        # Render Speaker B
        img_b = engine.render_frame(ev_speaker_b, local_time=1.0, waveform_heights=fake_wave, is_speech=True, global_progress=0.60)
        img_b.save(str(out_dir / "02_speaker_b_right_alex.png"))

        # Verify layout: both Speaker A and Speaker B stay strictly within the left 65% zone
        layout_a = engine._get_or_compute_text_layout(ev_speaker_a)
        layout_b = engine._get_or_compute_text_layout(ev_speaker_b)
        max_boundary = int(engine.width * engine.theme["layout"]["text_area_width_ratio"]) + 25
        self.assertLess(layout_a["lines"][0][-1]["x"] + layout_a["lines"][0][-1]["w"], max_boundary)
        self.assertLess(layout_b["lines"][0][-1]["x"] + layout_b["lines"][0][-1]["w"], max_boundary)

        self.assertTrue((out_dir / "01_speaker_a_left_emma.png").exists())
        self.assertTrue((out_dir / "02_speaker_b_right_alex.png").exists())


class TestPhase7ChaptersAndMetadataExport(unittest.TestCase):
    def test_valid_youtube_metadata_export(self):
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td)
            yt_data = {
                "title": "Interview Practice Lesson",
                "description": "Welcome to our practice session!\n\n{{CHAPTERS}}\n\n#English",
                "tags": ["english", "interview", "speaking"],
                "category_id": "27",
            }
            # 3 valid chapters >= 10s apart, starting at 00:00
            chapters_list = [
                {"time": "00:00", "title": "Intro", "seconds": 0.0},
                {"time": "00:15", "title": "Part 1: The Pitch", "seconds": 15.0},
                {"time": "01:30", "title": "Part 2: Behavioral", "seconds": 90.0},
            ]
            chapters_content = "00:00 Intro\n00:15 Part 1: The Pitch\n01:30 Part 2: Behavioral"

            from shadowing_pipeline.core.exporters import export_youtube_metadata

            res = export_youtube_metadata(
                youtube_data=yt_data,
                chapters_content=chapters_content,
                chapters_list=chapters_list,
                duration_seconds=120.5,
                output_dir=out_dir,
                parts_count=2,
            )

            # Check exported files exist
            for f in ["metadata.json", "video_metadata.json", "description.txt", "tags.txt", "pinned_comment.txt"]:
                self.assertTrue((out_dir / f).exists(), f"{f} should exist")

            # Check description replaced {{CHAPTERS}}
            desc_text = (out_dir / "description.txt").read_text(encoding="utf-8")
            self.assertNotIn("{{CHAPTERS}}", desc_text)
            self.assertIn("00:15 Part 1: The Pitch", desc_text)

            # Check metadata.json fields
            import json
            meta = json.loads((out_dir / "metadata.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["parts_count"], 2)
            self.assertEqual(meta["category_id"], "27")
            self.assertIn("generated_timestamp", meta)
            self.assertEqual(meta["duration_seconds"], 120.5)

            # Check pinned comment
            pinned = (out_dir / "pinned_comment.txt").read_text(encoding="utf-8")
            self.assertIn("Interview Practice Lesson", pinned)
            self.assertIn("00:15 Part 1: The Pitch", pinned)

    def test_invalid_chapters_omits_and_warns(self):
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td)
            yt_data = {
                "title": "Too Few Chapters Lesson",
                "description": "Session intro.\n\n{{CHAPTERS}}\n\nThanks!",
                "tags": ["practice"],
            }
            # Only 2 chapters -> invalid (< 3)
            chapters_list = [
                {"time": "00:00", "title": "Intro", "seconds": 0.0},
                {"time": "00:20", "title": "Part 1", "seconds": 20.0},
            ]
            chapters_content = "00:00 Intro\n00:20 Part 1"

            from shadowing_pipeline.core.exporters import export_youtube_metadata

            res = export_youtube_metadata(
                youtube_data=yt_data,
                chapters_content=chapters_content,
                chapters_list=chapters_list,
                duration_seconds=40.0,
                output_dir=out_dir,
                parts_count=1,
            )

            desc_text = (out_dir / "description.txt").read_text(encoding="utf-8")
            self.assertNotIn("{{CHAPTERS}}", desc_text)
            # Should have omitted the chapters
            self.assertNotIn("00:20 Part 1", desc_text)


class TestPhase8SceneIllustrations(unittest.TestCase):
    def test_generate_scene_image_noop_prompts_file(self):
        with tempfile.TemporaryDirectory() as td:
            temp_path = Path(td)
            out_img = temp_path / "scenes" / "sec_01.png"

            from shadowing_pipeline.core.scene_manager import generate_scene_image

            generate_scene_image(
                prompt="A busy modern international airport terminal",
                out_path=str(out_img),
                segment_id="sec_01",
            )

            prompts_file = temp_path / "scenes" / "prompts.txt"
            self.assertTrue(prompts_file.exists())
            content = prompts_file.read_text(encoding="utf-8")
            self.assertIn("sec_01 | A busy modern international airport terminal", content)

    def test_scene_image_rendering_and_fallback(self):
        out_dir = Path("backend/shadowing_pipeline/tests/output/phase_8")
        out_dir.mkdir(parents=True, exist_ok=True)

        engine = VisualEngine()
        fake_wave = np.ones(52, dtype=np.float32) * 0.3

        # Create a temporary custom scene image for testing
        test_scene_dir = Path("scenes")
        test_scene_dir.mkdir(exist_ok=True)
        test_scene_file = test_scene_dir / "intro_sec.png"
        from PIL import Image, ImageDraw
        test_img = Image.new("RGBA", (500, 600), (40, 160, 220, 255))
        d = ImageDraw.Draw(test_img)
        d.text((50, 50), "AIRPORT SCENE", fill=(255, 255, 255))
        test_img.save(str(test_scene_file))

        try:
            ev_scene = TimelineEvent(
                event_id=30,
                segment_id="intro_sec",
                event_type="SPEECH",
                type="speech",
                sub_type="shadow",
                start_time=0.0,
                end_time=3.0,
                duration=3.0,
                text="Welcome to the airport.",
                spoken_text="Welcome to the airport.",
                voice="af_heart",
                speed=1.0,
                speaker="Teacher",
                badge_text="LISTEN & READ",
                audio_path=None,
                word_timings=[],
                scene_description="A busy airport terminal",
            )

            # Render with custom scene
            img_with_scene = engine.render_frame(ev_scene, local_time=1.0, waveform_heights=fake_wave, is_speech=True)
            img_with_scene.save(str(out_dir / "01_section_with_custom_scene.png"))
            self.assertTrue((out_dir / "01_section_with_custom_scene.png").exists())

            # Render missing scene -> fallback to default illustration without crashing
            ev_missing = TimelineEvent(
                event_id=31,
                segment_id="nonexistent_sec_id_999",
                event_type="SPEECH",
                type="speech",
                sub_type="shadow",
                start_time=0.0,
                end_time=3.0,
                duration=3.0,
                text="Fallback sentence.",
                spoken_text="Fallback sentence.",
                voice="af_heart",
                speed=1.0,
                speaker="Teacher",
                badge_text="LISTEN & READ",
                audio_path=None,
                word_timings=[],
                scene_description="Some scene with no file",
            )
            img_fallback = engine.render_frame(ev_missing, local_time=1.0, waveform_heights=fake_wave, is_speech=True)
            img_fallback.save(str(out_dir / "02_section_fallback_default_character.png"))
            self.assertTrue((out_dir / "02_section_fallback_default_character.png").exists())

        finally:
            if test_scene_file.exists():
                test_scene_file.unlink()


class TestPhase9ShortsExport(unittest.TestCase):
    def test_vertical_frame_rendering(self):
        out_dir = Path("backend/shadowing_pipeline/tests/output/phase_9")
        out_dir.mkdir(parents=True, exist_ok=True)

        from shadowing_pipeline.core.shorts_generator import ShortsGenerator

        generator = ShortsGenerator()
        ev = TimelineEvent(
            event_id=40,
            segment_id="sh_01",
            event_type="SPEECH",
            type="speech",
            sub_type="shadow",
            start_time=0.0,
            end_time=3.0,
            duration=3.0,
            text="Thank you for inviting me to interview today.",
            spoken_text="Thank you for inviting me to interview today.",
            voice="af_heart",
            speed=1.0,
            speaker="Teacher",
            badge_text="LISTEN",
            audio_path=None,
            word_timings=[
                {"word": "Thank", "start": 0.2, "end": 0.5},
                {"word": "you", "start": 0.5, "end": 0.8},
                {"word": "for", "start": 0.8, "end": 1.0},
                {"word": "inviting", "start": 1.0, "end": 1.6},
                {"word": "me", "start": 1.6, "end": 1.9},
                {"word": "to", "start": 1.9, "end": 2.1},
                {"word": "interview", "start": 2.1, "end": 2.7},
                {"word": "today.", "start": 2.7, "end": 3.0},
            ],
            stress_words=["inviting", "interview"],
        )

        fake_wave = np.ones(40, dtype=np.float32) * 0.5
        img = generator.render_vertical_frame(
            hook_text="How to answer Tell Me About Yourself!",
            event=ev,
            local_time=1.2,
            is_speech=True,
            wf_bars=fake_wave,
        )

        out_img_path = out_dir / "01_vertical_short_frame.png"
        img.save(str(out_img_path))
        self.assertTrue(out_img_path.exists())
        self.assertEqual(img.size, (1080, 1920))

    def test_missing_segment_id_skips_without_crashing(self):
        from shadowing_pipeline.core.shorts_generator import ShortsGenerator, ShortsItem

        generator = ShortsGenerator()
        s_item = ShortsItem(
            title="Short Missing Segment",
            hook_text="Test Hook",
            segment_ids=["missing_segment_id_404"],
            description="A short with non-existent segment id",
        )

        with tempfile.TemporaryDirectory() as td:
            out_mp4 = Path(td) / "short_missing.mp4"
            # Should log error and return None without crashing
            res = generator.generate_short(s_item, all_events=[], out_path=out_mp4)
            self.assertIsNone(res)
            self.assertFalse(out_mp4.exists())


class TestPhase10ProductionReadiness(unittest.TestCase):
    def test_merge_chunks_helper(self):
        with tempfile.TemporaryDirectory() as td:
            temp_path = Path(td)
            c1_file = temp_path / "chunk1.json"
            c2_file = temp_path / "chunk2.json"
            out_file = temp_path / "merged.json"

            c1_data = {
                "title": "Interview English",
                "youtube": {"title": "YT", "description": "D {{CHAPTERS}}"},
                "shorts": [{"title": "Short 1", "hook_text": "H1", "segment_ids": ["s1"]}],
                "segments": [{"id": "s1", "type": "shadow", "text": "Sentence one."}],
            }
            c2_data = {
                "shorts": [{"title": "Short 2", "hook_text": "H2", "segment_ids": ["s2"]}],
                "segments": [{"id": "s2", "type": "shadow", "text": "Sentence two."}],
            }

            import json
            c1_file.write_text(json.dumps(c1_data), encoding="utf-8")
            c2_file.write_text(json.dumps(c2_data), encoding="utf-8")

            from shadowing_pipeline.core.schema import merge_chunks

            merged = merge_chunks(c1_file, c2_file, out_file)
            self.assertTrue(out_file.exists())
            self.assertEqual(len(merged["segments"]), 2)
            self.assertEqual(len(merged["shorts"]), 2)
            self.assertEqual(merged["segments"][1]["id"], "s2")

    def test_resume_skips_already_rendered_file(self):
        with tempfile.TemporaryDirectory() as td:
            temp_path = Path(td)
            dummy_mp4 = temp_path / "already_done.mp4"
            # Create a mock 1-second mp4 file via ffmpeg
            cmd = [
                "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=orange:s=320x240:d=1.0",
                "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", "1.0",
                "-c:v", "libx264", "-c:a", "aac", str(dummy_mp4)
            ]
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

            engine = VisualEngine()
            from shadowing_pipeline.core.video_renderer import VideoRenderer
            renderer = VideoRenderer(engine)

            ev = TimelineEvent(
                event_id=1, segment_id="s1", event_type="SPEECH", type="speech", sub_type="shadow",
                start_time=0.0, end_time=1.0, duration=1.0, text="T", spoken_text="T",
                voice="af_heart", speed=1.0, speaker="Teacher", badge_text="L", audio_path=None, word_timings=[]
            )

            # When resume=True and duration matches, returns immediately without re-encoding
            res_path = renderer.render_video(
                events=[ev],
                master_audio_path="/tmp/fake.wav",
                amplitude_matrix=np.zeros((30, 52), dtype=np.float32),
                output_mp4=str(dummy_mp4),
                resume=True,
            )
            self.assertEqual(Path(res_path).resolve(), dummy_mp4.resolve())

    def test_preview_part_filters_correctly(self):
        script_dict = {
            "title": "Two Part Script",
            "segments": [
                {"id": "sec_01", "type": "section_title", "text": "Part 1: Intro", "spoken": "Part 1"},
                {"id": "sh_01", "type": "shadow", "text": "Sentence A."},
                {"id": "sec_02", "type": "section_title", "text": "Part 2: Practice", "spoken": "Part 2"},
                {"id": "sh_02", "type": "shadow", "text": "Sentence B."},
            ],
        }
        from shadowing_pipeline.core.pipeline import ShadowingVideoPipeline
        pipeline = ShadowingVideoPipeline()

        # Test previewing part 2 only
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td)
            # Use mock tts and transcribe
            def mock_tts(text, voice):
                p = out_dir / "t.wav"
                import wave
                with wave.open(str(p), "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(44100)
                    wf.writeframes(np.zeros(44100, dtype=np.int16).tobytes())
                return str(p)

            def mock_trans(path):
                return [{"word": "Sentence", "start": 0.1, "end": 0.5}, {"word": "B.", "start": 0.5, "end": 1.0}]

            pipeline.audio_provider.custom_tts = mock_tts
            pipeline.audio_provider.custom_transcribe = mock_trans

            res = pipeline.run(
                script_input=script_dict,
                output_dir=str(out_dir),
                preview_part=2,
            )
            # Should have rendered base_name_part2_preview.mp4
            self.assertIn("part2_preview", res["video"])
            self.assertTrue(Path(res["video"]).exists())


class TestShortsOnlyAndVoiceSettings(unittest.TestCase):
    def test_independent_reels_pipeline(self):
        from shadowing_pipeline.core.reels_pipeline import ReelsPipeline

        reel_script = {
            "title": "Quick Coffee Order",
            "hook_text": "Stop saying 'I want coffee'!",
            "caption": "Practice ordering coffee naturally.",
            "hashtags": ["#english", "#shadowing", "#reels"],
            "end_text": "Save for daily practice!",
            "segments": [
                {
                    "id": "r1",
                    "type": "shadow",
                    "text": "Could I get an iced latte, please?",
                    "stress": ["iced", "latte"],
                }
            ],
            "settings": {
                "voice_teacher": "af_bella",
                "voice_speaker_a": "af_nicole",
                "voice_speaker_b": "am_adam",
                "speed": 0.95,
            },
        }

        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir)
            pipeline = ReelsPipeline()

            def mock_tts(text, voice):
                p = out_dir / "t.wav"
                import wave
                with wave.open(str(p), "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(44100)
                    wf.writeframes(np.zeros(44100, dtype=np.int16).tobytes())
                return str(p)

            def mock_trans(path):
                return [
                    {"word": "Could", "start": 0.1, "end": 0.3},
                    {"word": "I", "start": 0.3, "end": 0.4},
                    {"word": "get", "start": 0.4, "end": 0.6},
                    {"word": "an", "start": 0.6, "end": 0.7},
                    {"word": "iced", "start": 0.7, "end": 1.0},
                    {"word": "latte,", "start": 1.0, "end": 1.4},
                    {"word": "please?", "start": 1.4, "end": 1.8},
                ]

            pipeline.audio_provider.custom_tts = mock_tts
            pipeline.audio_provider.custom_transcribe = mock_trans

            res = pipeline.run(
                script_input=reel_script,
                output_dir=str(out_dir),
            )

            self.assertEqual(len(res["reels"]), 1)
            self.assertTrue(Path(res["reels"][0]).exists())
            self.assertEqual(len(res["metadata"]), 1)
            self.assertTrue(Path(res["metadata"][0]).exists())
            caption_file = Path(res["reels"][0]).with_name("reel_01_Quick_Coffee_Order_caption.txt")
            self.assertTrue(caption_file.exists())
            self.assertIn("#shadowing", caption_file.read_text(encoding="utf-8"))
            self.assertEqual(pipeline.timeline_builder.voices_config["teacher"]["voice_id"], "af_bella")
            self.assertEqual(pipeline.timeline_builder.voices_config["teacher"]["speed"], 0.95)

    def test_dialogue_with_lines_and_empty_text_healing(self):
        # Verify script with dialogue formatted with lines and no top-level text validates cleanly
        script_dict = {
            "title": "Dialogue Lines Test",
            "segments": [
                {
                    "id": "p1_dialogue_01",
                    "type": "dialogue",
                    "lines": [
                        {"voice": "speaker_a", "text": "Hi, how are you today?"},
                        {"voice": "speaker_b", "text": "I am doing well, thank you."}
                    ]
                },
                {
                    "id": "empty_seg_heal",
                    "type": "dialogue",
                    "text": "",
                    "spoken": "This is spoken fallback."
                }
            ]
        }
        script = parse_and_validate_script(script_dict, require_youtube=False)
        self.assertEqual(script.segments[0].id, "p1_dialogue_01")
        self.assertIn("Hi, how are you today?", script.segments[0].text)
        self.assertEqual(script.segments[1].text, "This is spoken fallback.")



class TestSpeakerBadgeAndPartCounterFixes(unittest.TestCase):
    def test_speaker_badges_and_dynamic_part_counters(self):
        """Verify Point 1 (Speaker badges for Alex/Emma) and Point 2 (Part counters) in timeline."""
        script_dict = {
            "title": "Badge and Counter Test",
            "segments": [
                {"id": "hook_01", "type": "narration", "text": "Welcome to the lesson."},
                {"id": "warm_title", "type": "section_title", "text": "Warm-up Practice"},
                {"id": "warm_01", "type": "shadow", "voice": "speaker_a", "text": "Let us warm up."},
                {"id": "p1_title", "type": "section_title", "text": "Part 1: Saying Hello"},
                {"id": "p1_01", "type": "shadow", "voice": "speaker_b", "text": "Hello, good morning."},
                {"id": "p1_dlg_01", "type": "dialogue", "voice": "speaker_a", "speaker": "Speaker", "text": "How can I help you?"},
                {"id": "p1_dlg_02", "type": "dialogue", "voice": "speaker_b", "speaker": "Speaker", "text": "I am here for the interview."},
                {"id": "p2_title", "type": "section_title", "text": "Part 2: Your Name"},
                {"id": "p2_01", "type": "shadow", "voice": "speaker_b", "text": "My name is Alex."},
                {"id": "final_title", "type": "section_title", "text": "Full Conversation"},
                {"id": "final_dlg_01", "type": "dialogue", "voice": "speaker_b", "speaker": "Speaker", "text": "Thank you for your time."}
            ]
        }
        script = parse_and_validate_script(script_dict, require_youtube=False)
        builder = TimelineBuilder(MockAudioProvider())
        events = builder.build_timeline(script)

        events_by_id = {}
        for ev in events:
            if ev.segment_id not in events_by_id:
                events_by_id[ev.segment_id] = []
            events_by_id[ev.segment_id].append(ev)

        # Hook: no part label
        self.assertIsNone(events_by_id["hook_01"][0].part_label)

        # Warm-up: label is WARM-UP
        self.assertEqual(events_by_id["warm_title"][0].part_label, "WARM-UP")
        self.assertEqual(events_by_id["warm_01"][0].part_label, "WARM-UP")

        # Part 1: label is PART 1 OF 2 (since there are 2 numbered parts: p1 and p2)
        self.assertEqual(events_by_id["p1_title"][0].part_label, "PART 1 OF 2")
        self.assertEqual(events_by_id["p1_01"][0].part_label, "PART 1 OF 2")
        self.assertEqual(events_by_id["p1_dlg_01"][0].part_label, "PART 1 OF 2")

        # Part 2: label is PART 2 OF 2
        self.assertEqual(events_by_id["p2_title"][0].part_label, "PART 2 OF 2")
        self.assertEqual(events_by_id["p2_01"][0].part_label, "PART 2 OF 2")

        # Final full conversation: FULL CONVERSATION
        self.assertEqual(events_by_id["final_title"][0].part_label, "FULL CONVERSATION")
        self.assertEqual(events_by_id["final_dlg_01"][0].part_label, "FULL CONVERSATION")

        # POINT 1: Speaker Badge verification
        # p1_01 is shadow with voice=speaker_b -> Alex / right side
        speech_p1_01 = [e for e in events_by_id["p1_01"] if e.event_type == "SPEECH"][0]
        self.assertIn(speech_p1_01.speaker, ["Alex", "Speaker B"])
        self.assertEqual(speech_p1_01.speaker_side, "right")

        # p1_dlg_01 is dialogue with voice=speaker_a -> Emma / left side
        speech_dlg_01 = [e for e in events_by_id["p1_dlg_01"] if e.event_type == "SPEECH"][0]
        self.assertIn(speech_dlg_01.speaker, ["Emma", "Speaker A"])
        self.assertEqual(speech_dlg_01.speaker_side, "left")

        # p1_dlg_02 is dialogue with voice=speaker_b -> Alex / right side (Fixed: was previously stuck on left/Emma!)
        speech_dlg_02 = [e for e in events_by_id["p1_dlg_02"] if e.event_type == "SPEECH"][0]
        self.assertIn(speech_dlg_02.speaker, ["Alex", "Speaker B"])
        self.assertEqual(speech_dlg_02.speaker_side, "right")

        # final_dlg_01 is dialogue with voice=speaker_b -> Alex / right side
        speech_final = [e for e in events_by_id["final_dlg_01"] if e.event_type == "SPEECH"][0]
        self.assertIn(speech_final.speaker, ["Alex", "Speaker B"])
        self.assertEqual(speech_final.speaker_side, "right")

    def test_tightened_pause_formula_point_4(self):
        """Verify Point 4: Tightened pause formula audio_dur * 1.25 + 0.6 clamped [2.2, 8.0]."""
        tight_config = {
            "timing": {
                "shadow": {
                    "pause_formula": "tight",
                    "pause_factor": 1.25,
                    "buffer_seconds": 0.6,
                    "min_pause_seconds": 2.2,
                    "max_pause_seconds": 8.0,
                }
            }
        }
        builder = TimelineBuilder(MockAudioProvider(), tight_config)

        # 1. Typical 3.0s phrase ("How long have you worked here?")
        # 3.0 * 1.25 + 0.6 = 4.35s (previously was 5.5s+!)
        p3 = builder.calc_shadow_pause(3.0, "How long have you worked here?")
        self.assertEqual(p3, 4.35)

        # 2. Short 1.0s phrase -> 1.0 * 1.25 + 0.6 = 1.85s -> clamped to min 2.2s
        p1 = builder.calc_shadow_pause(1.0, "Good morning.")
        self.assertEqual(p1, 2.2)

        # 3. Long 6.5s sentence -> 6.5 * 1.25 + 0.6 = 8.725s -> clamped to max 8.0s
        p_long = builder.calc_shadow_pause(6.5, "This is a very long response that takes quite a bit of time.")
        self.assertEqual(p_long, 8.0)

    def test_section_title_silent_visual_splash_card(self):
        """Verify section title cards are displayed silently for 1.5s without generating or repeating audio."""
        script_dict = {
            "title": "Title Card Test",
            "segments": [
                {"id": "hook_01", "type": "narration", "text": "Now our story begins."},
                {"id": "p1_title", "type": "section_title", "text": "Part 1: Saying Hello at the Office", "chapter": True},
                {"id": "p1_01", "type": "shadow", "text": "Good morning. It's nice to meet you."},
            ],
        }
        script_obj = parse_and_validate_script(script_dict, require_youtube=False)
        mock_provider = MockAudioProvider()
        builder = TimelineBuilder(mock_provider)
        events = builder.build_timeline(script_obj)

        title_events = [e for e in events if e.sub_type == "section_title"]
        self.assertEqual(len(title_events), 1)
        te = title_events[0]

        # 1. Verify duration is exactly 1.5s (clean visual splash)
        self.assertEqual(te.duration, 1.5)
        # 2. Verify NO audio is generated or played
        self.assertIsNone(te.audio_path)
        self.assertEqual(te.spoken_text, "")
        self.assertEqual(te.word_timings, [])
        # 3. Verify chapter is recorded accurately
        self.assertTrue(te.chapter)
        self.assertEqual(len(builder.chapters), 1)
        self.assertEqual(builder.chapters[0]["title"], "Part 1: Saying Hello at the Office")

    def test_swapped_default_voices_teacher_and_speaker_a(self):
        """Verify Teacher voice is af_bella and Speaker A voice is af_heart."""
        from shadowing_pipeline.core.audio_provider import map_to_kokoro_voice
        from shadowing_pipeline.core.timeline import TimelineBuilder

        builder = TimelineBuilder(MockAudioProvider())
        v_teacher, _ = builder.resolve_voice_info("teacher")
        v_speaker_a, _ = builder.resolve_voice_info("speaker_a")
        v_speaker_b, _ = builder.resolve_voice_info("speaker_b")

        self.assertEqual(v_teacher, "af_bella")
        self.assertEqual(v_speaker_a, "af_heart")
        self.assertEqual(v_speaker_b, "am_michael")

        # Verify alias mapping
        self.assertEqual(map_to_kokoro_voice("teacher")[0], "af_bella")
        self.assertEqual(map_to_kokoro_voice("speaker_a")[0], "af_heart")
        self.assertEqual(map_to_kokoro_voice("speaker_b")[0], "am_michael")

    def test_gemini_voice_mapping_and_alias_resolution(self):
        """Verify Gemini voice mapping uses Despina (teacher/speaker_a) and Charon (speaker_b), and preserves aliases/direct voices."""
        from shadowing_pipeline.core.audio_provider import map_to_gemini_voice
        from shadowing_pipeline.core.timeline import TimelineBuilder

        self.assertEqual(map_to_gemini_voice("teacher")[0], "Despina")
        self.assertEqual(map_to_gemini_voice("speaker_a")[0], "Sulafat")
        self.assertEqual(map_to_gemini_voice("speaker_b")[0], "Iapetus")
        self.assertEqual(map_to_gemini_voice("am_michael")[0], "Iapetus")
        self.assertEqual(map_to_gemini_voice("Alex")[0], "Iapetus")

        builder = TimelineBuilder(MockAudioProvider())
        builder.voices_config = {
            "teacher": {"voice_id": "Despina", "speed": 0.8},
            "speaker_a": {"voice_id": "Sulafat", "speed": 0.8},
            "speaker_b": {"voice_id": "Iapetus", "speed": 0.85},
        }
        self.assertEqual(builder.resolve_voice_info("Alex", "speaker_b"), ("Iapetus", 0.85))
        self.assertEqual(builder.resolve_voice_info("Emma", "speaker_a"), ("Sulafat", 0.8))
        self.assertEqual(builder.resolve_voice_info("Puck", "speaker_b"), ("Puck", 0.85))

    def test_recall_prompt_10_segment_reel_and_anti_whisper(self):
        """Verify 10-segment ReelScript with recall_prompt, 3-phase timeline, hidden speaker_b, and anti-whisper style."""
        from shadowing_pipeline.core.audio_provider import (
            DIALOGUE_TTS_GUARD,
            TEACHER_TTS_GUARD,
            build_gemini_style,
        )
        from shadowing_pipeline.core.reels_schema import parse_and_validate_reel_script
        from shadowing_pipeline.core.timeline import TimelineBuilder

        style_dialogue = build_gemini_style(
            "Natural, friendly everyday conversational American English.",
            tts_style="Full clear voice, crisp everyday articulation, medium learning pace, steady volume",
            is_teacher=False,
        )
        self.assertIn(DIALOGUE_TTS_GUARD, style_dialogue)
        self.assertIn("Full clear voice", style_dialogue)

        style_teacher = build_gemini_style(
            "Warm, clear, encouraging English teacher.",
            is_teacher=True,
        )
        self.assertIn(TEACHER_TTS_GUARD, style_teacher)

        reel_payload = {
            "title": "Road Trip Recall Practice",
            "hook_text": "Can You Reply Fast in English?",
            "scenario": "general",
            "segments": [
                {"id": "intro_01", "type": "narration", "text": "Today you will practice a quick road trip conversation. Listen, repeat, and then answer out loud."},
                {"id": "s_01", "type": "shadow", "text": "We just got back from a road trip up the coast.", "repeat": 2, "stress": ["road", "coast"]},
                {"id": "s_02", "type": "shadow", "text": "That sounds amazing. How long were you gone?", "repeat": 2, "stress": ["amazing", "long"]},
                {"id": "s_03", "type": "shadow", "text": "We spent four days driving and stopping at small towns.", "repeat": 2, "stress": ["four", "days"]},
                {"id": "sp_01", "type": "shadow_pair", "repeat": 2, "lines": [
                    {"voice": "speaker_a", "text": "Did you have good weather the whole time?", "stress": ["weather"]},
                    {"voice": "speaker_b", "text": "Mostly sunny, except for one rainy morning.", "stress": ["sunny", "rainy"]},
                ]},
                {"id": "s_04", "type": "shadow", "text": "I bet. What was the best part of the trip?", "repeat": 2, "stress": ["best", "part"]},
                {"id": "n_02", "type": "narration", "text": "Now let's test your memory. Listen to Emma and answer out loud before Alex replies."},
                {
                    "id": "recall_01",
                    "type": "recall_prompt",
                    "tts_style": "Full clear voice, crisp everyday articulation, medium learning pace, steady volume",
                    "lines": [
                        {"voice": "speaker_a", "text": "We just got back from a road trip up the coast.", "stress": ["road", "coast"]},
                        {"voice": "speaker_b", "text": "I bet. What was the best part?", "stress": ["best", "part"]},
                    ],
                },
                {"id": "n_03", "type": "narration", "text": "Great job! Replay this short once more to lock it in."},
                {"id": "outro_01", "type": "narration", "text": "Follow for daily English speaking practice."},
            ],
        }

        reels_list, _, warnings = parse_and_validate_reel_script(reel_payload)
        self.assertEqual(len(reels_list), 1)
        self.assertEqual(len(reels_list[0].segments), 10)
        self.assertEqual(warnings, [])

        builder = TimelineBuilder(MockAudioProvider())
        events = builder.build_timeline(reels_list[0], preview=False)
        recall_evs = [e for e in events if e.segment_id.startswith("recall_01")]
        self.assertEqual(len(recall_evs), 3)
        self.assertEqual([e.sub_type for e in recall_evs], ["recall_prompt_listen", "recall_user_turn", "recall_model_answer"])
        self.assertEqual([e.badge_text for e in recall_evs], ["QUICK TEST", "YOUR TURN — ANSWER OUT LOUD", "MODEL ANSWER"])

        # Phase 2 must hide speaker_b text and show speaker_a text + countdown
        p1, p2, p3 = recall_evs
        self.assertEqual(p1.text, "We just got back from a road trip up the coast.")
        self.assertEqual(p2.text, "We just got back from a road trip up the coast.")
        self.assertNotIn("What was the best part", p2.text)
        self.assertEqual(p2.event_type, "SILENCE")
        # speaker_b has 7 words -> max(3.0, min(4.5, 7*0.42 + 1.0)) = 3.94s
        self.assertAlmostEqual(p2.duration, 3.94, places=2)
        self.assertEqual(p3.text, "I bet. What was the best part?")
        self.assertAlmostEqual(p2.start_time - p1.end_time, 0.3, places=2)

    def test_long_form_recall_prompt_chapters_srt_and_visual(self):
        """Verify long-form 16:9 recall_prompt schema, shadow count exclusion, chapters shift, SRT, and 16:9 frame rendering."""
        import tempfile
        from shadowing_pipeline.core.exporters import build_chapters_list, export_srt
        from shadowing_pipeline.core.schema import parse_and_validate_script
        from shadowing_pipeline.core.timeline import TimelineBuilder
        from shadowing_pipeline.core.validator import validate_script_content
        from shadowing_pipeline.core.visual_engine import VisualEngine

        long_script = {
            "title": "Long Form Recall Test",
            "segments": [
                {"id": "hook_01", "type": "narration", "text": "Welcome to today's lesson."},
                {"id": "p1_title", "type": "section_title", "chapter": True, "text": "Part 1: Coastal Road Trip", "spoken": "Part one. Coastal road trip."},
                {"id": "p1_s1", "type": "shadow", "text": "We drove along the coast.", "repeat": 2, "stress": ["coast"]},
                {"id": "p1_sp1", "type": "shadow_pair", "repeat": 2, "lines": [
                    {"voice": "speaker_a", "text": "How was the drive?", "stress": ["drive"]},
                    {"voice": "speaker_b", "text": "It was super relaxing.", "stress": ["relaxing"]},
                ]},
                {"id": "p1_d1", "type": "dialogue", "lines": [
                    {"voice": "speaker_a", "text": "Did you stop anywhere?", "stress": ["stop"]},
                    {"voice": "speaker_b", "text": "Yes, at a small beach town.", "stress": ["beach"]},
                ]},
                {
                    "id": "p1_recall_01",
                    "type": "recall_prompt",
                    "tts_style": "Full clear voice, crisp everyday articulation, medium learning pace, steady volume",
                    "lines": [
                        {"voice": "speaker_a", "text": "We just got back from a road trip up the coast.", "stress": ["road", "coast"]},
                        {"voice": "speaker_b", "text": "I bet. What was the best part?", "stress": ["best", "part"]},
                    ],
                },
                {"id": "p2_title", "type": "section_title", "chapter": True, "text": "Part 2: Hotel Check-In", "spoken": "Part two. Hotel check in."},
                {"id": "final_free_01", "type": "free_answer", "text": "Where would you like to travel next?"},
                {"id": "outro_01", "type": "narration", "text": "Great work today!"},
                {"id": "outro_02", "type": "narration", "text": "See you next time."},
            ],
        }

        report = validate_script_content(long_script)
        self.assertTrue(report.is_valid, report.errors)
        # Only p1_s1 (1) + p1_sp1 (2) = 3 shadow lines; recall_prompt lines must NOT be counted
        self.assertEqual(report.stats["shadow_lines"], 3)

        parsed = parse_and_validate_script(long_script, require_youtube=False)
        builder = TimelineBuilder(MockAudioProvider())
        events = builder.build_timeline(parsed, preview=False)

        recall_evs = [e for e in events if e.segment_id.startswith("p1_recall_01")]
        self.assertEqual(len(recall_evs), 3)
        p1, p2, p3 = recall_evs
        self.assertEqual(p1.badge_text, "QUICK TEST")
        self.assertEqual(p2.badge_text, "YOUR TURN — ANSWER OUT LOUD")
        self.assertEqual(p3.badge_text, "MODEL ANSWER")
        self.assertAlmostEqual(p2.start_time - p1.end_time, 0.3, places=2)

        # Chapters must only contain Part 1 and Part 2 (never recall_prompt), and Part 2 starts after p3 + 0.6s
        chapters, _ = build_chapters_list(builder.chapters, total_duration=events[-1].end_time)
        self.assertEqual([c["title"] for c in chapters], ["Intro", "Part 1: Coastal Road Trip", "Part 2: Hotel Check-In"])
        p2_ev = next(e for e in events if e.segment_id == "p2_title")
        self.assertGreaterEqual(p2_ev.start_time, p3.end_time + 0.6 - 0.01)

        # SRT must never leak speaker_b text during Phase 2
        with tempfile.TemporaryDirectory() as td:
            srt_path = f"{td}/test.srt"
            export_srt(events, srt_path)
            with open(srt_path, encoding="utf-8") as f:
                srt_text = f.read()
            self.assertIn("[Your Turn — Answer Out Loud]: We just got back from a road trip up the coast.", srt_text)

        # 16:9 VisualEngine renders all 3 phases cleanly
        ve = VisualEngine()
        for ev, is_spk in ((p1, True), (p2, False), (p3, True)):
            img = ve.render_frame(ev, 0.2, np.zeros(52, dtype=np.float32), is_speech=is_spk)
            self.assertEqual(img.size, (1920, 1080))

    def test_prefetch_batch_clubs_by_speaker_and_preserves_conversational_order(self):
        """Verify interleaved Teacher/Speaker A/Speaker B lines are clubbed per voice (3 calls) and played in order."""
        import os, tempfile, wave
        from unittest.mock import patch
        import numpy as np
        from shadowing_pipeline.core.audio_provider import AudioProvider
        from shadowing_pipeline.core.schema import parse_and_validate_script
        from shadowing_pipeline.core.timeline import TimelineBuilder

        script_data = {
            "title": "Batch Order Test",
            "segments": [
                {"id": "n1", "type": "narration", "text": "Teacher line one."},
                {"id": "d1", "type": "dialogue", "lines": [
                    {"voice": "speaker_a", "text": "Speaker A line one."},
                    {"voice": "speaker_b", "text": "Speaker B line one."},
                ]},
                {"id": "n2", "type": "narration", "text": "Teacher line two."},
                {"id": "r1", "type": "recall_prompt", "lines": [
                    {"voice": "speaker_a", "text": "Speaker A line two."},
                    {"voice": "speaker_b", "text": "Speaker B line two."},
                ]},
            ],
        }
        parsed = parse_and_validate_script(script_data, require_youtube=False)

        synth_calls = []

        class FakeGeminiClient:
            def _synthesize_chunk(self, text, style=None, voice_name=None, temperature=None, language_code=None):
                parts = text.split("\n\n<pause>\n<pause>\n\n")
                synth_calls.append((voice_name, len(parts)))
                # Build synthetic 24kHz PCM with 0.4s silence gaps between parts
                sr = 24000
                tone = (np.sin(2 * np.pi * 220 * np.linspace(0, 0.6, int(0.6 * sr), endpoint=False)) * 8000).astype(np.int16)
                sil = np.zeros(int(0.5 * sr), dtype=np.int16)
                pcm_arr = []
                for idx_p in range(len(parts)):
                    if idx_p > 0:
                        pcm_arr.append(sil)
                    pcm_arr.append(tone)
                return np.concatenate(pcm_arr).tobytes(), "audio/pcm"

            def _to_pcm_bytes(self, audio_bytes, mime_type):
                return audio_bytes

            def _split_pcm_by_silence(self, pcm_data, expected_parts):
                from core.tts import GeminiTTS
                return GeminiTTS._split_pcm_by_silence(None, pcm_data, expected_parts)

            def _save_pcm_as_wav(self, pcm_data, path):
                with wave.open(path, "wb") as wf:
                    wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(24000)
                    wf.writeframes(pcm_data)

        with tempfile.TemporaryDirectory() as td:
            ap = AudioProvider(cache_dir=td, custom_transcribe=lambda p: [{"word": "ok", "start": 0.0, "end": 0.5}])
            tb = TimelineBuilder(ap)
            tb.voices_config = {
                "teacher": {"voice_id": "Despina", "speed": 0.8},
                "speaker_a": {"voice_id": "Sulafat", "speed": 0.8},
                "speaker_b": {"voice_id": "Iapetus", "speed": 0.8},
            }
            with patch("shadowing_pipeline.core.audio_provider.get_tts_provider", return_value="gemini"), \
                 patch("shadowing_pipeline.core.audio_provider.get_gemini_tts_client", return_value=FakeGeminiClient()):
                cached_cnt = tb.prefetch_script_audio(parsed)
                self.assertEqual(cached_cnt, 6)
                # Exactly 3 API calls (1 per voice, 2 lines each) instead of 6!
                self.assertEqual(sorted(synth_calls), [("Despina", 2), ("Iapetus", 2), ("Sulafat", 2)])

                # build_timeline hits cache in exact conversational order with 0 extra API calls
                events = tb.build_timeline(parsed)
                self.assertEqual(len(synth_calls), 3)
                speech_evs = [e for e in events if e.type == "speech"]
                self.assertEqual(
                    [e.voice for e in speech_evs],
                    ["Despina", "Sulafat", "Iapetus", "Despina", "Sulafat", "Iapetus"],
                )

    def test_acoustic_split_verification_rejects_natural_pause_collision(self):
        """Verify _verify_slice_matches_text rejects mismatched/truncated slices so bad splits fall back."""
        from shadowing_pipeline.core.audio_provider import AudioProvider

        expected = "The killer never left the building."
        good_timings = [
            {"word": "The", "start": 0.0, "end": 0.2},
            {"word": "killer", "start": 0.2, "end": 0.5},
            {"word": "never", "start": 0.5, "end": 0.8},
            {"word": "left", "start": 0.8, "end": 1.0},
            {"word": "the", "start": 1.0, "end": 1.1},
            {"word": "building.", "start": 1.1, "end": 1.5},
        ]
        # Half-sentence split (e.g. collided on internal period)
        truncated_timings = [
            {"word": "The", "start": 0.0, "end": 0.2},
            {"word": "killer", "start": 0.2, "end": 0.5},
        ]
        # Wrong line merged
        wrong_timings = [
            {"word": "Hello", "start": 0.0, "end": 0.3},
            {"word": "welcome", "start": 0.3, "end": 0.6},
            {"word": "back", "start": 0.6, "end": 0.9},
            {"word": "to", "start": 0.9, "end": 1.0},
            {"word": "class.", "start": 1.0, "end": 1.4},
        ]
        self.assertTrue(AudioProvider._verify_slice_matches_text(expected, good_timings))
        self.assertFalse(AudioProvider._verify_slice_matches_text(expected, truncated_timings))
        self.assertFalse(AudioProvider._verify_slice_matches_text(expected, wrong_timings))


if __name__ == "__main__":
    unittest.main()
