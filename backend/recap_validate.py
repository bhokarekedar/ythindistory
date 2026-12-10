#!/usr/bin/env python3
"""Merge and validate 1-4 part movie-recap JSON scripts against a timestamped transcript."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REQUIRED_SEGMENT_KEYS: Tuple[str, ...] = (
    "id",
    "spoken_text",
    "start_time",
    "end_time",
    "alt_clips",
    "emotion",
    "music",
    "music_volume",
    "intensity",
    "scene_type",
    "clip_description",
    "source_subtitle",
    "original_audio",
    "transition",
    "sfx",
    "is_teaser",
    "is_hook",
    "is_twist",
    "story_act",
)

ALLOWED_EMOTIONS = {
    "neutral",
    "mystery",
    "suspense",
    "tense",
    "intense",
    "shock",
    "fear",
    "sad",
    "emotional",
    "romantic",
    "funny",
    "angry",
    "triumphant",
    "dark",
}

ALLOWED_MUSIC = {
    "none",
    "ambient_soft",
    "mystery_pulse",
    "suspense_build",
    "tense_drone",
    "intense_action",
    "shock_hit",
    "horror_dark",
    "sad_piano",
    "emotional_strings",
    "romantic_soft",
    "funny_playful",
    "triumphant_epic",
}

ALLOWED_SCENE_TYPES = {
    "dialogue",
    "action",
    "silent_visual",
    "on_screen_text",
    "reaction",
    "flashback",
}

ALLOWED_ORIGINAL_AUDIO = {"mute", "keep_low", "keep_full"}
ALLOWED_TRANSITIONS = {"cut", "fade", "flash", "zoom", "glitch"}
ALLOWED_SFX = {
    "none",
    "heartbeat",
    "whoosh",
    "impact",
    "glass_break",
    "fire",
    "clock_tick",
    "whisper",
}
ALLOWED_STORY_ACTS = {
    "hook",
    "setup",
    "rising",
    "midpoint",
    "twist",
    "climax",
    "resolution",
    "ending",
}

BANNED_PHRASES = (
    "notice",
    "remember that",
    "little did",
    "but here's the thing",
    "buckle up",
    "let that sink in",
    "spoiler",
    "fast forward",
    "meanwhile",
    "long story short",
    "and just like that",
    "suddenly",
    "तो दोस्तों",
    "नमस्कार दोस्तों",
    "दिल थाम कर बैठ जाइए",
    "तो कहानी कुछ यूं है",
    "आइए जानते हैं",
    "वीडियो को लाइक और सब्सक्राइब करें",
    "स्पॉइलर",
    "और बस फिर क्या था",
)

TRANSCRIPT_LINE_RE = re.compile(
    r"^\s*\[([^\]]+?)\s*-\s*([^\]]+?)\]\s*(.*?)\s*$"
)


def parse_timestamp_to_seconds(raw: str) -> float:
    """Convert HH:MM:SS(.ms) or float-seconds string to float seconds."""
    s = raw.strip()
    if ":" in s:
        parts = s.split(":")
        if len(parts) == 3:
            h, m, sec = parts
            return round(int(h) * 3600 + int(m) * 60 + float(sec), 2)
        if len(parts) == 2:
            m, sec = parts
            return round(int(m) * 60 + float(sec), 2)
        raise ValueError(f"Invalid timestamp format: {raw!r}")
    return round(float(s), 2)


def load_transcript(path: Path) -> Tuple[List[Tuple[float, float, str]], float]:
    """Load and sort transcript lines as (start, end, text) and return (lines, runtime)."""
    lines: List[Tuple[float, float, str]] = []
    with path.open("r", encoding="utf-8") as f:
        for line_no, raw_line in enumerate(f, start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            m = TRANSCRIPT_LINE_RE.match(stripped)
            if not m:
                raise ValueError(
                    f"Transcript line {line_no} does not match '[START - END] text': {stripped!r}"
                )
            start = parse_timestamp_to_seconds(m.group(1))
            end = parse_timestamp_to_seconds(m.group(2))
            text = m.group(3)
            lines.append((start, end, text))

    lines.sort(key=lambda item: (item[0], item[1]))
    runtime = lines[-1][1] if lines else 0.0
    return lines, runtime


def strip_json_wrappers(raw: str) -> str:
    """Strip markdown code fences and any text before first '{' or after last '}'."""
    cleaned = re.sub(r"```(?:json)?", "", raw, flags=re.IGNORECASE).replace("```", "")
    first = cleaned.find("{")
    last = cleaned.rfind("}")
    if first == -1 or last == -1 or last < first:
        return cleaned.strip()
    return cleaned[first : last + 1]


def load_json_part(path: Path) -> Dict[str, Any]:
    """Parse a JSON part file, reporting line/column on failure."""
    raw = path.read_text(encoding="utf-8")
    cleaned = strip_json_wrappers(raw)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"{path}: JSON parse error at line {exc.lineno}, column {exc.colno}: {exc.msg}"
        ) from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path}: Root JSON value must be an object.")
    return data


def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _match_twist(seg: Dict[str, Any], twists: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Loosely match a twist segment against continuity_ledger.twists."""
    if not twists:
        return None
    haystack = (
        f"{seg.get('spoken_text', '')} {seg.get('clip_description', '')}"
    ).lower()
    best_entry: Optional[Dict[str, Any]] = None
    best_score = 0
    for entry in twists:
        desc = str(entry.get("description", "")).lower()
        tokens = [t for t in re.findall(r"[a-z0-9]{4,}", desc)]
        score = sum(1 for tok in tokens if tok in haystack)
        if score > best_score:
            best_score = score
            best_entry = entry
    if best_score > 0:
        return best_entry

    # Fallback: match by revealed_at <= start_time (closest preceding twist)
    st = seg.get("start_time")
    if _is_number(st):
        candidates = [
            tw for tw in twists
            if _is_number(tw.get("revealed_at")) and float(tw["revealed_at"]) <= float(st)
        ]
        if candidates:
            return max(candidates, key=lambda tw: float(tw["revealed_at"]))
    return None


