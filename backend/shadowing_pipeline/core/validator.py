"""Script Validator for English Shadowing Videos.

Performs deep structural and quality checks, separating issues into:
- ERRORS (blocking): Invalid JSON, duplicate IDs, missing required fields, TTS safety violations.
- WARNINGS (non-blocking): Shadow count vs expected_shadow_lines (default 64),
  estimated duration outside 15 to 20 minutes, stress word mismatches, long sentences.

Returns a structured ValidationReport with a human-readable summary.
"""

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class ValidationReport:
    is_valid: bool
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    stats: Dict[str, Any] = field(default_factory=dict)

    def format_report(self) -> str:
        status_icon = "✅ PASSED" if self.is_valid else "❌ FAILED"
        lines = [
            "=" * 60,
            f"  SCRIPT VALIDATION REPORT: {status_icon}",
            "=" * 60,
            f"Title: {self.stats.get('title', 'Untitled')}",
            f"Total Segments: {self.stats.get('total_segments', 0)}",
            f"Shadow Lines: {self.stats.get('shadow_lines', 0)} (target: {self.stats.get('expected_shadow_lines', 64)})",
            f"Section Chapters: {self.stats.get('chapters_count', 0)}",
            f"Estimated Duration: ~{self.stats.get('estimated_minutes', 0.0):.1f} mins",
            "-" * 60,
        ]

        if self.errors:
            lines.append(f"🚨 ERRORS ({len(self.errors)}) [BLOCKING]:")
            for err in self.errors:
                lines.append(f"  ❌ {err}")
            lines.append("-" * 60)

        if self.warnings:
            lines.append(f"⚠️ WARNINGS ({len(self.warnings)}) [NON-BLOCKING]:")
            for w in self.warnings:
                lines.append(f"  ⚠️  {w}")
            lines.append("-" * 60)

        if self.is_valid and not self.warnings:
            lines.append("🎉 All checks passed with 0 errors and 0 warnings!")
            lines.append("-" * 60)

        return "\n".join(lines)


def _clean_word_tokens(text: str) -> List[str]:
    """Extract lowercased alphanumeric word tokens stripped of punctuation."""
    return [re.sub(r"[^\w]", "", w).lower() for w in text.split() if re.sub(r"[^\w]", "", w)]


def _check_tts_safety(text: str, spoken: Optional[str]) -> Optional[str]:
    """Flags tokens that require a 'spoken' field for TTS safety."""
    if spoken and spoken.strip():
        return None

    # Digits, currency ($), times (7:00), percentages, abbreviations like 24/7, Wi-Fi
    patterns = [
        (r"\$\d+", "currency ($)"),
        (r"\b\d+:\d+\b", "time format (e.g. 7:00)"),
        (r"\b\d+%\b", "percentage (%)"),
        (r"\b\d+(?:st|nd|rd|th)\b", "ordinal number"),
        (r"\b\d+\b", "digit/number"),
        (r"\b(?:Dr|Mr|Mrs|Ms|approx|vs|e\.g\.|i\.e\.)\b", "abbreviation"),
        (r"\b\d+/\d+\b", "ratio or fraction (e.g. 24/7)"),
    ]
    for pat, label in patterns:
        if re.search(pat, text, re.IGNORECASE):
            return f"Contains {label} without a phonetic 'spoken' field."
    return None


def estimate_script_duration_seconds(segments: List[dict], default_shadow_pause: float = 2.5) -> float:
    """Estimates total audio & silence runtime in seconds."""
    total_sec = 0.0

    for seg in segments:
        stype = seg.get("type", "")
        text = seg.get("spoken") or seg.get("text") or ""
        word_count = len(text.split())
        # Average English speech rate: ~2.4 words per second (144 wpm)
        audio_dur = max(1.2, word_count / 2.4)

        if stype == "narration":
            total_sec += audio_dur + 0.3
        elif stype == "section_title":
            total_sec += audio_dur + 0.6
        elif stype == "shadow":
            repeats = int(seg.get("repeat") or 2)
            # Tightened pause: audio_dur * 1.25 + 0.6s, clamped [2.2, 8.0]
            pause = min(8.0, max(2.2, audio_dur * 1.25 + 0.6))
            total_sec += (audio_dur + pause) * repeats
        elif stype == "shadow_pair":
            lines = seg.get("lines", [])
            repeats = int(seg.get("repeat") or 2)
            block_sec = 0.0
            for line in lines:
                l_text = line.get("spoken") or line.get("text") or ""
                l_dur = max(1.0, len(l_text.split()) / 2.4)
                l_pause = min(8.0, max(2.2, l_dur * 1.25 + 0.6))
                block_sec += l_dur + l_pause
            total_sec += block_sec * repeats
        elif stype == "recall_prompt":
            lines = seg.get("lines", [])
            if len(lines) >= 2:
                la_text = lines[0].get("spoken") or lines[0].get("text") or ""
                lb_text = lines[1].get("spoken") or lines[1].get("text") or ""
                la_dur = max(1.0, len(la_text.split()) / 2.4)
                lb_words = len(lb_text.split())
                lb_dur = max(1.0, lb_words / 2.4)
                pause_dur = max(3.0, min(4.5, lb_words * 0.42 + 1.0))
                total_sec += la_dur + 0.3 + pause_dur + lb_dur + 0.5
        elif stype == "dialogue":
            lines = seg.get("lines")
            if lines and isinstance(lines, list):
                for line in lines:
                    l_text = line.get("spoken") or line.get("text") or ""
                    l_dur = max(1.0, len(l_text.split()) / 2.4)
                    total_sec += l_dur + 0.3
            else:
                total_sec += audio_dur + 0.4
        elif stype == "free_answer":
            total_sec += audio_dur + 10.0  # Free answer pause
        else:
            total_sec += audio_dur

    return total_sec


