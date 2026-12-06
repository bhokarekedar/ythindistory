"""Independent End-to-End Orchestrator for 9:16 English Shadowing Reels.

Completely decoupled from the 16:9 YouTube lesson pipeline (`pipeline.py`).
Uses `reels_config.json`, `reels_schema.py`, and `reels_renderer.py`.
"""

import copy
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional

from shadowing_pipeline.core.audio_provider import AudioProvider
from shadowing_pipeline.core.reels_renderer import ReelsRenderer
from shadowing_pipeline.core.reels_schema import ReelScript, parse_and_validate_reel_script
from shadowing_pipeline.core.timeline import TimelineBuilder

logger = logging.getLogger("shadowing_pipeline.reels_pipeline")
PACKAGE_DIR = Path(__file__).resolve().parent.parent


def _apply_voice_settings(voices_cfg: Dict[str, Any], settings: Optional[Dict[str, Any]]) -> None:
    """Applies script-level voice and speed overrides to a voices config dict."""
    if not isinstance(settings, dict):
        return
    if "voices" in settings and isinstance(settings["voices"], dict):
        for role, v_data in settings["voices"].items():
            if isinstance(v_data, dict):
                voices_cfg.setdefault(role, {}).update(v_data)
    if "voice_teacher" in settings:
        voices_cfg.setdefault("teacher", {})["voice_id"] = settings["voice_teacher"]
    if "voice_speaker_a" in settings:
        voices_cfg.setdefault("speaker_a", {})["voice_id"] = settings["voice_speaker_a"]
    if "voice_speaker_b" in settings:
        voices_cfg.setdefault("speaker_b", {})["voice_id"] = settings["voice_speaker_b"]
    if "speed_speaker_a" in settings:
        try:
            voices_cfg.setdefault("speaker_a", {})["speed"] = float(settings["speed_speaker_a"])
        except (ValueError, TypeError):
            pass
    if "speed_speaker_b" in settings:
        try:
            voices_cfg.setdefault("speaker_b", {})["speed"] = float(settings["speed_speaker_b"])
        except (ValueError, TypeError):
            pass
    if "speed" in settings:
        try:
            spd = float(settings["speed"])
            if "voices" not in settings and "speed_speaker_a" not in settings and "speed_speaker_b" not in settings:
                for role_cfg in voices_cfg.values():
                    if isinstance(role_cfg, dict):
                        role_cfg["speed"] = spd
            else:
                voices_cfg.setdefault("teacher", {})["speed"] = spd
        except (ValueError, TypeError):
            pass


def _slugify(text: str) -> str:
    cleaned = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in text.strip())
    return cleaned.strip("_") or "reel"