def validate_segments(
    segments: List[Dict[str, Any]],
    ledger: Dict[str, Any],
    runtime: float,
) -> Tuple[List[str], List[str], Dict[str, Any]]:
    """Validate merged segments and return (errors, warnings, stats)."""
    errors: List[str] = []
    warnings: List[str] = []

    if not segments:
        errors.append("No segments found in merged output.")
        return errors, warnings, {"total_clip_seconds": 0.0, "clip_percent": 0.0}

    # 1. ID sequence check (1..N, no gaps or repeats)
    ids = [seg.get("id") for seg in segments]
    expected_ids = list(range(1, len(segments) + 1))
    if ids != expected_ids:
        seen = set()
        dups = [i for i in ids if i in seen or seen.add(i)]
        if dups:
            errors.append(f"Duplicate segment ids detected: {dups}")
        if ids != expected_ids:
            errors.append(
                f"Segment ids must run sequentially 1..{len(segments)} with no gaps/repeats; got {ids[:10]}{'...' if len(ids) > 10 else ''}"
            )

    twists = ledger.get("twists") if isinstance(ledger.get("twists"), list) else []
    used_clips: List[Tuple[float, float, Any]] = []
    total_clip_seconds = 0.0
    opening_words: List[str] = []

    for idx, seg in enumerate(segments, start=1):
        sid = seg.get("id", f"index#{idx}")
        prefix = f"Segment {sid}"

        # Required keys
        missing = [k for k in REQUIRED_SEGMENT_KEYS if k not in seg]
        if missing:
            errors.append(f"{prefix}: missing required keys: {', '.join(missing)}")

        # Enum checks
        if seg.get("emotion") not in ALLOWED_EMOTIONS:
            errors.append(f"{prefix}: invalid emotion {seg.get('emotion')!r}")
        if seg.get("music") not in ALLOWED_MUSIC:
            errors.append(f"{prefix}: invalid music {seg.get('music')!r}")
        if seg.get("scene_type") not in ALLOWED_SCENE_TYPES:
            errors.append(f"{prefix}: invalid scene_type {seg.get('scene_type')!r}")
        if seg.get("original_audio") not in ALLOWED_ORIGINAL_AUDIO:
            errors.append(f"{prefix}: invalid original_audio {seg.get('original_audio')!r}")
        if seg.get("transition") not in ALLOWED_TRANSITIONS:
            errors.append(f"{prefix}: invalid transition {seg.get('transition')!r}")
        if seg.get("sfx") not in ALLOWED_SFX:
            errors.append(f"{prefix}: invalid sfx {seg.get('sfx')!r}")
        if seg.get("story_act") not in ALLOWED_STORY_ACTS:
            errors.append(f"{prefix}: invalid story_act {seg.get('story_act')!r}")

        # Numeric checks
        intensity = seg.get("intensity")
        if not isinstance(intensity, int) or isinstance(intensity, bool) or not (1 <= intensity <= 5):
            errors.append(f"{prefix}: intensity must be integer 1-5, got {intensity!r}")

        mv = seg.get("music_volume")
        if not _is_number(mv) or float(mv) < 0.10 or float(mv) > 0.30:
            errors.append(f"{prefix}: music_volume must be in [0.10, 0.30], got {mv!r}")

        # Spoken text checks
        spoken = str(seg.get("spoken_text", "")).strip()
        words = spoken.split()
        wc = len(words)
        if wc < 12 or wc > 48:
            errors.append(f"{prefix}: spoken_text word count {wc} outside [12, 48]")

        lowered = spoken.lower()
        for phrase in BANNED_PHRASES:
            if phrase.isascii():
                if re.search(rf"\b{re.escape(phrase)}\b", lowered):
                    warnings.append(f"{prefix}: uses banned crutch phrase {phrase!r}")
            elif phrase in lowered:
                warnings.append(f"{prefix}: uses banned crutch phrase {phrase!r}")

        if words:
            opening_words.append(words[0].lower().strip(".,!?\"'।॥"))
        else:
            opening_words.append("")

        # Twist check
        if seg.get("is_twist") is True:
            if not twists:
                errors.append(f"{prefix}: is_twist=true but continuity_ledger.twists is empty")
            else:
                matched = _match_twist(seg, twists)
                if matched is None:
                    warnings.append(
                        f"{prefix}: is_twist=true could not be matched to any entry in continuity_ledger.twists"
                    )
                else:
                    rev = matched.get("revealed_at")
                    st = seg.get("start_time")
                    if _is_number(rev) and _is_number(st) and float(st) < float(rev):
                        errors.append(
                            f"{prefix}: is_twist=true clip start_time ({st}) < ledger revealed_at ({rev})"
                        )

        # Clip checks (main + alt_clips)
        alt_clips = seg.get("alt_clips")
        if not isinstance(alt_clips, list):
            errors.append(f"{prefix}: alt_clips must be a list")
            alt_clips = []

        seg_clips: List[Tuple[str, Any, Any]] = [
            ("main", seg.get("start_time"), seg.get("end_time"))
        ]
        for ac_i, ac in enumerate(alt_clips, start=1):
            if not isinstance(ac, dict):
                errors.append(f"{prefix}: alt_clip #{ac_i} must be an object")
                continue
            seg_clips.append((f"alt#{ac_i}", ac.get("start_time"), ac.get("end_time")))

        required_clips = math.ceil(wc / 6) if wc > 0 else 1
        if len(seg_clips) < required_clips:
            warnings.append(
                f"{prefix}: has {len(seg_clips)} clip(s), fewer than ceil({wc}/6)={required_clips}"
            )

        for label, cs, ce in seg_clips:
            if not _is_number(cs) or not _is_number(ce):
                errors.append(f"{prefix} ({label}): non-numeric clip bounds ({cs!r}, {ce!r})")
                continue
            s_val = float(cs)
            e_val = float(ce)
            dur = round(e_val - s_val, 2)
            if s_val < 0.0:
                errors.append(f"{prefix} ({label}): start_time {s_val} < 0")
            if runtime > 0.0 and e_val > runtime:
                errors.append(f"{prefix} ({label}): end_time {e_val} exceeds runtime {runtime}")
            elif runtime > 60.0 and e_val > runtime - 60.0:
                warnings.append(
                    f"{prefix} ({label}): end_time {e_val} is within final 60s of runtime ({runtime})"
                )
            if dur < 1.5 or dur > 3.0:
                errors.append(
                    f"{prefix} ({label}): clip duration {dur}s outside [1.5, 3.0]s"
                )
            total_clip_seconds += max(0.0, dur)

            # Overlap check against earlier clips
            for prev_s, prev_e, prev_id in used_clips:
                if s_val < prev_e and e_val > prev_s:
                    warnings.append(
                        f"{prefix} ({label}) [{s_val}-{e_val}] overlaps Segment {prev_id} [{prev_s}-{prev_e}]"
                    )
                    break
            used_clips.append((s_val, e_val, sid))

    # Consecutive identical first-word check
    for i in range(2, len(opening_words)):
        if opening_words[i] and opening_words[i] == opening_words[i - 1] == opening_words[i - 2]:
            warnings.append(
                f"Segments {segments[i-2].get('id')}, {segments[i-1].get('id')}, {segments[i].get('id')} all start with {opening_words[i]!r}"
            )

    clip_percent = round((total_clip_seconds / runtime) * 100.0, 2) if runtime > 0 else 0.0
    if runtime > 0 and clip_percent >= 25.0:
        warnings.append(f"Total clip coverage is {clip_percent}% (>= 25% limit)")

    return errors, warnings, {
        "total_clip_seconds": round(total_clip_seconds, 2),
        "clip_percent": clip_percent,
    }


