"""Timeline Builder for English Shadowing Pipeline.

Flattens validated script segments into an exact timeline of SPEECH and SILENCE events
implementing the complete Segment Behavior Specification:
- shadow (N repeats, calculated pause, speed factor schedules)
- shadow_pair (multi-line exchange repeated as a block)
- narration (single speech event, caption chunking for >25 words, narration gap)
- section_title (spoken override, chapter recording for chapters.txt, section gap)
- dialogue (single speech event, conversational gap)
- free_answer (single speech event, long calculated pause)

All settings, timing formulas, voice mappings, and pronunciation rules come from config.json.
"""

import json
import logging
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from shadowing_pipeline.core.audio_provider import AudioProvider
from shadowing_pipeline.core.schema import (
    DialogueSegment,
    FreeAnswerSegment,
    NarrationSegment,
    RecallPromptSegment,
    SectionTitleSegment,
    ShadowPairSegment,
    ShadowScript,
    ShadowSegment,
)
from shadowing_pipeline.core.word_aligner import align_script_words

logger = logging.getLogger(__name__)

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "config.json"


def load_pipeline_config(config_path: Optional[str] = None) -> Dict[str, Any]:
    """Loads configuration dictionary with fallback defaults."""
    path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"Failed to read config from {path}: {e}")

    # Fallback default configuration
    return {
        "timing": {
            "default_repeat": 2,
            "repeat_speed_factors": [1.0, 0.92],
            "narration_gap_seconds": 0.4,
            "section_gap_seconds": 0.8,
            "shadow": {
                "pause_factor": 1.2,
                "min_pause_seconds": 2.0,
                "max_pause_seconds": 12.0,
            },
            "free_answer": {
                "pause_factor": 1.6,
                "min_pause_seconds": 4.0,
                "max_pause_seconds": 15.0,
            },
        },
        "voices": {
            "teacher": {"voice_id": "af_heart", "speed": 0.92, "lang_code": "a"},
            "speaker_a": {"voice_id": "af_heart", "speed": 0.92, "lang_code": "a"},
            "speaker_b": {"voice_id": "am_michael", "speed": 0.8, "lang_code": "a"},
        },
        "pronunciation": {
            "Wi-Fi": "why fye",
            "SIM": "sim",
        },
    }


def apply_pronunciation(text: str, pronunciation_dict: Dict[str, str]) -> str:
    """Replaces words in text sent to TTS using whole-word regex matching."""
    if not pronunciation_dict or not text:
        return text
    result = text
    for word, replacement in pronunciation_dict.items():
        pattern = re.compile(rf"\b{re.escape(word)}\b", re.IGNORECASE)
        result = pattern.sub(replacement, result)
    return result


@dataclass
class TimelineEvent:
    event_id: int
    segment_id: str
    event_type: str  # "SPEECH" | "SILENCE"
    type: str  # "speech" | "silence" (backward compatible)
    sub_type: str  # "narration", "section_title", "shadow", "shadow_silence", "dialogue", "free_answer", "free_answer_silence"
    start_time: float
    end_time: float
    duration: float
    text: str  # Displayed text
    spoken_text: str  # Text sent to TTS
    voice: str  # Role or voice id
    speed: float
    speaker: Optional[str]
    badge_text: str
    audio_path: Optional[str]
    word_timings: List[Dict[str, Any]]
    repeat_index: Optional[int] = None
    repeat_total: Optional[int] = None
    chapter: bool = False
    round_label: Optional[str] = None
    part_label: Optional[str] = None
    stress_words: Optional[List[str]] = None
    scene_description: Optional[str] = None
    speaker_side: Optional[str] = None
    pause_countdown_total: Optional[float] = None

    @property
    def start(self) -> float:
        return self.start_time

    @property
    def end(self) -> float:
        return self.end_time

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["start"] = self.start_time
        d["end"] = self.end_time
        return d