class ReelsPipeline:
    """Standalone pipeline for 9:16 vertical English shadowing Reels."""

    def __init__(
        self,
        config_path: Optional[str] = None,
        custom_tts: Optional[Callable[[str, str], str]] = None,
        custom_transcribe: Optional[Callable[[str], List[Dict]]] = None,
    ):
        cfg_p = Path(config_path) if config_path else (PACKAGE_DIR / "config" / "reels_config.json")
        self.config: Dict[str, Any] = {}
        if cfg_p.exists():
            with open(cfg_p, "r", encoding="utf-8") as f:
                self.config = json.load(f)

        self.audio_provider = AudioProvider(
            custom_tts=custom_tts, custom_transcribe=custom_transcribe
        )
        self.timeline_builder = TimelineBuilder(self.audio_provider, config=self.config)
        self.renderer = ReelsRenderer(config=self.config)

    def run(
        self,
        script_input: dict | str,
        output_dir: str = "output/reels",
        resume: bool = True,
        auto_upload: bool = False,
        privacy: str = "private",
        progress_callback: Optional[Callable[[int, int, float], None]] = None,
    ) -> Dict[str, Any]:
        """Validates a ReelScript (or batch) and renders 9:16 MP4s + metadata."""
        out_path = Path(output_dir).resolve()
        out_path.mkdir(parents=True, exist_ok=True)

        if isinstance(script_input, str):
            if script_input.strip().startswith("{"):
                raw_dict = json.loads(script_input)
            else:
                with open(script_input, "r", encoding="utf-8") as f:
                    raw_dict = json.load(f)
        else:
            raw_dict = copy.deepcopy(script_input)

        reels_list, top_settings, warnings = parse_and_validate_reel_script(raw_dict)
        for w in warnings:
            logger.warning(w)

        base_voices = copy.deepcopy(self.timeline_builder.voices_config)
        _apply_voice_settings(base_voices, top_settings)

        reels_cfg = self.config.get("reels", {})
        default_max_dur = float(reels_cfg.get("max_duration_seconds", 60.0))

        rendered_paths: List[str] = []
        metadata_paths: List[str] = []
        durations: List[float] = []
        youtube_uploads: List[Dict[str, Any]] = []
        youtube_urls: List[str] = []
        youtube_errors: List[str] = []
        total = len(reels_list)

        for idx, reel in enumerate(reels_list, start=1):
            if progress_callback:
                progress_callback(idx - 1, total, ((idx - 1) / total) * 100.0)

            reel_voices = copy.deepcopy(base_voices)
            _apply_voice_settings(reel_voices, reel.settings)
            self.timeline_builder.voices_config = reel_voices

            from shadowing_pipeline.core.audio_provider import get_tts_provider, map_to_gemini_voice, map_to_kokoro_voice
            active_provider = get_tts_provider()
            voice_assignments = {}
            for r_name in ("teacher", "speaker_a", "speaker_b"):
                r_cfg = reel_voices.get(r_name, {})
                raw_vid = r_cfg.get("voice_id", r_name)
                resolved_vid = (
                    map_to_kokoro_voice(raw_vid)[0]
                    if active_provider == "kokoro"
                    else map_to_gemini_voice(raw_vid)[0]
                )
                voice_assignments[r_name] = {
                    "configured": raw_vid,
                    "resolved": resolved_vid,
                    "speed": float(r_cfg.get("speed", 0.8)),
                }
            print(
                f"🎙️ [Reels {idx}/{total}] Voice assignments ({active_provider}): "
                + ", ".join(f"{k}={v['resolved']}@{v['speed']}x" for k, v in voice_assignments.items()),
                flush=True,
            )

            slug = _slugify(reel.title)
            stem = f"reel_{idx:02d}_{slug}"
            mp4_path = out_path / f"{stem}.mp4"
            meta_path = out_path / f"{stem}.json"
            caption_path = out_path / f"{stem}_caption.txt"

            script_proxy = SimpleNamespace(title=reel.title, segments=reel.segments)
            print(f"🎙️ [Reels {idx}/{total}] Audio is generating for '{reel.title}'...", flush=True)
            events = self.timeline_builder.build_timeline(script_proxy, preview=False)
            total_dur = events[-1].end_time if events else 0.0
            durations.append(round(total_dur, 2))
            print(f"✅ [Reels {idx}/{total}] Audio ready ({total_dur:.1f}s).", flush=True)

            max_dur = float(reel.max_duration_seconds or default_max_dur)
            if total_dur > max_dur:
                logger.warning(
                    "Reel '%s' duration (%.1fs) exceeds target max %.1fs.",
                    reel.title,
                    total_dur,
                    max_dur,
                )

            if resume and mp4_path.exists() and mp4_path.stat().st_size > 0:
                logger.info("Resume: skipping existing Reel %s", mp4_path)
                print(f"⏭️ [Reels {idx}/{total}] Using existing video: {mp4_path}", flush=True)
                rendered_paths.append(str(mp4_path))
            else:
                print(f"🎬 [Reels {idx}/{total}] Video is generating ({mp4_path.name})...", flush=True)
                self.renderer.set_scenario(reel.scenario)
                res = self.renderer.render_reel(
                    hook_text=reel.hook_text,
                    events=events,
                    out_path=mp4_path,
                    end_text=reel.end_text,
                )
                print(f"✅ [Reels {idx}/{total}] Video generated: {mp4_path}", flush=True)
                if res:
                    rendered_paths.append(res)

            # Export per-Reel social metadata & caption
            speaker_timeline = [
                {
                    "segment_id": ev.segment_id,
                    "speaker": ev.speaker,
                    "voice": ev.voice,
                    "speed": ev.speed,
                    "start": ev.start_time,
                    "end": ev.end_time,
                    "text": ev.text,
                }
                for ev in events
                if ev.type == "speech"
            ]
            meta_payload = {
                "title": reel.title,
                "hook_text": reel.hook_text,
                "scenario": reel.scenario,
                "caption": reel.caption or "",
                "hashtags": reel.hashtags,
                "duration_seconds": round(total_dur, 2),
                "aspect_ratio": "9:16",
                "video_path": str(mp4_path),
                "tts_provider": active_provider,
                "voice_assignments": voice_assignments,
                "speaker_timeline": speaker_timeline,
            }
            meta_path.write_text(json.dumps(meta_payload, indent=2), encoding="utf-8")
            metadata_paths.append(str(meta_path))

            caption_parts = []
            if reel.caption:
                caption_parts.append(reel.caption.strip())
            if reel.hashtags:
                caption_parts.append(" ".join(reel.hashtags))
            caption_path.write_text("\n\n".join(caption_parts), encoding="utf-8")

            # Build YouTube Shorts metadata JSON and auto-upload if enabled
            if auto_upload and mp4_path.exists():
                yt_meta = copy.deepcopy(reel.youtube) if isinstance(reel.youtube, dict) else {}
                yt_meta.setdefault("title", f"{reel.title} #shorts"[:100])
                default_desc = "\n\n".join(caption_parts) if caption_parts else reel.hook_text
                if "#shorts" not in default_desc.lower():
                    default_desc = f"{default_desc}\n\n#shorts".strip()
                yt_meta.setdefault("description", default_desc)
                yt_meta.setdefault(
                    "tags",
                    [h.lstrip("#").lower() for h in (reel.hashtags or [])] or ["english shadowing", "shorts"],
                )
                yt_meta.setdefault("category", "Education")
                yt_meta.setdefault("language", "en")
                yt_meta.setdefault("made_for_kids", False)

                yt_meta_path = out_path / f"{stem}_yt_metadata.json"
                yt_meta_path.write_text(json.dumps(yt_meta, indent=2), encoding="utf-8")

                try:
                    from shadowing_pipeline.core.youtube_uploader import upload_to_youtube

                    logger.info("Uploading Reel '%s' to YouTube Shorts (%s)...", reel.title, privacy)
                    upload_res = upload_to_youtube(
                        video_path=str(mp4_path),
                        metadata_path=str(yt_meta_path),
                        privacy=privacy,
                        confirm=True,
                    )
                    youtube_uploads.append(upload_res)
                    if upload_res.get("video_url"):
                        youtube_urls.append(upload_res["video_url"])

                    # Clear all generated Reel files after successful YouTube upload
                    if upload_res.get("success"):
                        for artifact in (mp4_path, meta_path, caption_path, yt_meta_path):
                            artifact.unlink(missing_ok=True)
                        rendered_paths = [p for p in rendered_paths if p != str(mp4_path)]
                        metadata_paths = [p for p in metadata_paths if p != str(meta_path)]
                        logger.info("Cleaned up Reel files after YouTube upload: %s", stem)
                except Exception as up_err:
                    logger.error("YouTube Shorts upload failed for '%s': %s", reel.title, up_err)
                    youtube_errors.append(str(up_err))

            if progress_callback:
                progress_callback(idx, total, (idx / total) * 100.0)

        # Clean up intermediate audio cache to free disk space
        try:
            cache_dir = getattr(self.audio_provider, "cache_dir", None)
            if cache_dir and cache_dir.exists():
                for item in cache_dir.iterdir():
                    if item.is_file():
                        item.unlink(missing_ok=True)
                logger.info("Cleaned up audio cache: %s", cache_dir)
        except Exception as cleanup_err:
            logger.warning("Error during Reels audio cache cleanup: %s", cleanup_err)

        result: Dict[str, Any] = {
            "reels": rendered_paths,
            "metadata": metadata_paths,
            "durations": durations,
        }
        if youtube_uploads:
            result["youtube_upload"] = youtube_uploads[0] if len(youtube_uploads) == 1 else youtube_uploads
        if youtube_urls:
            result["youtube_url"] = youtube_urls[0] if len(youtube_urls) == 1 else youtube_urls
        if youtube_errors:
            result["youtube_upload_error"] = "; ".join(youtube_errors)
        return result

