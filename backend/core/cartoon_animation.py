import json
import math
import os
import re
import shutil
import subprocess
import wave
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

from core.image_generator import CloudflareImageGenerator
from core.tts import (
    GEMINI_TTS_CHANNELS,
    GEMINI_TTS_RATE,
    GEMINI_TTS_SAMPWIDTH,
    GeminiTTS,
)

OUTPUT_ROOT = Path("output")

_FONT_CANDIDATES = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/Library/Fonts/Arial.ttf",
]


def _get_font_path() -> Optional[str]:
    for fp in _FONT_CANDIDATES:
        if os.path.exists(fp):
            return fp
    return None


def slugify_project(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", (name or "").strip()).strip("_")
    return slug or "cartoon_project"


def _strip_markdown_fences(raw: str) -> str:
    text = raw.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"^```\s*$", "", text, flags=re.MULTILINE)
    return text.strip()


def _extract_json_objects(raw: str) -> List[Dict[str, Any]]:
    """Parse one JSON object, a JSON array of objects, or multiple concatenated JSON objects."""
    cleaned = _strip_markdown_fences(raw)
    if not cleaned:
        raise ValueError("Script input is empty.")

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return [parsed]
        if isinstance(parsed, list):
            return [obj for obj in parsed if isinstance(obj, dict)]
    except json.JSONDecodeError:
        pass

    decoder = json.JSONDecoder()
    objs: List[Dict[str, Any]] = []
    idx = 0
    length = len(cleaned)
    while idx < length:
        while idx < length and cleaned[idx].isspace():
            idx += 1
        if idx >= length:
            break
        obj, end_idx = decoder.raw_decode(cleaned, idx)
        if isinstance(obj, dict):
            objs.append(obj)
        elif isinstance(obj, list):
            objs.extend(item for item in obj if isinstance(item, dict))
        idx = end_idx

    if not objs:
        raise ValueError("Could not parse any valid JSON objects from script input.")
    return objs


def parse_and_merge_cartoon_script(raw_text: str) -> Dict[str, Any]:
    """Merge 1-4 cartoon JSON chunks (or an already-merged script) into a single canonical dict."""
    objs = _extract_json_objects(raw_text)
    merged: Dict[str, Any] = {}
    segments_by_id: Dict[int, Dict[str, Any]] = {}

    for obj in objs:
        for key in (
            "title",
            "locked_facts",
            "tts_config",
            "cast",
            "species_cast",
            "sections",
            "video_meta",
            "shorts_ideas",
            "fact_check",
        ):
            if key in obj and obj[key] is not None:
                merged[key] = obj[key]

        for seg in obj.get("segments", []) or []:
            if not isinstance(seg, dict) or "id" not in seg:
                continue
            seg_id = int(seg["id"])
            segments_by_id[seg_id] = seg

    if not segments_by_id:
        raise ValueError("No segments found in the provided JSON.")

    merged["segments"] = [segments_by_id[k] for k in sorted(segments_by_id.keys())]
    merged["status"] = "merged"
    merged["total_segments"] = len(merged["segments"])
    return merged


def build_segment_image_prompt(script: Dict[str, Any], segment: Dict[str, Any]) -> str:
    """Assemble a self-contained 2D stick-figure / whiteboard image prompt from script locks + segment."""
    cast_map: Dict[str, Dict[str, Any]] = {}
    for entry in (script.get("cast") or []) + (script.get("species_cast") or []):
        if isinstance(entry, dict) and entry.get("id"):
            cast_map[entry["id"]] = entry

    section_map: Dict[str, Dict[str, Any]] = {}
    for sec in script.get("sections") or []:
        if isinstance(sec, dict) and sec.get("id"):
            section_map[sec["id"]] = sec

    frame_type = (segment.get("frame_type") or "B").upper()
    shot = segment.get("shot") or "medium"
    section_id = segment.get("section") or ""
    sec_info = section_map.get(section_id, {})

    char_descriptions: List[str] = []
    for cid in segment.get("characters") or []:
        c = cast_map.get(cid)
        if c:
            desc = c.get("fixed_description") or c.get("name") or cid
            char_descriptions.append(f"{cid}: {desc}")
        else:
            char_descriptions.append(cid)

    accents = ", ".join(segment.get("beat_accent_colors") or [])
    scene_action = (segment.get("scene_action") or "").strip()

    if frame_type == "A":
        style_prefix = (
            "2D rough black ink marker whiteboard diagram illustration on pure solid white #FFFFFF background, "
            "minimalist educational sketch, clean flat vector-like lines, zero shading, zero gradients, no text or numbers."
        )
        bg_desc = "Pure solid white #FFFFFF whiteboard background."
    elif frame_type == "C":
        style_prefix = (
            "Single centered 2D stick-figure or cartoon character sprite on pure solid white #FFFFFF background, "
            "rough hand-drawn black ink marker outline, flat color fill, generous empty margin, no text."
        )
        bg_desc = "Pure solid white #FFFFFF background."
    else:
        style_prefix = (
            "2D stick-figure storybook animation frame, rough hand-drawn black ink marker outlines, "
            "muted matte gouache flat background, zero 3D, zero gradients, no text or speech bubbles."
        )
        bg_lock = sec_info.get("background_lock") or "simple muted outdoor nature setting"
        palette = ", ".join(sec_info.get("palette_hex") or [])
        bg_desc = f"Setting: {bg_lock}." + (f" Muted palette: {palette}." if palette else "")

    parts = [style_prefix, f"Shot framing: {shot}.", bg_desc]
    if char_descriptions:
        parts.append("Characters: " + "; ".join(char_descriptions) + ".")
    if accents:
        parts.append(f"Accent colors: {accents}.")
    if scene_action:
        parts.append(f"Action: {scene_action}")

    return " ".join(parts)