def validate_script_content(raw_data: dict, config: Optional[dict] = None) -> ValidationReport:
    """Performs full validation on script JSON according to English Shadowing rules."""
    cfg = config or {}
    expected_shadow_lines = int(cfg.get("expected_shadow_lines", 36))
    min_duration_min = float(cfg.get("min_duration_minutes", 14.0))
    max_duration_min = float(cfg.get("max_duration_minutes", 19.0))

    errors: List[str] = []
    warnings: List[str] = []

    if not isinstance(raw_data, dict):
        return ValidationReport(is_valid=False, errors=["Root script must be a JSON object dictionary."])

    title = raw_data.get("title", "").strip()
    if not title:
        errors.append("Missing required top-level field: 'title'.")

    segments = raw_data.get("segments")
    if not isinstance(segments, list) or len(segments) == 0:
        errors.append("Script must contain a non-empty 'segments' list.")
        return ValidationReport(is_valid=False, errors=errors)

    seen_ids = set()
    shadow_line_count = 0
    chapters_count = 0
    allowed_types = {"narration", "section_title", "shadow", "shadow_pair", "recall_prompt", "dialogue", "free_answer"}
    allowed_voices = {
        "teacher", "speaker_a", "speaker_b",
        "af_heart", "af_bella", "af_nicole", "af_sarah", "bf_emma",
        "am_adam", "am_michael", "bm_george", "bm_lewis",
        "despina", "aoede", "zephyr", "erinome", "sulafat", "kore",
        "charon", "iapetus", "schedar", "puck", "algenib",
    }

    for idx, seg in enumerate(segments):
        if not isinstance(seg, dict):
            errors.append(f"Segment at index {idx} must be a JSON object.")
            continue

        seg_id = seg.get("id")
        if seg_id:
            if seg_id in seen_ids:
                errors.append(f"Duplicate segment id '{seg_id}' at index {idx}.")
            seen_ids.add(seg_id)
        else:
            warnings.append(f"Segment at index {idx} has no 'id'.")

        seg_type = seg.get("type")
        if not seg_type or seg_type not in allowed_types:
            errors.append(
                f"Segment '{seg_id or idx}' has invalid type '{seg_type}'. Must be one of: {sorted(allowed_types)}."
            )
            continue

        voice = seg.get("voice")
        if voice and voice.lower() not in allowed_voices:
            warnings.append(f"Segment '{seg_id or idx}' has non-standard voice '{voice}'.")

        text = (seg.get("text") or "").strip()
        spoken = seg.get("spoken")

        # Specific segment checks
        if seg_type == "section_title":
            if not text:
                errors.append(f"section_title '{seg_id or idx}' text is empty.")
            is_chap = seg.get("chapter", False)
            if is_chap:
                chapters_count += 1
                if not spoken:
                    errors.append(
                        f"section_title '{seg_id or idx}' has chapter:true but is missing required 'spoken' override."
                    )

        elif seg_type in ("shadow_pair", "recall_prompt"):
            lines = seg.get("lines")
            if not isinstance(lines, list) or len(lines) < 2 or (seg_type == "recall_prompt" and len(lines) != 2):
                req_msg = "exactly 2 lines" if seg_type == "recall_prompt" else "at least 2 lines"
                errors.append(f"{seg_type} '{seg_id or idx}' must contain {req_msg} in 'lines'.")
            else:
                for l_idx, line in enumerate(lines):
                    if not isinstance(line, dict):
                        errors.append(f"{seg_type} '{seg_id or idx}' line {l_idx} must be an object.")
                        continue
                    if seg_type == "shadow_pair":
                        shadow_line_count += 1
                    l_text = (line.get("text") or "").strip()
                    l_spoken = line.get("spoken")
                    if not l_text:
                        errors.append(f"{seg_type} '{seg_id or idx}' line {l_idx} text is empty.")
                    else:
                        tts_err = _check_tts_safety(l_text, l_spoken)
                        if tts_err:
                            errors.append(f"{seg_type} '{seg_id or idx}' line {l_idx}: {tts_err}")

                    # Stress word check
                    stress_words = line.get("stress")
                    if stress_words:
                        line_tokens = set(_clean_word_tokens(l_text))
                        for sw in stress_words:
                            cleaned_sw = re.sub(r"[^\w]", "", sw).lower()
                            if cleaned_sw and cleaned_sw not in line_tokens:
                                warnings.append(
                                    f"shadow_pair '{seg_id or idx}' line {l_idx}: stress word '{sw}' not found in line text."
                                )

        elif seg_type == "dialogue":
            lines = seg.get("lines")
            if lines and isinstance(lines, list) and len(lines) > 0:
                for l_idx, line in enumerate(lines, start=1):
                    if not isinstance(line, dict):
                        errors.append(f"dialogue '{seg_id or idx}' line {l_idx} must be an object.")
                        continue
                    l_text = (line.get("text") or line.get("spoken") or "").strip()
                    l_spoken = line.get("spoken")
                    if not l_text:
                        errors.append(f"dialogue '{seg_id or idx}' line {l_idx} text is empty.")
                    else:
                        tts_err = _check_tts_safety(l_text, l_spoken)
                        if tts_err:
                            errors.append(f"dialogue '{seg_id or idx}' line {l_idx}: {tts_err}")
            else:
                effective_txt = text or spoken
                if not effective_txt:
                    errors.append(f"Segment '{seg_id or idx}' of type 'dialogue' has empty text.")
                else:
                    tts_err = _check_tts_safety(effective_txt, spoken)
                    if tts_err:
                        errors.append(f"Segment '{seg_id or idx}': {tts_err}")

        else:
            # narration, shadow, free_answer
            effective_txt = text or spoken
            if not effective_txt:
                errors.append(f"Segment '{seg_id or idx}' of type '{seg_type}' has empty text.")
            else:
                tts_err = _check_tts_safety(effective_txt, spoken)
                if tts_err:
                    errors.append(f"Segment '{seg_id or idx}': {tts_err}")

                words = effective_txt.split()
                if seg_type == "shadow":
                    shadow_line_count += 1
                    if len(words) > 20:
                        warnings.append(
                            f"shadow segment '{seg_id or idx}' is long ({len(words)} words, recommended 5-16 words)."
                        )

                # Stress check for single segment
                stress_words = seg.get("stress")
                if stress_words:
                    seg_tokens = set(_clean_word_tokens(effective_txt))
                    for sw in stress_words:
                        cleaned_sw = re.sub(r"[^\w]", "", sw).lower()
                        if cleaned_sw and cleaned_sw not in seg_tokens:
                            warnings.append(
                                f"Segment '{seg_id or idx}': stress word '{sw}' not found in segment text."
                            )

    # Global quantity & timing warnings
    if shadow_line_count < expected_shadow_lines:
        warnings.append(
            f"Shadow line count ({shadow_line_count}) is below expected count ({expected_shadow_lines})."
        )

    estimated_sec = estimate_script_duration_seconds(segments)
    estimated_min = estimated_sec / 60.0

    if estimated_min < min_duration_min or estimated_min > max_duration_min:
        warnings.append(
            f"Estimated script duration is ~{estimated_min:.1f} mins (outside recommended {min_duration_min:.0f}-{max_duration_min:.0f} mins)."
        )

    # Shorts segment ID references check
    shorts_list = raw_data.get("shorts", [])
    if isinstance(shorts_list, list):
        for s_idx, short in enumerate(shorts_list):
            if isinstance(short, dict):
                for sid in short.get("segment_ids", []):
                    if sid not in seen_ids:
                        warnings.append(f"Short '{short.get('title', s_idx)}' references missing segment id '{sid}'.")

    stats = {
        "title": title,
        "total_segments": len(segments),
        "shadow_lines": shadow_line_count,
        "expected_shadow_lines": expected_shadow_lines,
        "chapters_count": chapters_count,
        "estimated_duration_seconds": round(estimated_sec, 1),
        "estimated_minutes": round(estimated_min, 1),
    }

    report = ValidationReport(
        is_valid=(len(errors) == 0),
        errors=errors,
        warnings=warnings,
        stats=stats,
    )
    return report