class TimelineBuilder:
    """Transforms validated scripts into chronological audio/video timeline events."""

    def __init__(
        self,
        audio_provider: AudioProvider,
        config: Optional[Dict[str, Any]] = None,
    ):
        self.audio_provider = audio_provider
        self.config = config or load_pipeline_config()

        # Extract timing parameters
        timing = self.config.get("timing", {})
        self.default_repeat = int(timing.get("default_repeat", 2))
        self.repeat_speed_factors = timing.get("repeat_speed_factors", [1.0, 0.92])
        self.narration_gap = float(timing.get("narration_gap_seconds", 0.4))
        self.section_gap = float(timing.get("section_gap_seconds", 0.8))
        self.section_title_duration = float(timing.get("section_title_duration", 1.5))

        self.shadow_timing = timing.get(
            "shadow",
            {"min_pause_seconds": 3.0, "buffer_short_range": [2.0, 3.0], "buffer_long_range": [3.0, 4.0]},
        )
        self.free_answer_timing = timing.get(
            "free_answer",
            {
                "free_answer_pause_seconds": 12.0,
                "pause_factor": 1.6,
                "min_pause_seconds": 4.0,
                "max_pause_seconds": 15.0,
            },
        )

        self.voices_config = self.config.get("voices", {})
        self.pronunciation_dict = self.config.get("pronunciation", {})

        # Track recorded chapters
        self.chapters: List[Dict[str, Any]] = []

    def resolve_voice_info(self, role: Optional[str], default_role: str = "teacher") -> Tuple[str, float]:
        """Resolves role, alias, or direct voice name into (voice_id, speed)."""
        raw = (role or "").strip()
        raw_l = raw.lower()
        alias_map = {
            "teacher": "teacher",
            "narrator": "teacher",
            "speaker_a": "speaker_a",
            "a": "speaker_a",
            "emma": "speaker_a",
            "female": "speaker_a",
            "woman": "speaker_a",
            "speaker_b": "speaker_b",
            "b": "speaker_b",
            "alex": "speaker_b",
            "male": "speaker_b",
            "man": "speaker_b",
        }
        target_role = alias_map.get(raw_l, raw if raw else default_role)

        if target_role in self.voices_config:
            cfg = self.voices_config[target_role]
            return cfg.get("voice_id", "af_bella"), float(cfg.get("speed", 0.92))

        # If caller passed an explicit voice name (e.g. "Charon", "Puck", "Aoede"),
        # preserve it and inherit speed from default_role instead of overwriting with teacher's voice.
        if raw:
            default_speed = float(self.voices_config.get(default_role, {}).get("speed", 0.92))
            return raw, default_speed

        if default_role in self.voices_config:
            cfg = self.voices_config[default_role]
            return cfg.get("voice_id", "af_bella"), float(cfg.get("speed", 0.92))

        if "teacher" in self.voices_config:
            cfg = self.voices_config["teacher"]
            return cfg.get("voice_id", target_role), float(cfg.get("speed", 0.92))

        return target_role, 0.92

    def _get_audio(
        self,
        spoken_text: str,
        voice: str,
        speed: float,
        tts_style: Optional[str] = None,
        is_teacher: bool = False,
    ) -> Tuple[str, List[Dict], float]:
        """Calls audio_provider.get_audio_and_transcription, passing tts_style/is_teacher when supported."""
        if tts_style or is_teacher:
            try:
                return self.audio_provider.get_audio_and_transcription(
                    spoken_text, voice=voice, speed=speed, tts_style=tts_style, is_teacher=is_teacher
                )
            except TypeError:
                pass
        return self.audio_provider.get_audio_and_transcription(
            spoken_text, voice=voice, speed=speed
        )

    def calc_shadow_pause(self, audio_dur: float, text: str = "") -> float:
        """Calculates learner response pause based on audio length.

        Rules:
        - Tightened formula (when pause_formula is 'tight' or buffer_seconds is specified):
          pause = min(max_pause, max(min_pause, audio_dur * pause_factor + buffer_seconds))
          Default: audio_dur * 1.25 + 0.6s, clamped to [2.2s, 8.0s].
        - Legacy fallback (when buffer_short_range is used without buffer_seconds):
          * Shorter sentence (<= 6 words): buffer_short_range (default 2.0 to 2.5s).
          * Medium sentence (7 to 14 words): 2.5 to 3.2s buffer.
          * Longer sentence (>= 15 words): buffer_long_range (default 3.2 to 4.0s).
          * Clamped to min_pause_seconds.
        """
        formula = str(self.shadow_timing.get("pause_formula", "")).lower()
        has_tight = formula == "tight" or "buffer_seconds" in self.shadow_timing or self.shadow_timing.get("tight_timing")

        if has_tight:
            factor = float(self.shadow_timing.get("pause_factor", self.shadow_timing.get("pause_multiplier", 1.25)))
            buf = float(self.shadow_timing.get("buffer_seconds", 0.6))
            min_p = float(self.shadow_timing.get("min_pause_seconds", 2.2))
            max_p = float(self.shadow_timing.get("max_pause_seconds", 8.0))
            raw_p = audio_dur * factor + buf
            return round(min(max_p, max(min_p, raw_p)), 3)

        words = text.strip().split() if text else []
        word_count = len(words)

        short_min, short_max = self.shadow_timing.get("buffer_short_range", [2.0, 3.0])
        long_min, long_max = self.shadow_timing.get("buffer_long_range", [3.0, 4.0])
        min_p = float(self.shadow_timing.get("min_pause_seconds", 3.0))

        if word_count <= 6:
            buffer = short_min + (word_count / 6.0) * (2.5 - short_min)
        elif word_count <= 14:
            buffer = 2.5 + ((word_count - 6) / 8.0) * 0.7
        else:
            buffer = min(long_max, 3.2 + ((word_count - 14) / 10.0) * (long_max - 3.2))

        total_pause = max(min_p, round(audio_dur + buffer, 3))
        return total_pause

    def calc_free_answer_pause(self, audio_dur: float) -> float:
        """Calculates learner response pause for free answer segments."""
        fixed_fa = self.free_answer_timing.get("free_answer_pause_seconds")
        if fixed_fa is not None:
            return float(fixed_fa)
        pf = float(self.free_answer_timing.get("pause_factor", 1.6))
        p_min = float(self.free_answer_timing.get("min_pause_seconds", 4.0))
        p_max = float(self.free_answer_timing.get("max_pause_seconds", 15.0))
        return round(min(max(audio_dur * pf, p_min), p_max), 3)

    def prefetch_script_audio(self, script: ShadowScript, preview: bool = False) -> int:
        """
        Pre-scans all segments in `script`, clubs uncached lines by speaker/voice/speed/style
        (e.g. all Teacher lines together, all Speaker A lines together, all Speaker B lines together),
        and populates `audio_provider` cache via `prefetch_batch` before `build_timeline` runs.
        """
        prefetch_fn = getattr(self.audio_provider, "prefetch_batch", None)
        if not callable(prefetch_fn):
            return 0

        segments = script.segments[:4] if preview else script.segments
        items: List[Dict[str, Any]] = []

        def _role_from_voice(v_str: str, fallback: str = "teacher") -> str:
            vl = (v_str or "").lower().strip()
            if "speaker_b" in vl or vl.endswith("_b") or vl == "b" or "alex" in vl:
                return "speaker_b"
            if "speaker_a" in vl or vl.endswith("_a") or vl == "a" or "emma" in vl:
                return "speaker_a"
            return fallback

        for seg in segments:
            seg_tts_style = getattr(seg, "tts_style", None)
            if isinstance(seg, NarrationSegment):
                v_id, spd = self.resolve_voice_info(seg.voice, "teacher")
                for chunk_text in self._split_narration_chunks(seg.text):
                    spoken_raw = (seg.spoken if len(chunk_text) == len(seg.text.strip()) else chunk_text) or chunk_text
                    items.append({
                        "text": apply_pronunciation(spoken_raw, self.pronunciation_dict),
                        "voice": v_id, "speed": spd, "tts_style": seg_tts_style, "is_teacher": True,
                    })
            elif isinstance(seg, ShadowSegment):
                rep = int(seg.repeat or self.default_repeat)
                role = _role_from_voice(str(seg.voice or ""), "teacher")
                v_id, base_spd = self.resolve_voice_info(seg.voice, role)
                spoken_raw = seg.spoken.strip() if seg.spoken else seg.text.strip()
                spoken_txt = apply_pronunciation(spoken_raw, self.pronunciation_dict)
                for r in range(1, rep + 1):
                    sf = float(self.repeat_speed_factors[(r - 1) % len(self.repeat_speed_factors)]) if self.repeat_speed_factors else 1.0
                    items.append({
                        "text": spoken_txt, "voice": v_id, "speed": round(base_spd * sf, 2),
                        "tts_style": seg_tts_style, "is_teacher": False,
                    })
            elif isinstance(seg, ShadowPairSegment):
                rep = int(seg.repeat or self.default_repeat)
                for l_idx, line in enumerate(seg.lines):
                    def_role = _role_from_voice(str(line.voice or ""), "speaker_b" if (l_idx % 2 != 0) else "speaker_a")
                    v_id, base_spd = self.resolve_voice_info(line.voice, def_role)
                    spoken_raw = line.spoken.strip() if line.spoken else line.text.strip()
                    spoken_txt = apply_pronunciation(spoken_raw, self.pronunciation_dict)
                    for r in range(1, rep + 1):
                        sf = float(self.repeat_speed_factors[(r - 1) % len(self.repeat_speed_factors)]) if self.repeat_speed_factors else 1.0
                        items.append({
                            "text": spoken_txt, "voice": v_id, "speed": round(base_spd * sf, 2),
                            "tts_style": seg_tts_style, "is_teacher": False,
                        })
            elif isinstance(seg, RecallPromptSegment):
                for idx_l, def_role in ((0, "speaker_a"), (1, "speaker_b")):
                    line = seg.lines[idx_l]
                    v_id, spd = self.resolve_voice_info(line.voice, def_role)
                    spoken_raw = line.spoken.strip() if line.spoken else line.text.strip()
                    items.append({
                        "text": apply_pronunciation(spoken_raw, self.pronunciation_dict),
                        "voice": v_id, "speed": spd, "tts_style": seg_tts_style, "is_teacher": False,
                    })
            elif isinstance(seg, DialogueSegment):
                if seg.lines:
                    for l_idx, line in enumerate(seg.lines):
                        def_role = _role_from_voice(str(line.voice or ""), "speaker_b" if (l_idx % 2 != 0) else "speaker_a")
                        v_id, spd = self.resolve_voice_info(line.voice, def_role)
                        spoken_raw = (line.spoken or line.text or "").strip()
                        items.append({
                            "text": apply_pronunciation(spoken_raw, self.pronunciation_dict),
                            "voice": v_id, "speed": spd, "tts_style": seg_tts_style, "is_teacher": False,
                        })
                else:
                    def_role = _role_from_voice(str(seg.voice or getattr(seg, "speaker", "") or ""), "speaker_a")
                    v_id, spd = self.resolve_voice_info(seg.voice, def_role)
                    spoken_raw = (seg.spoken or seg.text or "").strip()
                    items.append({
                        "text": apply_pronunciation(spoken_raw, self.pronunciation_dict),
                        "voice": v_id, "speed": spd, "tts_style": seg_tts_style, "is_teacher": False,
                    })
            elif isinstance(seg, FreeAnswerSegment):
                v_id, spd = self.resolve_voice_info(seg.voice, "teacher")
                spoken_raw = seg.spoken.strip() if seg.spoken else seg.text.strip()
                items.append({
                    "text": apply_pronunciation(spoken_raw, self.pronunciation_dict),
                    "voice": v_id, "speed": spd, "tts_style": seg_tts_style, "is_teacher": True,
                })

        return prefetch_fn(items)

    def _split_narration_chunks(self, text: str) -> List[str]:
        """Splits long narration text (>25 words) into 1-2 sentence caption chunks."""
        words = text.strip().split()
        if len(words) <= 25:
            return [text.strip()]

        raw_sentences = [s.strip() for s in re.split(r"(?<=[.?!])\s+", text.strip()) if s.strip()]
        if len(raw_sentences) <= 1:
            return [text.strip()]

        chunks = []
        curr: List[str] = []
        for s in raw_sentences:
            curr.append(s)
            curr_words = " ".join(curr).split()
            if len(curr_words) >= 14 or len(curr) >= 2:
                chunks.append(" ".join(curr))
                curr = []
        if curr:
            chunks.append(" ".join(curr))
        return chunks if chunks else [text.strip()]

    def build_timeline(
        self, script: ShadowScript, preview: bool = False
    ) -> List[TimelineEvent]:
        """Builds chronological timeline events for all segments."""
        events: List[TimelineEvent] = []
        self.chapters = []
        current_time = 0.0
        event_id = 0

        segments_to_process = script.segments[:5] if preview else script.segments
        
        # Determine total numbered parts in the script
        numbered_parts = set()
        for s in segments_to_process:
            s_type = getattr(s, "type", "")
            s_text = getattr(s, "text", "") or ""
            s_id = getattr(s, "id", "") or ""
            if s_type == "section_title":
                m = re.search(r"Part\s+(\d+)", s_text, re.IGNORECASE)
                if m:
                    numbered_parts.add(int(m.group(1)))
                else:
                    m2 = re.search(r"^p(\d+)", s_id, re.IGNORECASE)
                    if m2:
                        numbered_parts.add(int(m2.group(1)))
        total_numbered_parts = max(numbered_parts) if numbered_parts else 6

        active_part_label: Optional[str] = None
        active_scene: Optional[str] = None

        for seg_idx, segment in enumerate(segments_to_process):
            seg_id = getattr(segment, "id", None) or f"seg_{seg_idx:02d}"
            seg_type = getattr(segment, "type", "")
            seg_text = getattr(segment, "text", "") or ""

            # Dynamically update active_part_label based on segment id and section titles
            s_id_lower = seg_id.lower()
            s_text_lower = seg_text.lower()
            if s_id_lower.startswith("warm"):
                active_part_label = "WARM-UP"
            elif (m_pid := re.search(r"^p(\d+)", s_id_lower)):
                active_part_label = f"PART {m_pid.group(1)} OF {total_numbered_parts}"
            elif seg_type == "section_title":
                if "warm" in s_text_lower or "warm" in s_id_lower:
                    active_part_label = "WARM-UP"
                elif (m_title := re.search(r"Part\s+(\d+)", s_text_lower)):
                    active_part_label = f"PART {m_title.group(1)} OF {total_numbered_parts}"
                elif "full conversation" in s_text_lower or "final" in s_text_lower or "final" in s_id_lower:
                    active_part_label = "FULL CONVERSATION"
                elif "outro" in s_id_lower:
                    active_part_label = None
            elif s_id_lower.startswith("final"):
                active_part_label = "FULL CONVERSATION"
            elif s_id_lower.startswith("outro"):
                active_part_label = None
            elif s_id_lower.startswith(("hook", "welcome", "howto")):
                active_part_label = None

            part_lbl = active_part_label

            # -----------------------------------------------------------------
            # 1. NARRATION
            # -----------------------------------------------------------------
            if isinstance(segment, NarrationSegment):
                voice_id, base_speed = self.resolve_voice_info(segment.voice, "teacher")
                chunks = self._split_narration_chunks(segment.text)
                stress = getattr(segment, "stress", None)

                for chunk_idx, chunk_text in enumerate(chunks):
                    spoken_raw = (segment.spoken if len(chunks) == 1 else chunk_text) or chunk_text
                    spoken_text = apply_pronunciation(spoken_raw, self.pronunciation_dict)

                    audio_path, raw_timings, dur = self._get_audio(
                        spoken_text,
                        voice=voice_id,
                        speed=base_speed,
                        tts_style=getattr(segment, "tts_style", None),
                        is_teacher=True,
                    )
                    aligned_words = align_script_words(chunk_text, raw_timings, dur)

                    sub_id = f"{seg_id}_{chunk_idx+1}" if len(chunks) > 1 else seg_id
                    ev = TimelineEvent(
                        event_id=event_id,
                        segment_id=sub_id,
                        event_type="SPEECH",
                        type="speech",
                        sub_type="narration",
                        start_time=round(current_time, 3),
                        end_time=round(current_time + dur, 3),
                        duration=round(dur, 3),
                        text=chunk_text,
                        spoken_text=spoken_text,
                        voice=voice_id,
                        speed=base_speed,
                        speaker="Teacher",
                        badge_text="Listen",
                        audio_path=audio_path,
                        word_timings=aligned_words,
                        part_label=part_lbl,
                        stress_words=stress,
                        scene_description=active_scene,
                    )
                    events.append(ev)
                    current_time += dur
                    event_id += 1

                current_time += self.narration_gap

            # -----------------------------------------------------------------
            # 2. SECTION TITLE (Visual Title Splash Card, No Redundant TTS Audio)
            # -----------------------------------------------------------------
            elif isinstance(segment, SectionTitleSegment):
                active_scene = getattr(segment, "scene", None)
                display_text = segment.text.strip()

                is_chapter = getattr(segment, "chapter", False) or False
                if is_chapter:
                    self.chapters.append({
                        "start_time": round(current_time, 3),
                        "title": display_text,
                        "segment_id": seg_id,
                    })

                # Display title splash visually for 1.5s (or segment.duration) without repeating audio
                card_dur = float(getattr(segment, "duration", None) or self.section_title_duration)

                ev = TimelineEvent(
                    event_id=event_id,
                    segment_id=seg_id,
                    event_type="SECTION_TITLE",
                    type="speech",
                    sub_type="section_title",
                    start_time=round(current_time, 3),
                    end_time=round(current_time + card_dur, 3),
                    duration=round(card_dur, 3),
                    text=display_text,
                    spoken_text="",
                    voice="teacher",
                    speed=1.0,
                    speaker="Teacher",
                    badge_text="Section",
                    audio_path=None,
                    word_timings=[],
                    chapter=is_chapter,
                    part_label=part_lbl,
                    scene_description=active_scene,
                )
                events.append(ev)
                current_time += card_dur
                event_id += 1

            # -----------------------------------------------------------------
            # 3. SHADOW (Sentence repeats N times, silence after EACH time)
            # -----------------------------------------------------------------
            elif isinstance(segment, ShadowSegment):
                repeat_count = int(segment.repeat or self.default_repeat)
                v_raw = str(segment.voice or "").lower().strip()
                if "speaker_b" in v_raw or v_raw.endswith("_b") or v_raw == "b" or "alex" in v_raw:
                    role = "speaker_b"
                    spk_name = self.voices_config.get("speaker_b", {}).get("name", "Speaker B")
                    spk_side = "right"
                elif "speaker_a" in v_raw or v_raw.endswith("_a") or v_raw == "a" or "emma" in v_raw:
                    role = "speaker_a"
                    spk_name = self.voices_config.get("speaker_a", {}).get("name", "Speaker A")
                    spk_side = "left"
                else:
                    role = "teacher"
                    spk_name = self.voices_config.get("teacher", {}).get("name", "Teacher")
                    spk_side = None

                voice_id, base_speed = self.resolve_voice_info(segment.voice, role)
                display_text = segment.text.strip()
                spoken_raw = segment.spoken.strip() if segment.spoken else display_text
                spoken_text = apply_pronunciation(spoken_raw, self.pronunciation_dict)
                stress = getattr(segment, "stress", None)

                cached_takes: Dict[float, Tuple[str, List[Dict], float]] = {}

                for r in range(1, repeat_count + 1):
                    speed_factor = 1.0
                    if self.repeat_speed_factors:
                        speed_idx = (r - 1) % len(self.repeat_speed_factors)
                        speed_factor = float(self.repeat_speed_factors[speed_idx])
                    actual_speed = round(base_speed * speed_factor, 2)

                    if actual_speed not in cached_takes:
                        audio_path, raw_timings, dur = self.audio_provider.get_audio_and_transcription(
                            spoken_text, voice=voice_id, speed=actual_speed
                        )
                        aligned_words = align_script_words(display_text, raw_timings, dur)
                        cached_takes[actual_speed] = (audio_path, aligned_words, dur)

                    a_path, w_timings, dur = cached_takes[actual_speed]
                    pause_dur = self.calc_shadow_pause(dur, display_text)
                    rnd_lbl = f"Round {r} of {repeat_count}"

                    # 1. SPEECH Event (teacher/character speaks)
                    speech_ev = TimelineEvent(
                        event_id=event_id,
                        segment_id=seg_id,
                        event_type="SPEECH",
                        type="speech",
                        sub_type="shadow",
                        start_time=round(current_time, 3),
                        end_time=round(current_time + dur, 3),
                        duration=round(dur, 3),
                        text=display_text,
                        spoken_text=spoken_text,
                        voice=voice_id,
                        speed=actual_speed,
                        speaker=spk_name,
                        badge_text=f"LISTEN & READ ({r}/{repeat_count})",
                        round_label=rnd_lbl,
                        part_label=part_lbl,
                        stress_words=stress,
                        scene_description=active_scene,
                        speaker_side=spk_side,
                        audio_path=a_path,
                        word_timings=w_timings,
                        repeat_index=r,
                        repeat_total=repeat_count,
                    )
                    events.append(speech_ev)
                    current_time += dur
                    event_id += 1

                    # 2. SILENCE Event (learner response)
                    silence_ev = TimelineEvent(
                        event_id=event_id,
                        segment_id=seg_id,
                        event_type="SILENCE",
                        type="silence",
                        sub_type="shadow_silence",
                        start_time=round(current_time, 3),
                        end_time=round(current_time + pause_dur, 3),
                        duration=round(pause_dur, 3),
                        text=display_text,
                        spoken_text="",
                        voice=voice_id,
                        speed=actual_speed,
                        speaker="You",
                        badge_text=f"YOUR TURN ({r}/{repeat_count})",
                        round_label=rnd_lbl,
                        part_label=part_lbl,
                        stress_words=stress,
                        scene_description=active_scene,
                        speaker_side=spk_side,
                        audio_path=None,
                        word_timings=w_timings,
                        repeat_index=r,
                        repeat_total=repeat_count,
                        pause_countdown_total=pause_dur,
                    )
                    events.append(silence_ev)
                    current_time += pause_dur
                    event_id += 1

            # -----------------------------------------------------------------
            # 4. SHADOW PAIR (Each line practiced N times before next line)
            # -----------------------------------------------------------------
            elif isinstance(segment, ShadowPairSegment):
                repeat_count = int(segment.repeat or self.default_repeat)
                lines = segment.lines

                cached_line_takes: List[Dict[float, Tuple[str, List[Dict], float]]] = [{} for _ in lines]

                for l_idx, line in enumerate(lines):
                    display_text = line.text.strip()
                    line_id = f"{seg_id}_L{l_idx+1}"
                    v_lower = str(line.voice or "").lower().strip()
                    if "speaker_b" in v_lower or v_lower.endswith("_b") or v_lower == "b" or "alex" in v_lower:
                        default_role = "speaker_b"
                        speaker_name = self.voices_config.get("speaker_b", {}).get("name", "Speaker B")
                        speaker_side = "right"
                    elif "speaker_a" in v_lower or v_lower.endswith("_a") or v_lower == "a" or "emma" in v_lower:
                        default_role = "speaker_a"
                        speaker_name = self.voices_config.get("speaker_a", {}).get("name", "Speaker A")
                        speaker_side = "left"
                    else:
                        is_b = (l_idx % 2 != 0)
                        default_role = "speaker_b" if is_b else "speaker_a"
                        speaker_name = self.voices_config.get(default_role, {}).get("name", "Speaker B" if is_b else "Speaker A")
                        speaker_side = "right" if is_b else "left"

                    voice_id, base_speed = self.resolve_voice_info(line.voice, default_role)
                    spoken_raw = line.spoken.strip() if line.spoken else display_text
                    spoken_text = apply_pronunciation(spoken_raw, self.pronunciation_dict)
                    stress = getattr(line, "stress", None)

                    for r in range(1, repeat_count + 1):
                        rnd_lbl = f"Round {r} of {repeat_count}"
                        speed_factor = 1.0
                        if self.repeat_speed_factors:
                            speed_idx = (r - 1) % len(self.repeat_speed_factors)
                            speed_factor = float(self.repeat_speed_factors[speed_idx])
                        actual_speed = round(base_speed * speed_factor, 2)

                        if actual_speed not in cached_line_takes[l_idx]:
                            audio_path, raw_timings, dur = self.audio_provider.get_audio_and_transcription(
                                spoken_text, voice=voice_id, speed=actual_speed
                            )
                            aligned_words = align_script_words(display_text, raw_timings, dur)
                            cached_line_takes[l_idx][actual_speed] = (audio_path, aligned_words, dur)

                        a_path, w_timings, dur = cached_line_takes[l_idx][actual_speed]
                        pause_dur = self.calc_shadow_pause(dur, display_text)

                        # Line SPEECH (Listen)
                        speech_ev = TimelineEvent(
                            event_id=event_id,
                            segment_id=line_id,
                            event_type="SPEECH",
                            type="speech",
                            sub_type="shadow",
                            start_time=round(current_time, 3),
                            end_time=round(current_time + dur, 3),
                            duration=round(dur, 3),
                            text=display_text,
                            spoken_text=spoken_text,
                            voice=voice_id,
                            speed=actual_speed,
                            speaker=speaker_name,
                            badge_text=f"LISTEN & READ ({r}/{repeat_count})",
                            round_label=rnd_lbl,
                            part_label=part_lbl,
                            stress_words=stress,
                            scene_description=active_scene,
                            speaker_side=speaker_side,
                            audio_path=a_path,
                            word_timings=w_timings,
                            repeat_index=r,
                            repeat_total=repeat_count,
                        )
                        events.append(speech_ev)
                        current_time += dur
                        event_id += 1

                        # Line SILENCE (Your Turn)
                        silence_ev = TimelineEvent(
                            event_id=event_id,
                            segment_id=line_id,
                            event_type="SILENCE",
                            type="silence",
                            sub_type="shadow_silence",
                            start_time=round(current_time, 3),
                            end_time=round(current_time + pause_dur, 3),
                            duration=round(pause_dur, 3),
                            text=display_text,
                            spoken_text="",
                            voice=voice_id,
                            speed=actual_speed,
                            speaker="You",
                            badge_text=f"YOUR TURN ({r}/{repeat_count})",
                            round_label=rnd_lbl,
                            part_label=part_lbl,
                            stress_words=stress,
                            scene_description=active_scene,
                            speaker_side=speaker_side,
                            audio_path=None,
                            word_timings=w_timings,
                            repeat_index=r,
                            repeat_total=repeat_count,
                            pause_countdown_total=pause_dur,
                        )
                        events.append(silence_ev)
                        current_time += pause_dur
                        event_id += 1

            # -----------------------------------------------------------------
            # 4b. RECALL PROMPT (Phase 1: Speaker A listen -> Phase 2: User turn -> Phase 3: Model answer)
            # -----------------------------------------------------------------
            elif isinstance(segment, RecallPromptSegment):
                line_a = segment.lines[0]
                line_b = segment.lines[1]
                seg_tts_style = getattr(segment, "tts_style", None)

                # Phase 1: Speaker A prompt (played once + 0.3s buffer)
                disp_a = line_a.text.strip()
                spoken_a_raw = line_a.spoken.strip() if line_a.spoken else disp_a
                spoken_a = apply_pronunciation(spoken_a_raw, self.pronunciation_dict)
                voice_a, speed_a = self.resolve_voice_info(line_a.voice, "speaker_a")
                speaker_a_name = self.voices_config.get("speaker_a", {}).get("name", "Speaker A")
                a_path, a_raw_timings, dur_a = self._get_audio(
                    spoken_a, voice=voice_a, speed=speed_a, tts_style=seg_tts_style
                )
                a_timings = align_script_words(disp_a, a_raw_timings, dur_a)

                ev_p1 = TimelineEvent(
                    event_id=event_id,
                    segment_id=f"{seg_id}_P1",
                    event_type="SPEECH",
                    type="speech",
                    sub_type="recall_prompt_listen",
                    start_time=round(current_time, 3),
                    end_time=round(current_time + dur_a, 3),
                    duration=round(dur_a, 3),
                    text=disp_a,
                    spoken_text=spoken_a,
                    voice=voice_a,
                    speed=speed_a,
                    speaker=speaker_a_name,
                    badge_text="QUICK TEST",
                    part_label=active_part_label,
                    stress_words=getattr(line_a, "stress", None),
                    scene_description=active_scene,
                    speaker_side="left",
                    audio_path=a_path,
                    word_timings=a_timings,
                )
                events.append(ev_p1)
                current_time += dur_a + 0.3
                event_id += 1

                # Phase 2: Dynamic user speaking turn (Speaker B text strictly hidden!)
                disp_b = line_b.text.strip()
                spoken_b_raw = line_b.spoken.strip() if line_b.spoken else disp_b
                spoken_b = apply_pronunciation(spoken_b_raw, self.pronunciation_dict)
                b_word_count = len(spoken_b.split())
                pause_dur = round(max(3.0, min(4.5, b_word_count * 0.42 + 1.0)), 2)

                ev_p2 = TimelineEvent(
                    event_id=event_id,
                    segment_id=f"{seg_id}_P2",
                    event_type="SILENCE",
                    type="silence",
                    sub_type="recall_user_turn",
                    start_time=round(current_time, 3),
                    end_time=round(current_time + pause_dur, 3),
                    duration=pause_dur,
                    text=disp_a,
                    spoken_text="",
                    voice=voice_a,
                    speed=speed_a,
                    speaker=speaker_a_name,
                    badge_text="YOUR TURN — ANSWER OUT LOUD",
                    part_label=active_part_label,
                    stress_words=getattr(line_a, "stress", None),
                    scene_description=active_scene,
                    speaker_side="left",
                    audio_path=None,
                    word_timings=a_timings,
                    pause_countdown_total=pause_dur,
                )
                events.append(ev_p2)
                current_time += pause_dur
                event_id += 1

                # Phase 3: Speaker B model answer (played once + 0.5s trailing beat)
                voice_b, speed_b = self.resolve_voice_info(line_b.voice, "speaker_b")
                speaker_b_name = self.voices_config.get("speaker_b", {}).get("name", "Speaker B")
                b_path, b_raw_timings, dur_b = self._get_audio(
                    spoken_b, voice=voice_b, speed=speed_b, tts_style=seg_tts_style
                )
                b_timings = align_script_words(disp_b, b_raw_timings, dur_b)

                ev_p3 = TimelineEvent(
                    event_id=event_id,
                    segment_id=f"{seg_id}_P3",
                    event_type="SPEECH",
                    type="speech",
                    sub_type="recall_model_answer",
                    start_time=round(current_time, 3),
                    end_time=round(current_time + dur_b, 3),
                    duration=round(dur_b, 3),
                    text=disp_b,
                    spoken_text=spoken_b,
                    voice=voice_b,
                    speed=speed_b,
                    speaker=speaker_b_name,
                    badge_text="MODEL ANSWER",
                    part_label=active_part_label,
                    stress_words=getattr(line_b, "stress", None),
                    scene_description=active_scene,
                    speaker_side="right",
                    audio_path=b_path,
                    word_timings=b_timings,
                )
                events.append(ev_p3)
                current_time += dur_b + 0.6
                event_id += 1

            # -----------------------------------------------------------------
            # 5. DIALOGUE (Listen only, no repeat, no learner silence)
            # -----------------------------------------------------------------
            elif isinstance(segment, DialogueSegment):
                if segment.lines:
                    # Multi-line dialogue container
                    for l_idx, line in enumerate(segment.lines):
                        display_text = (line.text or line.spoken or "").strip()
                        v_lower = str(line.voice or "").lower().strip()
                        if "speaker_b" in v_lower or v_lower.endswith("_b") or v_lower == "b" or "alex" in v_lower:
                            default_role = "speaker_b"
                            speaker_name = self.voices_config.get("speaker_b", {}).get("name", "Speaker B")
                            speaker_side = "right"
                        elif "speaker_a" in v_lower or v_lower.endswith("_a") or v_lower == "a" or "emma" in v_lower:
                            default_role = "speaker_a"
                            speaker_name = self.voices_config.get("speaker_a", {}).get("name", "Speaker A")
                            speaker_side = "left"
                        else:
                            is_b = (l_idx % 2 != 0)
                            default_role = "speaker_b" if is_b else "speaker_a"
                            speaker_name = self.voices_config.get(default_role, {}).get("name", "Speaker B" if is_b else "Speaker A")
                            speaker_side = "right" if is_b else "left"

                        voice_id, base_speed = self.resolve_voice_info(line.voice, default_role)
                        spoken_raw = line.spoken.strip() if line.spoken else display_text
                        spoken_text = apply_pronunciation(spoken_raw, self.pronunciation_dict)
                        stress = getattr(line, "stress", None)

                        audio_path, raw_timings, dur = self.audio_provider.get_audio_and_transcription(
                            spoken_text, voice=voice_id, speed=base_speed
                        )
                        aligned_words = align_script_words(display_text, raw_timings, dur)

                        ev = TimelineEvent(
                            event_id=event_id,
                            segment_id=f"{seg_id}_L{l_idx+1}",
                            event_type="SPEECH",
                            type="speech",
                            sub_type="dialogue",
                            start_time=round(current_time, 3),
                            end_time=round(current_time + dur, 3),
                            duration=round(dur, 3),
                            text=display_text,
                            spoken_text=spoken_text,
                            voice=voice_id,
                            speed=base_speed,
                            speaker=speaker_name,
                            badge_text="Dialogue",
                            audio_path=audio_path,
                            word_timings=aligned_words,
                            part_label=part_lbl,
                            stress_words=stress,
                            scene_description=active_scene,
                            speaker_side=speaker_side,
                        )
                        events.append(ev)
                        current_time += dur
                        event_id += 1
                        current_time += self.narration_gap
                else:
                    # Single-line dialogue
                    display_text = (segment.text or segment.spoken or "").strip()
                    v_raw = str(segment.voice or getattr(segment, "speaker", "") or "").lower().strip()
                    if "speaker_b" in v_raw or v_raw.endswith("_b") or v_raw == "b" or "alex" in v_raw:
                        default_role = "speaker_b"
                        speaker_name = self.voices_config.get("speaker_b", {}).get("name", "Speaker B")
                        speaker_side = "right"
                    elif "speaker_a" in v_raw or v_raw.endswith("_a") or v_raw == "a" or "emma" in v_raw:
                        default_role = "speaker_a"
                        speaker_name = self.voices_config.get("speaker_a", {}).get("name", "Speaker A")
                        speaker_side = "left"
                    else:
                        default_role = "speaker_a"
                        speaker_name = self.voices_config.get("speaker_a", {}).get("name", "Speaker A")
                        speaker_side = "left"

                    voice_id, base_speed = self.resolve_voice_info(segment.voice, default_role)
                    spoken_raw = segment.spoken.strip() if segment.spoken else display_text
                    spoken_text = apply_pronunciation(spoken_raw, self.pronunciation_dict)
                    stress = getattr(segment, "stress", None)

                    audio_path, raw_timings, dur = self._get_audio(
                        spoken_text,
                        voice=voice_id,
                        speed=base_speed,
                        tts_style=getattr(segment, "tts_style", None),
                        is_teacher=True,
                    )
                    aligned_words = align_script_words(display_text, raw_timings, dur)

                    ev = TimelineEvent(
                        event_id=event_id,
                        segment_id=seg_id,
                        event_type="SPEECH",
                        type="speech",
                        sub_type="dialogue",
                        start_time=round(current_time, 3),
                        end_time=round(current_time + dur, 3),
                        duration=round(dur, 3),
                        text=display_text,
                        spoken_text=spoken_text,
                        voice=voice_id,
                        speed=base_speed,
                        speaker=speaker_name,
                        badge_text="Dialogue",
                        audio_path=audio_path,
                        word_timings=aligned_words,
                        part_label=part_lbl,
                        stress_words=stress,
                        scene_description=active_scene,
                        speaker_side=speaker_side,
                    )
                    events.append(ev)
                    current_time += dur
                    event_id += 1
                    current_time += self.narration_gap

            # -----------------------------------------------------------------
            # 6. FREE ANSWER (Question speech + single long thinking pause)
            # -----------------------------------------------------------------
            elif isinstance(segment, FreeAnswerSegment):
                voice_id, base_speed = self.resolve_voice_info(segment.voice, "teacher")
                display_text = segment.text.strip()
                spoken_raw = segment.spoken.strip() if segment.spoken else display_text
                spoken_text = apply_pronunciation(spoken_raw, self.pronunciation_dict)
                part_lbl = active_part_label
                stress = getattr(segment, "stress", None)

                audio_path, raw_timings, dur = self._get_audio(
                    spoken_text,
                    voice=voice_id,
                    speed=base_speed,
                    tts_style=getattr(segment, "tts_style", None),
                    is_teacher=True,
                )
                aligned_words = align_script_words(display_text, raw_timings, dur)
                pause_dur = self.calc_free_answer_pause(dur)

                # Question SPEECH
                speech_ev = TimelineEvent(
                    event_id=event_id,
                    segment_id=seg_id,
                    event_type="SPEECH",
                    type="speech",
                    sub_type="free_answer",
                    start_time=round(current_time, 3),
                    end_time=round(current_time + dur, 3),
                    duration=round(dur, 3),
                    text=display_text,
                    spoken_text=spoken_text,
                    voice=voice_id,
                    speed=base_speed,
                    speaker="Teacher",
                    badge_text="Listen",
                    audio_path=audio_path,
                    word_timings=aligned_words,
                    part_label=part_lbl,
                    stress_words=stress,
                    scene_description=active_scene,
                )
                events.append(speech_ev)
                current_time += dur
                event_id += 1

                # Answer SILENCE
                silence_ev = TimelineEvent(
                    event_id=event_id,
                    segment_id=seg_id,
                    event_type="SILENCE",
                    type="silence",
                    sub_type="free_answer_silence",
                    start_time=round(current_time, 3),
                    end_time=round(current_time + pause_dur, 3),
                    duration=round(pause_dur, 3),
                    text=display_text,
                    spoken_text="",
                    voice=voice_id,
                    speed=base_speed,
                    speaker="You",
                    badge_text="Answer in your own words",
                    audio_path=None,
                    word_timings=aligned_words,
                    part_label=part_lbl,
                    stress_words=stress,
                    scene_description=active_scene,
                    pause_countdown_total=pause_dur,
                )
                events.append(silence_ev)
                current_time += pause_dur
                event_id += 1

        return events