def merge_parts(
    parts_data: List[Dict[str, Any]],
    has_unfixable_errors: bool,
) -> Dict[str, Any]:
    """Merge 1-4 part objects into {continuity_ledger, video_meta, segments}."""
    part1 = parts_data[0]
    ledger = part1.get("continuity_ledger", {})
    raw_meta = dict(part1.get("video_meta", {}))

    merged_segments: List[Dict[str, Any]] = []
    for p in parts_data:
        segs = p.get("segments", [])
        if isinstance(segs, list):
            merged_segments.extend(segs)

    for key in ("next_id", "part", "total_parts"):
        raw_meta.pop(key, None)

    last_status = str(parts_data[-1].get("status", "")).lower()
    raw_meta["total_segments"] = len(merged_segments)
    raw_meta["status"] = (
        "complete" if (last_status == "complete" and not has_unfixable_errors) else "partial"
    )

    return {
        "continuity_ledger": ledger,
        "video_meta": raw_meta,
        "segments": merged_segments,
    }


def format_report(
    merged: Dict[str, Any],
    runtime: float,
    errors: List[str],
    warnings: List[str],
    stats: Dict[str, Any],
) -> str:
    """Build human-readable validation report."""
    meta = merged.get("video_meta", {})
    lines = [
        "RECAP VALIDATION REPORT",
        "=" * 40,
        f"Movie Title      : {meta.get('movie_title', '')}",
        f"Status           : {meta.get('status', '')}",
        f"Total Segments   : {meta.get('total_segments', 0)}",
        f"Movie Runtime    : {runtime:.2f}s",
        f"Total Clip Time  : {stats.get('total_clip_seconds', 0.0):.2f}s ({stats.get('clip_percent', 0.0):.2f}%)",
        f"Errors           : {len(errors)}",
        f"Warnings         : {len(warnings)}",
        "",
        "ERRORS:",
        *([f"  - {e}" for e in errors] if errors else ["  (none)"]),
        "",
        "WARNINGS:",
        *([f"  - {w}" for w in warnings] if warnings else ["  (none)"]),
        "",
    ]
    return "\n".join(lines)