def _render_type_a_whiteboard(
    script: Dict[str, Any],
    segment: Dict[str, Any],
    output_path: str,
    width: int = 1920,
    height: int = 1080,
) -> str:
    """Render a crisp 1920x1080 Type A whiteboard diagram/chart locally at zero API cost."""
    img = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(img)

    ink = "#1A1A1A"
    muted = "#E5E7EB"
    accents = segment.get("beat_accent_colors") or ["#4A90E2", "#E6A141"]
    primary = accents[0]
    secondary = accents[1] if len(accents) > 1 else "#D9534F"
    shot = (segment.get("shot") or "diagram").lower()

    # Subtle whiteboard dot grid
    for gx in range(80, width - 60, 80):
        for gy in range(80, height - 60, 80):
            draw.ellipse([gx - 2, gy - 2, gx + 2, gy + 2], fill="#EDEDED")

    if shot == "bar_chart":
        # Axes
        ax_x, ax_y_top, ax_y_bot, ax_x_right = 260, 180, 880, 1660
        draw.line([(ax_x, ax_y_top), (ax_x, ax_y_bot), (ax_x_right, ax_y_bot)], fill=ink, width=8)
        heights = [0.22, 0.38, 0.54, 0.72, 0.90]
        bar_w = 150
        gap = 110
        start_x = ax_x + 110
        for i, h_ratio in enumerate(heights):
            bx1 = start_x + i * (bar_w + gap)
            bx2 = bx1 + bar_w
            by2 = ax_y_bot - 4
            by1 = int(ax_y_bot - (ax_y_bot - ax_y_top - 40) * h_ratio)
            fill_c = primary if i < len(heights) - 1 else secondary
            draw.rectangle([bx1, by1, bx2, by2], fill=fill_c, outline=ink, width=6)

    elif shot == "timeline":
        y_mid = height // 2 + 20
        draw.line([(180, y_mid), (width - 180, y_mid)], fill=ink, width=8)
        # Arrowhead
        draw.polygon([(width - 180, y_mid - 20), (width - 140, y_mid), (width - 180, y_mid + 20)], fill=ink)
        milestones = (script.get("locked_facts") or {}).get("milestones") or [1, 2, 3, 4, 5]
        count = max(3, min(6, len(milestones)))
        span = (width - 440) // max(1, count - 1)
        for i in range(count):
            cx = 220 + i * span
            cy = y_mid
            color = primary if i < count - 1 else secondary
            draw.ellipse([cx - 32, cy - 32, cx + 32, cy + 32], fill=color, outline=ink, width=6)
            stem_dir = -1 if i % 2 == 0 else 1
            draw.line([(cx, cy + stem_dir * 32), (cx, cy + stem_dir * 160)], fill=ink, width=5)
            box_y1 = cy + stem_dir * 160 - (110 if stem_dir < 0 else 0)
            draw.rounded_rectangle([cx - 110, box_y1, cx + 110, box_y1 + 110], radius=16, fill="#F9FAFB", outline=color, width=5)

    elif shot == "counter":
        cx, cy = width // 2, height // 2
        r = 250
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill="#F9FAFB", outline=muted, width=24)
        draw.arc([cx - r, cy - r, cx + r, cy + r], start=-90, end=210, fill=primary, width=24)
        # Decorative tick marks
        for deg in range(0, 360, 30):
            rad = math.radians(deg)
            x1 = cx + int((r - 36) * math.cos(rad))
            y1 = cy + int((r - 36) * math.sin(rad))
            x2 = cx + int((r - 20) * math.cos(rad))
            y2 = cy + int((r - 20) * math.sin(rad))
            draw.line([(x1, y1), (x2, y2)], fill=ink, width=4)

    elif shot == "split_compare":
        mid_x = width // 2
        draw.line([(mid_x, 120), (mid_x, height - 120)], fill=ink, width=8)
        draw.rounded_rectangle([140, 180, mid_x - 80, height - 180], radius=24, fill="#F8FAFC", outline=primary, width=7)
        draw.rounded_rectangle([mid_x + 80, 180, width - 140, height - 180], radius=24, fill="#FFFBEB", outline=secondary, width=7)
        # Simple stick-head icons in each panel
        draw.ellipse([mid_x // 2 - 70, 320, mid_x // 2 + 70, 460], fill="#FFFFFF", outline=ink, width=6)
        draw.ellipse([mid_x + mid_x // 2 - 70, 320, mid_x + mid_x // 2 + 70, 460], fill="#FFFFFF", outline=ink, width=6)

    else:
        # diagram / map / brain_or_nose_sketch: clean connected whiteboard nodes
        nodes = [(420, 540, primary), (960, 360, secondary), (960, 720, primary), (1500, 540, secondary)]
        edges = [(0, 1), (0, 2), (1, 3), (2, 3)]
        for a, b in edges:
            x1, y1, _ = nodes[a]
            x2, y2, _ = nodes[b]
            draw.line([(x1, y1), (x2, y2)], fill=ink, width=7)
        for nx, ny, col in nodes:
            draw.ellipse([nx - 95, ny - 95, nx + 95, ny + 95], fill="#FFFFFF", outline=col, width=10)
            draw.ellipse([nx - 22, ny - 22, nx + 22, ny + 22], fill=col)

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    img.save(output_path, "PNG")
    return output_path


def _render_fallback_frame(
    segment: Dict[str, Any],
    prompt: str,
    output_path: str,
    width: int = 1920,
    height: int = 1080,
) -> str:
    """Create a clean 1920x1080 whiteboard placeholder PNG if Cloudflare AI is unavailable."""
    frame_type = (segment.get("frame_type") or "B").upper()
    bg_color = (255, 255, 255) if frame_type in ("A", "C") else (232, 236, 228)
    img = Image.new("RGB", (width, height), bg_color)
    draw = ImageDraw.Draw(img)

    accents = segment.get("beat_accent_colors") or ["#4A90E2"]
    accent_hex = accents[0] if accents else "#4A90E2"
    draw.rectangle([40, 40, width - 40, height - 40], outline=accent_hex, width=6)

    font_path = _get_font_path()
    title_font = ImageFont.truetype(font_path, 48) if font_path else ImageFont.load_default()
    body_font = ImageFont.truetype(font_path, 30) if font_path else ImageFont.load_default()

    seg_id = segment.get("id", "?")
    shot = segment.get("shot", "")
    draw.text((90, 90), f"SEGMENT {seg_id}  [{frame_type} / {shot}]", fill="#1F2937", font=title_font)

    action = segment.get("scene_action") or prompt
    words = action.split()
    lines: List[str] = []
    cur: List[str] = []
    for w in words:
        cur.append(w)
        if len(" ".join(cur)) > 72:
            lines.append(" ".join(cur[:-1]))
            cur = [w]
    if cur:
        lines.append(" ".join(cur))

    y = 200
    for line in lines[:12]:
        draw.text((90, y), line, fill="#374151", font=body_font)
        y += 46

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    img.save(output_path, "PNG")
    return output_path


def generate_segment_image(
    script: Dict[str, Any],
    segment: Dict[str, Any],
    images_dir: Path,
    img_gen: Optional[CloudflareImageGenerator] = None,
    force: bool = False,
) -> Dict[str, Any]:
    """Generate a single 1920x1080 PNG numbered by segment ID (e.g., 001.png)."""
    seg_id = int(segment["id"])
    images_dir.mkdir(parents=True, exist_ok=True)
    png_path = images_dir / f"{seg_id:03d}.png"
    prompt = build_segment_image_prompt(script, segment)

    if not force and png_path.exists() and png_path.stat().st_size > 1000:
        return {
            "id": seg_id,
            "filename": png_path.name,
            "path": str(png_path),
            "prompt": prompt,
            "source": "cached",
        }

    frame_type = (segment.get("frame_type") or "B").upper()
    if frame_type == "A":
        _render_type_a_whiteboard(script, segment, str(png_path))
        return {
            "id": seg_id,
            "filename": png_path.name,
            "path": str(png_path),
            "prompt": prompt,
            "source": "local_whiteboard",
        }

    generator = img_gen or CloudflareImageGenerator()
    source = "cloudflare"
    if generator.accounts:
        tmp_jpg = images_dir / f".tmp_{seg_id:03d}.jpg"
        res = generator.generate_image(prompt, str(tmp_jpg), force=True)
        if res and os.path.exists(res):
            with Image.open(res) as im:
                im.convert("RGB").save(png_path, "PNG")
            try:
                os.remove(res)
            except OSError:
                pass
        else:
            source = "fallback"
            _render_fallback_frame(segment, prompt, str(png_path))
    else:
        source = "fallback"
        _render_fallback_frame(segment, prompt, str(png_path))

    return {
        "id": seg_id,
        "filename": png_path.name,
        "path": str(png_path),
        "prompt": prompt,
        "source": source,
    }


def _apply_pronunciation(text: str, pronunciations: List[Dict[str, str]]) -> str:
    out = text
    for item in pronunciations or []:
        word = (item.get("word") or "").strip()
        say_as = (item.get("say_as") or "").strip()
        if word and say_as:
            out = re.sub(rf"\b{re.escape(word)}\b", say_as, out)
    return out


def _append_silence_to_wav(wav_path: str, pause_ms: int) -> float:
    """Append trailing silence (ms) to a 24kHz 16-bit mono WAV and return total duration in seconds."""
    with wave.open(wav_path, "rb") as wf:
        params = wf.getparams()
        frames = wf.readframes(wf.getnframes())

    if pause_ms > 0:
        silence_samples = int(params.framerate * (pause_ms / 1000.0))
        silence_bytes = b"\x00" * (silence_samples * params.nchannels * params.sampwidth)
        frames = frames + silence_bytes
        with wave.open(wav_path, "wb") as wf:
            wf.setparams(params)
            wf.writeframes(frames)

    total_frames = len(frames) // (params.nchannels * params.sampwidth)
    return total_frames / float(params.framerate)


def _format_srt_time(seconds: float) -> str:
    ms = max(0, int(round(seconds * 1000)))
    h = ms // 3600000
    m = (ms % 3600000) // 60000
    s = (ms % 60000) // 1000
    rem = ms % 1000
    return f"{h:02d}:{m:02d}:{s:02d},{rem:03d}"


def _format_chapter_time(seconds: float) -> str:
    total_s = max(0, int(seconds))
    h = total_s // 3600
    m = (total_s % 3600) // 60
    s = total_s % 60
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def _strip_tts_tags_for_subtitles(text: str) -> str:
    cleaned = re.sub(r"<[^>]+>", "", text or "")
    return re.sub(r"\s+", " ", cleaned).strip()


def _escape_drawtext(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace("%", "\\%")
    )


def _overlay_xy(position: str) -> Tuple[str, str]:
    pos_map = {
        "top_left": ("60", "55"),
        "top_center": ("(w-text_w)/2", "55"),
        "top_right": ("w-text_w-60", "55"),
        "center": ("(w-text_w)/2", "(h-text_h)/2"),
        "bottom_left": ("60", "h-text_h-70"),
        "bottom_center": ("(w-text_w)/2", "h-text_h-70"),
        "bottom_right": ("w-text_w-60", "h-text_h-70"),
        "near_subject": ("(w-text_w)/2", "110"),
    }
    return pos_map.get(position or "top_center", ("(w-text_w)/2", "55"))


def _overlay_color_hex(color: str) -> str:
    return {
        "black": "0x111827",
        "red": "0xD9534F",
        "blue": "0x4A90E2",
        "amber": "0xE6A141",
        "white": "0xFFFFFF",
    }.get((color or "black").lower(), "0x111827")


def _build_segment_vf(segment: Dict[str, Any], duration: float, fps: int = 30) -> str:
    """Build FFmpeg video filter for motion, transition_in, and timed overlays."""
    total_frames = max(1, int(math.ceil(duration * fps)))
    motion = segment.get("motion") or {}
    m_type = motion.get("type") or "static"
    intensity = motion.get("intensity") or "subtle"

    zoom_step = {"subtle": 0.0005, "medium": 0.0011, "strong": 0.0018}.get(intensity, 0.0005)
    max_zoom = {"subtle": 1.06, "medium": 1.12, "strong": 1.20}.get(intensity, 1.06)

    if m_type in ("zoom_in", "snap_zoom"):
        z_expr = f"min(zoom+{zoom_step},{max_zoom})"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif m_type == "zoom_out":
        z_expr = f"if(lte(on,1),{max_zoom},max(1.0,zoom-{zoom_step}))"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif m_type == "pan_left":
        z_expr = "1.08"
        x_expr = f"(iw-iw/zoom)*(1-on/{total_frames})"
        y_expr = "ih/2-(ih/zoom/2)"
    elif m_type == "pan_right":
        z_expr = "1.08"
        x_expr = f"(iw-iw/zoom)*(on/{total_frames})"
        y_expr = "ih/2-(ih/zoom/2)"
    elif m_type == "pan_up":
        z_expr = "1.08"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = f"(ih-ih/zoom)*(1-on/{total_frames})"
    elif m_type == "pan_down":
        z_expr = "1.08"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = f"(ih-ih/zoom)*(on/{total_frames})"
    elif m_type == "shake_zoom":
        z_expr = "1.10"
        x_expr = "iw/2-(iw/zoom/2)+8*sin(on*0.8)"
        y_expr = "ih/2-(ih/zoom/2)+6*cos(on*0.9)"
    else:
        z_expr = "1.0"
        x_expr = "0"
        y_expr = "0"

    filters: List[str] = [
        "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:white",
        f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={total_frames}:s=1920x1080:fps={fps}",
    ]

    transition_in = segment.get("transition_in") or "cut"
    if transition_in in ("crossfade", "dip_to_white"):
        color = "white" if transition_in == "dip_to_white" else "black"
        filters.append(f"fade=t=in:st=0:d=0.25:color={color}")
    elif transition_in == "flash_red":
        filters.append("drawbox=x=0:y=0:w=iw:h=ih:color=red@0.35:t=fill:enable='between(t,0,0.14)'")

    font_path = _get_font_path()
    font_arg = f":fontfile='{font_path}'" if font_path else ""

    for ov in segment.get("overlays") or []:
        text = (ov.get("text") or "").strip()
        if not text:
            continue
        start_t = max(0.0, (float(ov.get("start_pct", 0)) / 100.0) * duration)
        end_t = max(start_t + 0.2, (float(ov.get("end_pct", 100)) / 100.0) * duration)
        x_pos, y_pos = _overlay_xy(ov.get("position") or "top_center")
        fg_color = _overlay_color_hex(ov.get("color") or "black")
        box_color = "0xFFFFFF@0.88" if fg_color != "0xFFFFFF" else "0x111827@0.82"
        escaped = _escape_drawtext(text)
        filters.append(
            f"drawtext=text='{escaped}'{font_arg}:fontsize=44:fontcolor={fg_color}"
            f":box=1:boxcolor={box_color}:boxborderw=14"
            f":x={x_pos}:y={y_pos}:enable='between(t,{start_t:.3f},{end_t:.3f})'"
        )

    filters.append("format=yuv420p")
    return ",".join(filters)


def build_cartoon_video_from_images(
    script: Dict[str, Any],
    project_slug: str,
    progress_cb: Optional[Callable[[str, int, int], None]] = None,
) -> Dict[str, Any]:
    """Generate Gemini 3.8 Flash TTS audio per segment, pair with numbered images, and render MP4."""
    project_dir = OUTPUT_ROOT / project_slug
    images_dir = project_dir / "images"
    audio_dir = project_dir / "audio"
    clips_dir = project_dir / "clips"
    audio_dir.mkdir(parents=True, exist_ok=True)
    clips_dir.mkdir(parents=True, exist_ok=True)

    segments = script.get("segments") or []
    if not segments:
        raise ValueError("No segments found in script.")

    missing = [int(s["id"]) for s in segments if not (images_dir / f"{int(s['id']):03d}.png").exists()]
    if missing:
        raise FileNotFoundError(
            f"Missing generated images for segment IDs: {missing[:10]}"
            + ("..." if len(missing) > 10 else "")
        )

    tts_cfg = script.get("tts_config") or {}
    tts_model = tts_cfg.get("model") or "gemini-3.8-flash-tts"
    voice_name = tts_cfg.get("voice_name") or "Charon"
    baseline_style = tts_cfg.get("baseline_style") or (
        "warm, curious documentary narrator, conversational medium pace"
    )
    pronunciations = tts_cfg.get("pronunciation") or []

    tts = GeminiTTS(
        output_dir=str(audio_dir),
        model=tts_model,
        voice_name=voice_name,
        style=baseline_style,
        language_code="en-US",
    )

    total = len(segments)
    clip_paths: List[Path] = []
    srt_entries: List[str] = []
    chapters: List[str] = []
    cursor_sec = 0.0

    for idx, seg in enumerate(segments, start=1):
        seg_id = int(seg["id"])
        raw_text = seg.get("text") or ""
        tts_text = _apply_pronunciation(raw_text, pronunciations)
        seg_style = seg.get("tts_style") or baseline_style
        pause_ms = int(seg.get("pause_after_ms", 250) or 0)

        if progress_cb:
            progress_cb(f"Generating Gemini TTS audio for segment {seg_id} ({idx}/{total})...", idx, total * 2)

        wav_path = tts.generate_audio(
            segment_id=seg_id,
            text=tts_text,
            style=seg_style,
            voice_name=voice_name,
            language_code="en-US",
        )
        seg_duration = _append_silence_to_wav(wav_path, pause_ms)

        if seg.get("chapter"):
            chapters.append(f"{_format_chapter_time(cursor_sec)} {seg['chapter']}")

        sub_text = _strip_tts_tags_for_subtitles(raw_text)
        if sub_text:
            srt_entries.append(
                f"{len(srt_entries) + 1}\n"
                f"{_format_srt_time(cursor_sec)} --> {_format_srt_time(cursor_sec + seg_duration)}\n"
                f"{sub_text}\n"
            )
        cursor_sec += seg_duration

        img_path = images_dir / f"{seg_id:03d}.png"
        clip_path = clips_dir / f"{seg_id:03d}.mp4"
        vf = _build_segment_vf(seg, seg_duration)

        if progress_cb:
            progress_cb(f"Rendering clip for segment {seg_id} ({idx}/{total})...", total + idx, total * 2)

        cmd = [
            "ffmpeg",
            "-y",
            "-loop",
            "1",
            "-i",
            str(img_path),
            "-i",
            str(wav_path),
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            str(GEMINI_TTS_RATE),
            "-ac",
            str(GEMINI_TTS_CHANNELS),
            "-t",
            f"{seg_duration:.3f}",
            "-shortest",
            str(clip_path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg failed on segment {seg_id}: {proc.stderr[-500:]}")
        clip_paths.append(clip_path)

    concat_list_path = project_dir / "concat_list.txt"
    with open(concat_list_path, "w", encoding="utf-8") as f:
        for cp in clip_paths:
            f.write(f"file '{cp.resolve()}'\n")

    final_video_path = project_dir / f"{project_slug}.mp4"
    concat_cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_list_path),
        "-c",
        "copy",
        str(final_video_path),
    ]
    proc = subprocess.run(concat_cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg concat failed: {proc.stderr[-500:]}")

    srt_path = project_dir / f"{project_slug}.srt"
    srt_path.write_text("\n".join(srt_entries), encoding="utf-8")

    chapters_path = project_dir / f"{project_slug}_chapters.txt"
    chapters_path.write_text("\n".join(chapters), encoding="utf-8")

    meta_path = project_dir / "video_metadata.json"
    meta_path.write_text(
        json.dumps(
            {
                "title": script.get("title") or (script.get("video_meta") or {}).get("title") or project_slug,
                "video_meta": script.get("video_meta") or {},
                "shorts_ideas": script.get("shorts_ideas") or [],
                "fact_check": script.get("fact_check") or [],
                "total_duration_sec": round(cursor_sec, 2),
                "total_segments": total,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    return {
        "project_slug": project_slug,
        "video_url": f"/output/{project_slug}/{final_video_path.name}",
        "srt_url": f"/output/{project_slug}/{srt_path.name}",
        "chapters_url": f"/output/{project_slug}/{chapters_path.name}",
        "metadata_url": f"/output/{project_slug}/{meta_path.name}",
        "total_duration_sec": round(cursor_sec, 2),
        "total_segments": total,
    }