def format_state_block(merged: Dict[str, Any]) -> str:
    """Build a compact state block for continuing partial LLM generation."""
    segs = merged.get("segments", [])
    last_id = segs[-1].get("id", len(segs)) if segs else 0
    used_ranges: List[List[Any]] = []
    for s in segs:
        used_ranges.append([s.get("start_time"), s.get("end_time")])
        for ac in (s.get("alt_clips") or []):
            if isinstance(ac, dict):
                used_ranges.append([ac.get("start_time"), ac.get("end_time")])
    state_obj = {
        "next_id": int(last_id) + 1 if isinstance(last_id, int) else len(segs) + 1,
        "continuity_ledger": merged.get("continuity_ledger", {}),
        "used_clip_ranges": used_ranges,
    }
    return json.dumps(state_obj, indent=2, ensure_ascii=False)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Merge and validate N-part movie-recap JSON scripts."
    )
    parser.add_argument("--transcript", required=True, type=Path, help="Timestamped transcript .txt")
    parser.add_argument("--parts", required=True, nargs="+", type=Path, help="1 or more JSON part files")
    parser.add_argument("--out", default=Path("final.json"), type=Path, help="Merged output JSON path")
    parser.add_argument("--report", default=Path("report.txt"), type=Path, help="Validation report path")
    parser.add_argument("--state-block", default=None, type=Path, help="Optional continuation state file")
    args = parser.parse_args(argv)

    if len(args.parts) < 1:
        print("Error: Expected at least 1 part file.", file=sys.stderr)
        return 2

    try:
        _, runtime = load_transcript(args.transcript)
        parts_data = [load_json_part(p) for p in args.parts]
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    prelim = merge_parts(parts_data, has_unfixable_errors=False)
    errors, warnings, stats = validate_segments(
        prelim["segments"], prelim["continuity_ledger"], runtime
    )
    merged = merge_parts(parts_data, has_unfixable_errors=bool(errors))

    args.out.write_text(json.dumps(merged, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    report_text = format_report(merged, runtime, errors, warnings, stats)
    args.report.write_text(report_text, encoding="utf-8")

    if args.state_block is not None:
        args.state_block.write_text(format_state_block(merged) + "\n", encoding="utf-8")

    print(f"Merged {len(merged['segments'])} segments -> {args.out}")
    print(f"Report written -> {args.report} (errors={len(errors)}, warnings={len(warnings)})")
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
