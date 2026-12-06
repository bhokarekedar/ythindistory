import ffmpeg
import os
import wave
import contextlib
import tempfile
import shutil
import time

# ─────────────────────────────────────────────────────────────────────────────
# TARGET AUDIO SPEC
# Google TTS outputs 16kHz mono 16-bit PCM.
# We upsample to 48kHz stereo for broadcast compatibility.
# ─────────────────────────────────────────────────────────────────────────────
TARGET_RATE = 48000
TARGET_CHANNELS = 2
TARGET_SAMPWIDTH = 2  # 16-bit

# Minimum silence gap enforced between any two consecutive TTS segments.
# Ensures a natural human breath between sentences so speech never sounds rushed.
MIN_PAUSE_S = 0.30

# Maximum silence gap allowed between any two consecutive TTS segments.
# Preserves natural scene-change and dramatic pauses while preventing dead air.
MAX_PAUSE_S = 0.65

# Silence added after the last segment before audio ends.
TRAILING_SILENCE_S = 1.0


class AudioSynchronizer:
    def __init__(self, max_speed_change: float = 0.15, rewrite_threshold: float = 1.15):
        self.max_speed_change = max_speed_change
        self.rewrite_threshold = rewrite_threshold

    # ─────────────────────────────────────────────────────────────────────────
    # Utilities
    # ─────────────────────────────────────────────────────────────────────────

    def get_video_duration(self, video_path: str) -> float:
        import subprocess
        cmd = [
            "ffprobe", "-v", "error", "-show_entries",
            "format=duration", "-of",
            "default=noprint_wrappers=1:nokey=1", video_path
        ]
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        return float(result.stdout.strip())

    def get_audio_duration(self, audio_path: str) -> float:
        with contextlib.closing(wave.open(audio_path, "r")) as f:
            return f.getnframes() / float(f.getframerate())

    def _resample_wav_ffmpeg(self, input_path: str, output_path: str):
        """Resample a WAV to TARGET_RATE / stereo / 16-bit and strip silence. Called once per segment."""
        (
            ffmpeg
            .input(input_path)
            .audio
            # Strip silence from the beginning
            .filter("silenceremove", start_periods=1, start_threshold="-50dB")
            # Reverse, strip silence from the 'end' (now beginning), and reverse back
            .filter("areverse")
            .filter("silenceremove", start_periods=1, start_threshold="-50dB")
            .filter("areverse")
            .filter("aresample", TARGET_RATE)
            .filter("aformat", sample_fmts="s16", channel_layouts="stereo")
            .output(output_path, ar=TARGET_RATE, ac=TARGET_CHANNELS)
            .run(quiet=True, overwrite_output=True)
        )

    def _silence_bytes(self, n_frames: int) -> bytes:
        return b"\x00" * (n_frames * TARGET_CHANNELS * TARGET_SAMPWIDTH)

    def _apply_watermarks(self, v_stream, settings, watermark_path="/Users/kedarbhokare/Desktop/code/ytstoryhindiautomation/backend/intro/watermark.png"):
        """Helper to apply the watermark to an ffmpeg video stream at multiple corners."""
        if not settings:
            return v_stream
            
        corners = {
            "topLeft": getattr(settings, "topLeft", None),
            "topRight": getattr(settings, "topRight", None),
            "bottomLeft": getattr(settings, "bottomLeft", None),
            "bottomRight": getattr(settings, "bottomRight", None)
        }
        
        enabled_corners = [(pos, corner) for pos, corner in corners.items() if corner and corner.enabled]
        if not enabled_corners:
            return v_stream
            
        wm_input = ffmpeg.input(watermark_path, loop=1)
        splits = wm_input.split() if len(enabled_corners) > 1 else [wm_input]
        
        for i, (position, corner) in enumerate(enabled_corners):
            wm = splits[i].filter('scale', w=corner.size, h='-1')
            main_w, main_h = "main_w", "main_h"
            
            # Determine coordinates
            if position == "topLeft":
                x, y = corner.offsetX, corner.offsetY
            elif position == "topRight":
                x, y = f"{main_w}-overlay_w-{corner.offsetX}", corner.offsetY
            elif position == "bottomLeft":
                x, y = corner.offsetX, f"{main_h}-overlay_h-{corner.offsetY}"
            elif position == "bottomRight":
                x, y = f"{main_w}-overlay_w-{corner.offsetX}", f"{main_h}-overlay_h-{corner.offsetY}"
                
            v_stream = ffmpeg.overlay(v_stream, wm, x=x, y=y, shortest=1)
            
        return v_stream

    def _apply_anti_copyright_shield(
        self,
        v_stream,
        is_flipped: bool = True,
        zoom_level: float = 1.08,
        use_blur_canvas: bool = False,
        clip_duration: float = 0.0,
        zoom_in: bool = True,
        hide_bottom_subs: bool = False,
        pan_dir: int = 1,
        apply_vignette: bool = False,
    ):
        """
        Applies a multi-layered visual transform to defeat YouTube Content ID automated fingerprinting:
        1. Full-bleed 1280x720 framing (or blurred canvas if use_blur_canvas=True).
        2. Smooth Ken Burns Zoom + Subtle Horizontal Pan (when clip_duration > 0):
           Continuous 1.06x <-> 1.16x zoom with alternating left/right pan.
           When hide_bottom_subs=True, uses 1.12x <-> 1.22x zoom and shifts crop Y upward (0.20).
        3. Optional Horizontal Flip (hflip) when no on-screen text is present.
        4. Color & Luminance Grading + Dynamic Film Grain Noise.
        """
        if use_blur_canvas:
            if clip_duration > 0.0:
                v_stream = v_stream.filter("fps", fps=30, round="near").filter("settb", "AVTB")
            split = v_stream.split()
            bg = split[0]
            fg = split[1]

            # Background: stretched and blurred
            bg = bg.filter("scale", 1280, 720).filter("setsar", 1)
            bg = bg.filter("boxblur", 25, 5).filter("eq", brightness=-0.08, contrast=0.95)

            if clip_duration > 0.0:
                d_safe = max(0.1, float(clip_duration))
                base_z = 1.12 if hide_bottom_subs else 1.06
                zoom_expr = (
                    f"{base_z:.2f}+0.10*(t/{d_safe:.3f})"
                    if zoom_in
                    else f"{base_z + 0.10:.2f}-0.10*(t/{d_safe:.3f})"
                )
                x_expr = (
                    f"(iw-1050)*(0.35+0.30*(t/{d_safe:.3f}))"
                    if pan_dir >= 0
                    else f"(iw-1050)*(0.65-0.30*(t/{d_safe:.3f}))"
                )
                y_expr = "(ih-590)*0.20" if hide_bottom_subs else "(ih-590)/2"
                fg = (
                    fg.filter("scale", 1050, 590, force_original_aspect_ratio="increase")
                    .filter("crop", 1050, 590)
                    .filter("scale", w=f"iw*({zoom_expr})", h=-2, eval="frame")
                    .filter("crop", 1050, 590, x_expr, y_expr)
                )
            else:
                crop_ratio = round(1.0 / zoom_level, 4)
                y_expr = "(in_h-out_h)*0.20" if hide_bottom_subs else "(in_h-out_h)/2"
                fg = fg.filter("crop", f"in_w*{crop_ratio}", f"in_h*{crop_ratio}", "(in_w-out_w)/2", y_expr)
                fg = fg.filter("scale", 1050, 590)

            if is_flipped:
                fg = fg.filter("hflip")
            fg = fg.filter("eq", contrast=1.03, brightness=0.01, saturation=1.05)
            fg = fg.filter("noise", c0s=6, allf="t+u")
            fg = fg.filter("setsar", 1)

            # Center overlay
            v_stream = ffmpeg.overlay(bg, fg, x="(W-w)/2", y="(H-h)/2", shortest=1)
        else:
            if clip_duration > 0.0:
                d_safe = max(0.1, float(clip_duration))
                base_z = 1.12 if hide_bottom_subs else 1.06
                zoom_expr = (
                    f"{base_z:.2f}+0.10*(t/{d_safe:.3f})"
                    if zoom_in
                    else f"{base_z + 0.10:.2f}-0.10*(t/{d_safe:.3f})"
                )
                x_expr = (
                    f"(iw-1280)*(0.35+0.30*(t/{d_safe:.3f}))"
                    if pan_dir >= 0
                    else f"(iw-1280)*(0.65-0.30*(t/{d_safe:.3f}))"
                )
                y_expr = "(ih-720)*0.20" if hide_bottom_subs else "(ih-720)/2"
                v_stream = (
                    v_stream.filter("fps", fps=30, round="near")
                    .filter("settb", "AVTB")
                    .filter("scale", 1280, 720, force_original_aspect_ratio="increase")
                    .filter("crop", 1280, 720)
                    .filter("scale", w=f"iw*({zoom_expr})", h=-2, eval="frame")
                    .filter("crop", 1280, 720, x_expr, y_expr)
                    .filter("setsar", 1)
                )
            else:
                crop_ratio = round(1.0 / zoom_level, 4)
                y_expr = "(in_h-out_h)*0.20" if hide_bottom_subs else "(in_h-out_h)/2"
                v_stream = v_stream.filter("crop", f"in_w*{crop_ratio}", f"in_h*{crop_ratio}", "(in_w-out_w)/2", y_expr)
                v_stream = v_stream.filter("scale", 1280, 720).filter("setsar", 1)
            if is_flipped:
                v_stream = v_stream.filter("hflip")
            v_stream = v_stream.filter("eq", contrast=1.03, brightness=0.01, saturation=1.05)
            v_stream = v_stream.filter("noise", c0s=6, allf="t+u")
        if apply_vignette:
            v_stream = v_stream.filter("vignette", angle="PI/5")
        return v_stream

    def _get_h264_encode_kwargs(self) -> dict:
        """Returns hardware-accelerated h264_videotoolbox kwargs on Apple Silicon, with libx264 fallback."""
        cached = getattr(self, "_cached_h264_kwargs", None)
        if cached is not None:
            return cached
        try:
            import subprocess
            res = subprocess.run(
                ["ffmpeg", "-hide_banner", "-encoders"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=3,
            )
            if "h264_videotoolbox" in (res.stdout or ""):
                self._cached_h264_kwargs = {"vcodec": "h264_videotoolbox", "video_bitrate": "8M"}
                return self._cached_h264_kwargs
        except Exception:
            pass
        self._cached_h264_kwargs = {"vcodec": "libx264", "crf": "18", "preset": "fast"}
        return self._cached_h264_kwargs

    # ─────────────────────────────────────────────────────────────────────────
    # Step 0: Compute audio timeline
    # This is the KEY fix — compute WHERE each sentence starts in the output
    # audio, enforcing minimum pauses so sentences never run together.
    # ─────────────────────────────────────────────────────────────────────────

    def _compute_audio_timeline(self, segments: list, job_dir: str) -> list:
        """
        Returns an augmented segment list with two new fields per segment:
          - audio_start:  exact second in the output WAV where TTS begins
          - audio_end:    exact second where TTS ends (audio_start + tts_dur)
          - tts_dur:      actual duration of the TTS WAV file

        Placement rules:
          1. First segment: starts at its original start time (no shift).
          2. Each subsequent segment: starts at
               max(seg.original_start, prev_audio_end + MIN_PAUSE_S)
             This means:
               - If TTS was SHORT (narrator spoke fast): original timing preserved.
               - If TTS was LONG (ran over): next sentence is pushed to after
                 prev TTS ends + minimum pause. Never overlapping. Never rushing.

        This timeline drives BOTH the audio WAV and the video timeline — they
        are always in sync because they share the same start/end times.
        """
        resampled_dir = os.path.join(job_dir, "resampled_wavs")
        os.makedirs(resampled_dir, exist_ok=True)

        timeline = []
        prev_audio_end = 0.0

        for i, seg in enumerate(segments):
            seg_id = seg.get("id", i)
            src = seg["audio_path"]
            dst = os.path.join(resampled_dir, f"{seg_id:04d}_48k.wav")

            # Resample once (cached)
            if not os.path.exists(dst):
                self._resample_wav_ffmpeg(src, dst)

            with contextlib.closing(wave.open(dst, "r")) as f:
                tts_dur = f.getnframes() / float(f.getframerate())

            # Compute placement
            if i == 0:
                # Cap initial silence to 0.5s. If the first few segments were deleted by the LLM 
                # (e.g., intro music text), we don't want 8 seconds of silence at the start of the video.
                audio_start = min(seg["start"], 0.5)
            else:
                # Respect original timing but enforce MIN and MAX pauses to keep pacing tight and natural
                desired_start = max(seg["start"], prev_audio_end + MIN_PAUSE_S)
                audio_start = min(desired_start, prev_audio_end + MAX_PAUSE_S)

            audio_end = audio_start + tts_dur
            prev_audio_end = audio_end

            entry = dict(seg)
            entry["audio_start"] = audio_start
            entry["audio_end"] = audio_end
            entry["tts_dur"] = tts_dur
            entry["resampled_path"] = dst
            timeline.append(entry)

            print(
                f"  [Timeline] Seg {seg_id}: orig=[{seg['start']:.2f}-{seg['end']:.2f}] "
                f"audio=[{audio_start:.2f}-{audio_end:.2f}] tts={tts_dur:.3f}s"
            )

        total_audio_dur = prev_audio_end + TRAILING_SILENCE_S
        print(f"  [Timeline] Total audio duration: {total_audio_dur:.2f}s")
        return timeline, total_audio_dur

    # ─────────────────────────────────────────────────────────────────────────
    # Step A: Build ONE continuous lossless WAV
    # ─────────────────────────────────────────────────────────────────────────

    def _build_audio_track(self, timeline: list, total_audio_dur: float, job_dir: str) -> str:
        """
        Builds a single WAV that spans the full output duration.

        Each TTS segment is placed at its computed audio_start sample position.
        Gaps between segments are clean silence (PCM zeros).

        Built entirely in pure Python bytearray math:
          - Zero FFmpeg encoding passes on the audio
          - Zero AAC chunk boundaries
          - Zero click/pop artifacts
          - Perfect silence in gaps = natural pause between sentences
        """
        total_frames = int(total_audio_dur * TARGET_RATE) + TARGET_RATE  # +1s overflow guard
        print(f"  [Audio] Building unified PCM track: {total_audio_dur:.1f}s @ {TARGET_RATE}Hz stereo...")

        # Allocate silence buffer
        pcm_buffer = bytearray(self._silence_bytes(total_frames))

        for entry in timeline:
            seg_id = entry.get("id", 0)
            dst = entry["resampled_path"]

            with contextlib.closing(wave.open(dst, "r")) as f:
                pcm = f.readframes(f.getnframes())

            start_frame = int(entry["audio_start"] * TARGET_RATE)
            byte_offset = start_frame * TARGET_CHANNELS * TARGET_SAMPWIDTH
            max_bytes = len(pcm_buffer) - byte_offset

            if max_bytes <= 0:
                print(f"  [Audio] WARNING: seg {seg_id} beyond buffer, skipping")
                continue

            write_pcm = pcm[:max_bytes] if len(pcm) > max_bytes else pcm
            pcm_buffer[byte_offset: byte_offset + len(write_pcm)] = write_pcm
            print(f"  [Audio] Seg {seg_id}: wrote {len(write_pcm)//4} frames at {entry['audio_start']:.3f}s")

        # Write final WAV
        audio_track_path = os.path.join(job_dir, "narrator_audio_track.wav")
        with wave.open(audio_track_path, "w") as out_wav:
            out_wav.setnchannels(TARGET_CHANNELS)
            out_wav.setsampwidth(TARGET_SAMPWIDTH)
            out_wav.setframerate(TARGET_RATE)
            out_wav.writeframes(bytes(pcm_buffer))

        print(f"  [Audio] DONE: {audio_track_path}")
        return audio_track_path

    # ─────────────────────────────────────────────────────────────────────────
    # Step B: Build the video-only timeline driven by audio timestamps
    # ─────────────────────────────────────────────────────────────────────────

    def _is_skipped(self, start: float, end: float, skip_intervals: list) -> bool:
        if not skip_intervals: return False
        for interval in skip_intervals:
            s = getattr(interval, 'start', interval.get('start', 0) if isinstance(interval, dict) else 0)
            e = getattr(interval, 'end', interval.get('end', 0) if isinstance(interval, dict) else 0)
            # True if there is ANY overlap between [start, end] and [s, e]
            if max(start, s) < min(end, e):
                return True
        return False

    @staticmethod
    def _parse_timestamp(ts) -> float:
        if isinstance(ts, (int, float)):
            return float(ts)
        if not ts or not isinstance(ts, str):
            return 0.0
        try:
            parts = ts.strip().replace(",", ".").split(":")
            if len(parts) == 3:
                return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
            elif len(parts) == 2:
                return int(parts[0]) * 60 + float(parts[1])
            return float(ts)
        except Exception:
            return 0.0

    def _build_cartoon_video_timeline(self, timeline: list, total_audio_dur: float,
                                      job_dir: str, watermark_settings=None,
                                      text_watermark_settings=None,
                                      watermark_path: str = None,
                                      text_watermark_path: str = None) -> str:
        """
        Channel 4: Cartoon Story Video Timeline Builder (100% AI Images).
        Renders every sequential scene segment from its generated AI image
        with dynamic zoom / Ken Burns motion synchronized to audio.
        """
        chunks_dir = os.path.join(job_dir, "video_chunks")
        os.makedirs(chunks_dir, exist_ok=True)
        concat_list_path = os.path.join(chunks_dir, "concat_video.txt")
        concat_lines = []
        chunk_idx = 0
        audio_cursor = 0.0
        last_valid_img = None

        for entry in timeline:
            p = entry.get("ai_image_path")
            if p and os.path.exists(p):
                last_valid_img = p
                break

        print(f"  [Video] 🎨 Building 100% Stick-Figure Cartoon Video Timeline ({len(timeline)} scenes)...")

        for i, entry in enumerate(timeline):
            seg_id = entry.get("id", i + 1)
            audio_start = entry["audio_start"]
            audio_end = entry["audio_end"]
            tts_dur = entry["tts_dur"]
            ai_img = entry.get("ai_image_path")

            if ai_img and os.path.exists(ai_img):
                last_valid_img = ai_img
            else:
                ai_img = last_valid_img

            # Check for silence gap before this segment
            gap_dur = audio_start - audio_cursor
            if gap_dur > 0.05 and last_valid_img:
                gap_chunk = os.path.join(chunks_dir, f"chunk_{chunk_idx:04d}_gap.mp4")
                if not os.path.exists(gap_chunk):
                    v = (
                        ffmpeg.input(last_valid_img, loop=1, t=gap_dur)
                        .filter("scale", 1920, 1080, force_original_aspect_ratio="increase")
                        .filter("crop", 1920, 1080)
                        .filter("setsar", 1)
                        .filter("fps", fps=30, round="near")
                        .filter("format", "yuv420p")
                    )
                    v = self._apply_watermarks(v, watermark_settings, watermark_path)
                    v = self._apply_watermarks(v, text_watermark_settings, text_watermark_path)
                    a = ffmpeg.input("anullsrc=channel_layout=stereo:sample_rate=48000", format="lavfi", t=gap_dur).audio
                    out = ffmpeg.output(v, a, gap_chunk, t=gap_dur, vcodec="libx264", acodec="aac", ac=2, ar=48000, pix_fmt="yuv420p", **{"crf": "18", "preset": "fast"})
                    ffmpeg.run(out, quiet=True, overwrite_output=True)
                escaped_fn = os.path.basename(gap_chunk).replace("'", "'\\''")
                concat_lines.append(f"file '{escaped_fn}'")
                chunk_idx += 1
                audio_cursor = audio_start

            # Render scene chunk: Pure static 16:9 YouTube Longform illustration with clean hard cuts
            chunk_path = os.path.join(chunks_dir, f"chunk_{chunk_idx:04d}_seg.mp4")
            if not os.path.exists(chunk_path):
                if ai_img and os.path.exists(ai_img):
                    v = (
                        ffmpeg.input(ai_img, loop=1, t=tts_dur)
                        .filter("scale", 1920, 1080, force_original_aspect_ratio="increase")
                        .filter("crop", 1920, 1080)
                        .filter("setsar", 1)
                        .filter("fps", fps=30, round="near")
                        .filter("format", "yuv420p")
                    )
                else:
                    v = (
                        ffmpeg.input(f"color=c=0x111827:s=1920x1080:d={tts_dur}:r=30", format="lavfi")
                        .filter("fps", fps=30, round="near")
                        .filter("format", "yuv420p")
                    )

                v = self._apply_watermarks(v, watermark_settings, watermark_path)
                v = self._apply_watermarks(v, text_watermark_settings, text_watermark_path)
                a = ffmpeg.input("anullsrc=channel_layout=stereo:sample_rate=48000", format="lavfi", t=tts_dur).audio
                out = ffmpeg.output(v, a, chunk_path, t=tts_dur, vcodec="libx264", acodec="aac", ac=2, ar=48000, pix_fmt="yuv420p", **{"crf": "18", "preset": "fast"})
                try:
                    ffmpeg.run(out, quiet=True, overwrite_output=True)
                except ffmpeg.Error as e:
                    err_msg = e.stderr.decode('utf8') if e.stderr else str(e)
                    print(f"  [Video] Error rendering cartoon chunk {chunk_idx}: {err_msg}")
                    raise

            escaped_fn = os.path.basename(chunk_path).replace("'", "'\\''")
            concat_lines.append(f"file '{escaped_fn}'")
            chunk_idx += 1
            audio_cursor = audio_end

        # Trailing silence gap handling
        trailing_dur = total_audio_dur - audio_cursor
        if trailing_dur > 0.05 and last_valid_img:
            chunk_path = os.path.join(chunks_dir, f"chunk_{chunk_idx:04d}_trail.mp4")
            if not os.path.exists(chunk_path):
                v = (
                    ffmpeg.input(last_valid_img, loop=1, t=trailing_dur)
                    .filter("scale", 1920, 1080, force_original_aspect_ratio="increase")
                    .filter("crop", 1920, 1080)
                    .filter("setsar", 1)
                    .filter("fps", fps=30, round="near")
                    .filter("format", "yuv420p")
                )
                v = self._apply_watermarks(v, watermark_settings, watermark_path)
                v = self._apply_watermarks(v, text_watermark_settings, text_watermark_path)
                a = ffmpeg.input("anullsrc=channel_layout=stereo:sample_rate=48000", format="lavfi", t=trailing_dur).audio
                out = ffmpeg.output(v, a, chunk_path, t=trailing_dur, vcodec="libx264", acodec="aac", ac=2, ar=48000, pix_fmt="yuv420p", **{"crf": "18", "preset": "fast"})
                ffmpeg.run(out, quiet=True, overwrite_output=True)
            escaped_fn = os.path.basename(chunk_path).replace("'", "'\\''")
            concat_lines.append(f"file '{escaped_fn}'")

        with open(concat_list_path, "w", encoding="utf-8") as f:
            f.write("\n".join(concat_lines) + "\n")

        video_only_path = os.path.join(job_dir, "video_only.mp4")
        if not os.path.exists(video_only_path):
            out = (
                ffmpeg.input(concat_list_path, format="concat", safe=0)
                .output(video_only_path, c="copy")
            )
            ffmpeg.run(out, quiet=True, overwrite_output=True)

        print(f"  [Video] ✅ Cartoon Video Rendered: {video_only_path}")
        return video_only_path

    def _build_full_movie_video_timeline(self, timeline: list, original_video_path: str,
                                         total_audio_dur: float, job_dir: str,
                                         watermark_settings=None, text_watermark_settings=None,
                                         watermark_path: str = None, text_watermark_path: str = None,
                                         hide_bottom_subs: bool = False) -> str:
        """
        Channel 3: Full Movie Video Timeline Builder.
        For each narrated segment:
          - Looks up the scene anchor 'movie_timestamp' (e.g. '01:29:51' -> 5391.0s).
          - If continuing in the same scene (is_scene_change == False), plays continuous footage from current scene position.
          - If transitioning to a new scene (is_scene_change == True or time leap), cuts to the new scene timestamp.
          - Scales with aspect-ratio preservation (pad to 1280x720) for cinematic widescreen scope.
          - Total output video duration matches total_audio_dur to the millisecond.
        """
        chunks_dir = os.path.join(job_dir, "video_chunks")
        os.makedirs(chunks_dir, exist_ok=True)
        concat_list_path = os.path.join(chunks_dir, "concat_video.txt")
        concat_lines = []
        chunk_idx = 0
        video_cursor = 0.0
        audio_cursor = 0.0

        total_video_dur = self.get_video_duration(original_video_path)
        prev_story_act = None
        prev_is_twist = False

        for i, entry in enumerate(timeline):
            seg_id = entry.get("id", i + 1)
            audio_start = entry["audio_start"]
            tts_dur = entry["tts_dur"]
            cur_story_act = entry.get("story_act") or ""
            is_act_shift = bool(prev_story_act and cur_story_act and cur_story_act != prev_story_act)
            is_flashback = (entry.get("scene_type") == "flashback")
            cur_is_twist = bool(entry.get("is_twist", False))

            next_entry = timeline[i + 1] if (i + 1 < len(timeline)) else None
            next_act = (next_entry.get("story_act") or "") if next_entry else ""
            next_is_act_shift = bool(cur_story_act and next_act and next_act != cur_story_act)
            next_is_flashback = bool(next_entry and next_entry.get("scene_type") == "flashback")

            fade_in_boundary = is_act_shift or is_flashback or prev_is_twist
            fade_out_boundary = cur_is_twist or next_is_act_shift or next_is_flashback

            prev_story_act = cur_story_act or prev_story_act
            prev_is_twist = cur_is_twist

            # Build candidate clip queue: [main_clip] + alt_clips (each capped at <= 3.5s)
            clip_candidates = []
            if entry.get("start_time") is not None and entry.get("end_time") is not None:
                cs = max(0.0, float(entry["start_time"]))
                ce = min(total_video_dur - 0.05, float(entry["end_time"]))
                if ce - cs >= 0.25:
                    clip_candidates.append((cs, min(ce, cs + 3.5)))
                for ac in (entry.get("alt_clips") or []):
                    if isinstance(ac, dict) and ac.get("start_time") is not None and ac.get("end_time") is not None:
                        acs = max(0.0, float(ac["start_time"]))
                        ace = min(total_video_dur - 0.05, float(ac["end_time"]))
                        if ace - acs >= 0.25:
                            clip_candidates.append((acs, min(ace, acs + 3.5)))

            if clip_candidates:
                clip_start = clip_candidates[0][0]
                ts_str = f"{clip_start:.2f}s"
                scene_loc = entry.get("scene_type", "clip")
            else:
                ts_str = entry.get("movie_timestamp") or "00:00:00"
                ts_sec = self._parse_timestamp(ts_str)
                scene_loc = entry.get("scene_location", "Scene")
                clip_start = ts_sec if ts_sec > 0.0 else video_cursor
                if clip_start + tts_dur > total_video_dur:
                    clip_start = max(0.0, total_video_dur - tts_dur)

            # ── 1. Handle audio gap (natural pause / breath between sentences) ──
            gap_dur = audio_start - audio_cursor
            if gap_dur > 0.05:
                gap_chunk_path = os.path.join(chunks_dir, f"chunk_{chunk_idx:04d}_gap.mp4")
                if not (os.path.exists(gap_chunk_path) and os.path.getsize(gap_chunk_path) > 0):
                    gap_start = max(0.0, min(total_video_dur - gap_dur - 0.05, clip_start - gap_dur))
                    seek_pt = max(0.0, gap_start - 2.0)
                    trim_off = gap_start - seek_pt
                    v = (
                        ffmpeg.input(original_video_path, ss=seek_pt, t=round(trim_off + gap_dur + 0.5, 3)).video
                        .filter("trim", start=trim_off, duration=gap_dur)
                        .filter("setpts", "PTS-STARTPTS")
                    )
                    v = self._apply_anti_copyright_shield(
                        v, is_flipped=True, clip_duration=gap_dur, zoom_in=(chunk_idx % 2 == 0),
                        hide_bottom_subs=hide_bottom_subs,
                    )
                    v = v.filter("fps", fps=30, round="near").filter("settb", "AVTB").filter("format", "yuv420p")
                    v = self._apply_watermarks(v, watermark_settings, watermark_path)
                    v = self._apply_watermarks(v, text_watermark_settings, text_watermark_path)
                    a = ffmpeg.input("anullsrc=channel_layout=stereo:sample_rate=48000", format="lavfi", t=gap_dur).audio
                    out = ffmpeg.output(v, a, gap_chunk_path, t=gap_dur,
                                        vcodec="libx264", acodec="aac", ac=2, ar=48000,
                                        pix_fmt="yuv420p", **{"crf": "18", "preset": "fast"})
                    ffmpeg.run(out, quiet=True, overwrite_output=True)
                escaped_fn = os.path.basename(gap_chunk_path).replace("'", "'\\''")
                concat_lines.append(f"file '{escaped_fn}'")
                chunk_idx += 1
                audio_cursor += gap_dur

            # ── 2. Render segment video chunk at 1.0x speed + Ken Burns + xfade ──
            seg_chunk_path = os.path.join(chunks_dir, f"chunk_{chunk_idx:04d}_seg.mp4")
            if not (os.path.exists(seg_chunk_path) and os.path.getsize(seg_chunk_path) > 0):
                if clip_candidates:
                    # Clean hard cuts by default; smooth 'fade' only when explicitly requested (never pixelated 'dissolve')
                    seg_transition = str(entry.get("transition") or "cut").lower()
                    xfade_dur = 0.20 if seg_transition == "fade" else 0.0
                    xfade_type = "fade"

                    # Avoid mirroring shots that feature on-screen text, signs, letters, or documents
                    src_sub = str(entry.get("source_subtitle") or "").strip()
                    clip_desc_l = str(entry.get("clip_description") or "").lower()
                    has_all_caps_sub = bool(src_sub and any(c.isalpha() for c in src_sub) and src_sub == src_sub.upper())
                    has_text_keywords = any(
                        kw in clip_desc_l
                        for kw in ("sign", "letter", "note", "newspaper", "headline", "plaque", "register", "check", "document", "book", "credits", "text")
                    )
                    flip_clip = not (entry.get("scene_type") == "on_screen_text" or has_all_caps_sub or has_text_keywords)

                    # Greedily select clips at 1.0x natural speed until tts_dur is filled
                    selected: list = []  # list of (start, end)
                    covered = 0.0
                    for cs, ce in clip_candidates:
                        dur_c = max(0.5, ce - cs)
                        overlap = xfade_dur if selected else 0.0
                        needed = tts_dur - covered + overlap
                        if needed <= 0.05:
                            break
                        if dur_c >= needed:
                            if selected and needed < 1.2:
                                # Avoid micro-flash: extend previous clip instead
                                prev_s, prev_e = selected[-1]
                                extra = tts_dur - covered
                                ext_e = min(total_video_dur - 0.05, prev_e + extra)
                                selected[-1] = (prev_s, ext_e)
                                covered += (ext_e - prev_e)
                            else:
                                selected.append((cs, min(total_video_dur - 0.05, cs + needed)))
                                covered += needed - overlap
                            break
                        else:
                            selected.append((cs, ce))
                            covered += dur_c - overlap

                    # Shortfall Guard Step 1: extend final clip up to 3.5s ceiling, then pull backup cuts if needed
                    if selected and covered < tts_dur - 0.05:
                        ls, le = selected[-1]
                        max_ext = min(total_video_dur - 0.05, ls + 3.5)
                        if max_ext > le:
                            add_ext = min(max_ext - le, tts_dur - covered)
                            selected[-1] = (ls, le + add_ext)
                            covered += add_ext

                    while covered < tts_dur - 0.05:
                        last_s, last_e = selected[-1]
                        rem = tts_dur - covered + xfade_dur
                        if rem < 1.2 and (last_e + (tts_dur - covered)) <= total_video_dur - 0.05:
                            selected[-1] = (last_s, last_e + (tts_dur - covered))
                            covered = tts_dur
                            break
                        next_s = last_e + 2.0
                        if next_s >= total_video_dur - 1.5:
                            next_s = next_s % max(1.0, total_video_dur - 4.0)
                        take = min(3.0, rem, total_video_dur - next_s - 0.05)
                        if take < 0.5:
                            break
                        selected.append((next_s, next_s + take))
                        covered += take - xfade_dur

                    # Shortfall Guard Step 2: if still slightly short, apply gentle slowdown capped at 0.85x (1.176x PTS)
                    raw_durs = [max(0.5, e - s) for s, e in selected]
                    total_with_xfade = sum(raw_durs) - max(0, len(selected) - 1) * xfade_dur
                    pts_stretch = 1.0
                    if total_with_xfade < tts_dur - 0.05 and total_with_xfade > 0.1:
                        pts_stretch = min(1.0 / 0.85, tts_dur / total_with_xfade)
                    elif abs(tts_dur - total_with_xfade) > 0.005:
                        ls, le = selected[-1]
                        selected[-1] = (ls, min(total_video_dur - 0.02, max(ls + 0.5, le + (tts_dur - total_with_xfade))))

                    print(f"  [Movie Video] Segment #{seg_id}: {len(selected)} clip(s) @ {1.0/pts_stretch:.2f}x ({xfade_type}) -> {tts_dur:.2f}s narration")

                    sub_streams = []
                    for k, (cs, ce) in enumerate(selected):
                        d_k_raw = max(0.5, ce - cs)
                        d_k = round(d_k_raw * pts_stretch, 3)
                        sp = max(0.0, cs - 2.0)
                        off = cs - sp
                        sv = (
                            ffmpeg.input(original_video_path, ss=sp, t=round(off + d_k_raw + 0.5, 3)).video
                            .filter("trim", start=off, duration=d_k_raw)
                            .filter("setpts", f"{pts_stretch:.6f}*(PTS-STARTPTS)" if pts_stretch != 1.0 else "PTS-STARTPTS")
                        )
                        sv = self._apply_anti_copyright_shield(
                            sv,
                            is_flipped=flip_clip,
                            clip_duration=d_k,
                            zoom_in=((chunk_idx + k) % 2 == 0),
                            hide_bottom_subs=hide_bottom_subs,
                            pan_dir=(1 if (chunk_idx + k) % 2 == 0 else -1),
                            apply_vignette=(int(entry.get("intensity", 1) or 1) >= 3),
                        )
                        sv = sv.filter("fps", fps=30, round="near").filter("settb", "AVTB").filter("format", "yuv420p")
                        sub_streams.append((sv, d_k))

                    if len(sub_streams) == 1:
                        v = sub_streams[0][0]
                    elif xfade_dur <= 0.0:
                        v = ffmpeg.concat(*[sv for sv, _ in sub_streams], v=1, a=0)
                    else:
                        v, running_len = sub_streams[0]
                        for sv, d_k in sub_streams[1:]:
                            eff_xf = min(xfade_dur, running_len * 0.4, d_k * 0.4)
                            offset = max(0.05, round(running_len - eff_xf, 3))
                            v = ffmpeg.filter(
                                [v, sv],
                                "xfade",
                                transition=xfade_type,
                                duration=round(eff_xf, 3),
                                offset=offset,
                            )
                            running_len = running_len + d_k - eff_xf

                    # Smooth chunk boundary fades on act shifts, flashbacks, or twists
                    if fade_in_boundary and tts_dur > 0.6:
                        v = v.filter("fade", t="in", st=0, d=0.25)
                    if fade_out_boundary and tts_dur > 0.6:
                        v = v.filter("fade", t="out", st=round(tts_dur - 0.25, 3), d=0.25)

                    video_cursor = selected[-1][1]
                else:
                    print(f"  [Movie Video] Segment #{seg_id}: [{ts_str}] ({scene_loc}) -> cutting {tts_dur:.2f}s @ 1.0x from {clip_start:.1f}s")
                    seek_pt = max(0.0, clip_start - 2.0)
                    trim_off = clip_start - seek_pt
                    v = (
                        ffmpeg.input(original_video_path, ss=seek_pt).video
                        .filter("trim", start=trim_off, duration=tts_dur)
                        .filter("setpts", "PTS-STARTPTS")
                    )
                    v = self._apply_anti_copyright_shield(
                        v, is_flipped=True, clip_duration=tts_dur, zoom_in=(chunk_idx % 2 == 0),
                        hide_bottom_subs=hide_bottom_subs,
                        apply_vignette=(int(entry.get("intensity", 1) or 1) >= 3),
                    )
                    v = v.filter("fps", fps=30, round="near").filter("settb", "AVTB").filter("format", "yuv420p")
                    if fade_in_boundary and tts_dur > 0.6:
                        v = v.filter("fade", t="in", st=0, d=0.25)
                    if fade_out_boundary and tts_dur > 0.6:
                        v = v.filter("fade", t="out", st=round(tts_dur - 0.25, 3), d=0.25)
                    video_cursor = clip_start + tts_dur
                v = self._apply_watermarks(v, watermark_settings, watermark_path)
                v = self._apply_watermarks(v, text_watermark_settings, text_watermark_path)
                a = ffmpeg.input("anullsrc=channel_layout=stereo:sample_rate=48000", format="lavfi", t=tts_dur).audio
                out = ffmpeg.output(v, a, seg_chunk_path, t=tts_dur,
                                    acodec="aac", ac=2, ar=48000,
                                    pix_fmt="yuv420p", **self._get_h264_encode_kwargs())
                ffmpeg.run(out, quiet=True, overwrite_output=True)
            else:
                video_cursor = clip_candidates[-1][1] if clip_candidates else (clip_start + tts_dur)

            escaped_fn = os.path.basename(seg_chunk_path).replace("'", "'\\''")
            concat_lines.append(f"file '{escaped_fn}'")
            chunk_idx += 1
            audio_cursor = audio_start + tts_dur

        # ── 3. Trailing duration handling ──
        trailing_dur = total_audio_dur - audio_cursor
        if trailing_dur > 0.1:
            trail_chunk_path = os.path.join(chunks_dir, f"chunk_{chunk_idx:04d}_trail.mp4")
            if not os.path.exists(trail_chunk_path):
                seek_pt = max(0.0, video_cursor - 2.0)
                trim_off = video_cursor - seek_pt
                v = (
                    ffmpeg.input(original_video_path, ss=seek_pt).video
                    .filter("trim", start=trim_off, duration=trailing_dur)
                    .filter("setpts", "PTS-STARTPTS")
                )
                v = self._apply_anti_copyright_shield(v, is_flipped=True, zoom_level=1.08)
                v = v.filter("fps", fps=30, round="near").filter("format", "yuv420p")
                v = self._apply_watermarks(v, watermark_settings, watermark_path)
                v = self._apply_watermarks(v, text_watermark_settings, text_watermark_path)
                a = ffmpeg.input("anullsrc=channel_layout=stereo:sample_rate=48000", format="lavfi", t=trailing_dur).audio
                out = ffmpeg.output(v, a, trail_chunk_path, t=trailing_dur,
                                    vcodec="libx264", acodec="aac", ac=2, ar=48000,
                                    pix_fmt="yuv420p", **{"crf": "18", "preset": "fast"})
                ffmpeg.run(out, quiet=True, overwrite_output=True)
            escaped_fn = os.path.basename(trail_chunk_path).replace("'", "'\\''")
            concat_lines.append(f"file '{escaped_fn}'")

        # ── 5. Concatenate chunks ──
        with open(concat_list_path, "w") as f:
            f.write("\n".join(concat_lines))

        video_only_path = os.path.join(job_dir, "video_only.mp4")
        if not os.path.exists(video_only_path):
            try:
                out = ffmpeg.input(concat_list_path, format="concat", safe=0)
                ffmpeg.output(out, video_only_path, c="copy").run(quiet=True, overwrite_output=True)
            except ffmpeg.Error as e:
                print("FFmpeg Error (full movie video concat):", e.stderr.decode("utf8") if e.stderr else str(e))
                raise

        print(f"  [Movie Video] DONE: {video_only_path}")
        return video_only_path

    def _build_video_timeline(self, timeline: list, original_video_path: str,
                              total_audio_dur: float, job_dir: str, watermark_settings=None, text_watermark_settings=None, skip_intervals=None,
                              watermark_path: str = "/Users/kedarbhokare/Desktop/code/ytstoryhindiautomation/backend/intro/watermark.png",
                              text_watermark_path: str = "/Users/kedarbhokare/Desktop/code/ytstoryhindiautomation/backend/intro/textWatermark.png",
                              channel_type: str = "movie_recap",
                              hide_bottom_subs: bool = False) -> str:
        """
        Produces a video-only MP4 retimed to exactly match the audio timeline.

        For each segment:
          - If the segment is tagged with use_ai_image and has a valid ai_image_path,
            an animated Ken Burns zoom video chunk is rendered from the image.
          - Otherwise, the original video clip [seg.start, seg.end] is extracted and
            time-scaled so its duration matches tts_dur (the audio duration).
          - This ensures audio and video are always in sync.

        For gaps between segments (silence in audio):
          - We play the original video at its natural speed to fill the gap.

        Audio is NOT embedded here; it comes from the unified WAV.
        The total video duration = total_audio_dur (perfectly matches audio).
        """
        if channel_type == "full_movie":
            return self._build_full_movie_video_timeline(
                timeline=timeline,
                original_video_path=original_video_path,
                total_audio_dur=total_audio_dur,
                job_dir=job_dir,
                watermark_settings=watermark_settings,
                text_watermark_settings=text_watermark_settings,
                watermark_path=watermark_path,
                text_watermark_path=text_watermark_path,
                hide_bottom_subs=hide_bottom_subs,
            )
        if channel_type == "cartoon_story":
            return self._build_cartoon_video_timeline(
                timeline=timeline,
                total_audio_dur=total_audio_dur,
                job_dir=job_dir,
                watermark_settings=watermark_settings,
                text_watermark_settings=text_watermark_settings,
                watermark_path=watermark_path,
                text_watermark_path=text_watermark_path
            )
        chunks_dir = os.path.join(job_dir, "video_chunks")
        os.makedirs(chunks_dir, exist_ok=True)
        concat_list_path = os.path.join(chunks_dir, "concat_video.txt")
        concat_lines = []
        chunk_idx = 0
        video_cursor = 0.0   # Tracks position in the ORIGINAL video
        audio_cursor = 0.0   # Tracks position in the OUTPUT timeline

        total_video_dur = self.get_video_duration(original_video_path)

        for i, entry in enumerate(timeline):
            seg_id = entry.get("id", 0)
            orig_start = entry["start"]
            orig_end = entry["end"]
            audio_start = entry["audio_start"]
            audio_end = entry["audio_end"]
            tts_dur = entry["tts_dur"]

            # Visual boundary handling:
            # If next segment starts earlier than this segment's end (common in overlapping YouTube captions),
            # the natural cut boundary for this segment's thought is when the next segment begins.
            next_start = timeline[i + 1]["start"] if (i + 1 < len(timeline)) else orig_end
            natural_end = next_start if (next_start > orig_start and orig_end > next_start) else orig_end

            # Ensure extraction start does not jump backward awkwardly, but avoid chopping
            # when the overlap is normal subtitle timing.
            if video_cursor <= orig_start + 1.5:
                seg_extract_start = max(orig_start, video_cursor)
            else:
                seg_extract_start = orig_start

            # Calculate natural duration from original footage
            raw_extract_dur = max(natural_end - seg_extract_start, 0.5)

            # Determine natural playback speed ratio (tts_dur / raw_extract_dur).
            # Clamp target_pts between 0.85 and 1.20 to keep video playing at natural human speed (~1.0x)
            # without extreme slow-motion or high-speed fast forward.
            desired_speed = tts_dur / raw_extract_dur
            target_pts = max(0.85, min(1.20, desired_speed))

            # Calculate source footage needed so that output duration is EXACTLY tts_dur:
            # (seg_extract_dur * pts_factor == tts_dur) -> seg_extract_dur = tts_dur / target_pts
            seg_extract_dur = tts_dur / target_pts

            # Ensure we do not exceed available source video footage (wrap if narration exceeds video length)
            if seg_extract_start >= total_video_dur - 0.5:
                seg_extract_start = seg_extract_start % max(1.0, total_video_dur - 2.0)
            available_footage = max(0.5, total_video_dur - seg_extract_start - 0.05)
            if seg_extract_dur > available_footage:
                seg_extract_dur = available_footage
                target_pts = tts_dur / seg_extract_dur

            pts_factor = tts_dur / seg_extract_dur
            
            gap_extract_start = video_cursor
            gap_extract_dur = max(seg_extract_start - video_cursor, 0.0)

            # 1. Handle gap skips
            if self._is_skipped(video_cursor, orig_start, skip_intervals):
                print(f"  [Video] Gap visuals skipped. Freezing last valid frame.")
                gap_extract_start = max(0, video_cursor - 0.1)
                gap_extract_dur = 0.1

            # 2. Handle segment skips
            if self._is_skipped(orig_start, orig_end, skip_intervals):
                print(f"  [Video] Segment {seg_id} visuals skipped. Freezing last valid frame.")
                seg_extract_start = max(0, video_cursor - 0.1)
                seg_extract_dur = 0.1

            # ── Gap chunk: original video played at natural speed ──────────
            gap_dur = audio_start - audio_cursor
            if gap_dur > 0.05:
                # If we skipped a large chunk of video naturally (not manually)
                if not self._is_skipped(video_cursor, orig_start, skip_intervals):
                    if gap_extract_dur > max(gap_dur * 2, 2.0):
                        print(f"  [Video] Skipping large video gap naturally: {gap_extract_dur:.2f}s")
                        gap_extract_start = max(gap_extract_start, orig_start - 0.5)
                        gap_extract_dur = orig_start - gap_extract_start

                if gap_extract_dur < 0.05:
                    gap_extract_dur = gap_dur  # fallback
                
                # Clamp/wrap: never seek past EOF (which causes ffmpeg to hang with -loop 1 watermarks)
                if gap_extract_start >= total_video_dur - 0.5:
                    gap_extract_start = gap_extract_start % max(1.0, total_video_dur - 2.0)
                gap_extract_dur = min(gap_extract_dur, max(0.05, total_video_dur - gap_extract_start - 0.05))
                gap_extract_dur = max(gap_extract_dur, 0.05)

                chunk_path = os.path.join(chunks_dir, f"chunk_{chunk_idx:04d}_gap.mp4")
                if not (os.path.exists(chunk_path) and os.path.getsize(chunk_path) > 0):
                    seek_point = max(0.0, gap_extract_start - 2.0)
                    trim_offset = gap_extract_start - seek_point
                    v = (
                        ffmpeg.input(original_video_path, ss=seek_point).video
                        .filter("trim", start=trim_offset, duration=gap_extract_dur)
                        .filter("setpts", "PTS-STARTPTS")
                        .filter("setpts", f"{gap_dur / gap_extract_dur}*PTS")
                        .filter("trim", duration=gap_dur)
                    )
                    v = self._apply_anti_copyright_shield(v, is_flipped=True, zoom_level=1.08)
                    v = v.filter("fps", fps=30, round="near").filter("format", "yuv420p")
                    v = self._apply_watermarks(v, watermark_settings, watermark_path)
                    v = self._apply_watermarks(v, text_watermark_settings, text_watermark_path)
                    a = ffmpeg.input(
                        "anullsrc=channel_layout=stereo:sample_rate=48000",
                        format="lavfi", t=gap_dur
                    ).audio
                    out = ffmpeg.output(v, a, chunk_path,
                                        t=gap_dur,
                                        vcodec="libx264", acodec="aac",
                                        ac=2, ar=48000,
                                        pix_fmt="yuv420p",
                                        color_range="1",
                                        colorspace="bt709",
                                        color_primaries="bt709",
                                        color_trc="bt709",
                                        **{"crf": "18", "preset": "fast"})
                    try:
                        ffmpeg.run(out, quiet=True, overwrite_output=True)
                    except ffmpeg.Error as e:
                        print(f"FFmpeg Error (gap chunk {chunk_idx}):",
                              e.stderr.decode("utf8") if e.stderr else str(e))
                        raise
                escaped_fn = os.path.basename(chunk_path).replace("'", "'\\''")
                concat_lines.append(f"file '{escaped_fn}'")
                chunk_idx += 1
                video_cursor = orig_start
                audio_cursor = audio_start

            # ── Segment chunk: retimed video OR AI image with Ken Burns ─────────
            chunk_path = os.path.join(chunks_dir, f"chunk_{chunk_idx:04d}_seg.mp4")
            if not (os.path.exists(chunk_path) and os.path.getsize(chunk_path) > 0):
                ai_img = entry.get("ai_image_path")
                if entry.get("use_ai_image") and ai_img and os.path.exists(ai_img):
                    print(f"  [Video] 🎨 Rendering smooth Ken Burns AI visual for segment {seg_id} ({tts_dur:.2f}s)...")
                    total_frames = max(1, int(round(tts_dur * 30)))
                    zoom_step = 0.15 / max(1, total_frames)
                    v = (
                        ffmpeg.input(ai_img)
                        .filter("zoompan", z=f"min(zoom+{zoom_step:.6f},1.20)", d=total_frames, x="iw/2-(iw/zoom/2)", y="ih/2-(ih/zoom/2)", s="1280x720", fps=30)
                        .filter("trim", duration=tts_dur)
                        .filter("setpts", "PTS-STARTPTS")
                        .filter("scale", 1280, 720, out_color_matrix="bt709", out_range="tv")
                        .filter("setsar", 1)
                        .filter("format", "yuv420p")
                        .filter("fps", fps=30, round="near")
                    )
                else:
                    # Anti-Content ID Micro-Cutting:
                    # If shot duration > 3.0s, split into 2 micro-cuts with alternating punch-in zoom & horizontal flip
                    # so no single continuous visual sequence ever exceeds 3.0s (breaking YouTube Content ID's temporal match buffer).
                    if tts_dur > 2.8 and seg_extract_dur > 0.6:
                        dur1 = round(tts_dur / 2.0, 3)
                        ext_dur1 = round(seg_extract_dur / 2.0, 3)
                        pts1 = dur1 / ext_dur1
                        sp1 = max(0.0, seg_extract_start - 2.0)
                        off1 = seg_extract_start - sp1

                        v1 = (
                            ffmpeg.input(original_video_path, ss=sp1).video
                            .filter("trim", start=off1, duration=ext_dur1)
                            .filter("setpts", "PTS-STARTPTS")
                            .filter("setpts", f"{pts1}*PTS")
                            .filter("trim", duration=dur1)
                        )
                        v1 = self._apply_anti_copyright_shield(v1, is_flipped=True, zoom_level=1.08)
                        v1 = v1.filter("fps", fps=30, round="near").filter("format", "yuv420p")

                        dur2 = round(tts_dur - dur1, 3)
                        ext_dur2 = round(seg_extract_dur - ext_dur1, 3)
                        pts2 = dur2 / ext_dur2
                        jump_pt = seg_extract_start + ext_dur1 + 1.8
                        sp2 = max(0.0, jump_pt - 2.0)
                        off2 = jump_pt - sp2

                        v2 = (
                            ffmpeg.input(original_video_path, ss=sp2).video
                            .filter("trim", start=off2, duration=ext_dur2)
                            .filter("setpts", "PTS-STARTPTS")
                            .filter("setpts", f"{pts2}*PTS")
                            .filter("trim", duration=dur2)
                        )
                        v2 = self._apply_anti_copyright_shield(v2, is_flipped=True, zoom_level=1.15)
                        v2 = v2.filter("fps", fps=30, round="near").filter("format", "yuv420p")

                        v = ffmpeg.concat(v1, v2, v=1, a=0)
                    else:
                        seek_point = max(0.0, seg_extract_start - 2.0)
                        trim_offset = seg_extract_start - seek_point
                        v = (
                            ffmpeg.input(original_video_path, ss=seek_point).video
                            .filter("trim", start=trim_offset, duration=seg_extract_dur)
                            .filter("setpts", "PTS-STARTPTS")
                            .filter("setpts", f"{pts_factor}*PTS")
                            .filter("trim", duration=tts_dur)
                        )
                        v = self._apply_anti_copyright_shield(v, is_flipped=True, zoom_level=1.10)
                        v = v.filter("fps", fps=30, round="near").filter("format", "yuv420p")
                v = self._apply_watermarks(v, watermark_settings, watermark_path)
                v = self._apply_watermarks(v, text_watermark_settings, text_watermark_path)
                a = ffmpeg.input(
                    "anullsrc=channel_layout=stereo:sample_rate=48000",
                    format="lavfi", t=tts_dur
                ).audio
                out = ffmpeg.output(v, a, chunk_path,
                                    t=tts_dur,
                                    vcodec="libx264", acodec="aac",
                                    ac=2, ar=48000,
                                    pix_fmt="yuv420p",
                                    color_range="1",
                                    colorspace="bt709",
                                    color_primaries="bt709",
                                    color_trc="bt709",
                                    **{"crf": "18", "preset": "fast"})
                try:
                    ffmpeg.run(out, quiet=True, overwrite_output=True)
                except ffmpeg.Error as e:
                    print(f"FFmpeg Error (seg chunk {chunk_idx} id={seg_id}):",
                          e.stderr.decode("utf8") if e.stderr else str(e))
                    raise

            escaped_fn = os.path.basename(chunk_path).replace("'", "'\\''")
            concat_lines.append(f"file '{escaped_fn}'")
            chunk_idx += 1
            video_cursor = seg_extract_start + seg_extract_dur
            audio_cursor = audio_end

        # ── Final trailing silence gap ─────────────────────────────────────
        trailing_dur = total_audio_dur - audio_cursor
        if trailing_dur > 0.1:
            # Use remaining original video (or freeze if exhausted)
            orig_remaining = self.get_video_duration(original_video_path) - video_cursor
            if orig_remaining > 0.1:
                use_dur = min(orig_remaining, trailing_dur)
                chunk_path = os.path.join(chunks_dir, f"chunk_{chunk_idx:04d}_trail.mp4")
                if not os.path.exists(chunk_path):
                    pts_factor = trailing_dur / use_dur
                    seek_point = max(0.0, video_cursor - 2.0)
                    trim_offset = video_cursor - seek_point
                    v = (
                        ffmpeg.input(original_video_path, ss=seek_point).video
                        .filter("trim", start=trim_offset, duration=use_dur)
                        .filter("setpts", "PTS-STARTPTS")
                        .filter("setpts", f"{pts_factor}*PTS")
                        .filter("trim", duration=trailing_dur)
                    )
                    v = self._apply_anti_copyright_shield(v, is_flipped=True, zoom_level=1.08)
                    v = v.filter("fps", fps=30, round="near").filter("format", "yuv420p")
                    v = self._apply_watermarks(v, watermark_settings, watermark_path)
                    v = self._apply_watermarks(v, text_watermark_settings, text_watermark_path)
                    a = ffmpeg.input(
                        "anullsrc=channel_layout=stereo:sample_rate=48000",
                        format="lavfi", t=trailing_dur
                    ).audio
                    out = ffmpeg.output(v, a, chunk_path,
                                        t=trailing_dur,
                                        vcodec="libx264", acodec="aac",
                                        ac=2, ar=48000,
                                        pix_fmt="yuv420p",
                                        color_range="1",
                                        colorspace="bt709",
                                        color_primaries="bt709",
                                        color_trc="bt709",
                                        **{"crf": "18", "preset": "fast"})
                    ffmpeg.run(out, quiet=True, overwrite_output=True)
                escaped_fn = os.path.basename(chunk_path).replace("'", "'\\''")
                concat_lines.append(f"file '{escaped_fn}'")

        # ── Concatenate all video chunks ───────────────────────────────────
        with open(concat_list_path, "w") as f:
            f.write("\n".join(concat_lines))

        video_only_path = os.path.join(job_dir, "video_only.mp4")
        if not os.path.exists(video_only_path):
            try:
                out = ffmpeg.input(concat_list_path, format="concat", safe=0)
                ffmpeg.output(out, video_only_path, c="copy").run(quiet=True, overwrite_output=True)
            except ffmpeg.Error as e:
                print("FFmpeg Error (video concat):",
                      e.stderr.decode("utf8") if e.stderr else str(e))
                raise

        print(f"  [Video] DONE: {video_only_path}")
        return video_only_path

    # ─────────────────────────────────────────────────────────────────────────
    # Main entry point
    # ─────────────────────────────────────────────────────────────────────────

    def _get_audio_asset_dirs(self, folder: str) -> list:
        """Returns candidate directories for audio assets (supports backend/assets and backend/backend/assets)."""
        backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        candidates = [
            os.path.join(backend_dir, "assets", folder),
            os.path.join(backend_dir, "backend", "assets", folder),
            os.path.join("assets", folder),
        ]
        seen = []
        for c in candidates:
            norm = os.path.abspath(c)
            if norm not in seen and os.path.isdir(norm):
                seen.append(norm)
        return seen

    def _find_audio_asset(self, folder: str, name: str) -> str:
        """Find matching .wav/.mp3/.m4a/.ogg asset in assets/<folder>/, with ambient_soft fallback for music."""
        if not name or name == "none":
            return ""
        dirs = self._get_audio_asset_dirs(folder)
        if not dirs:
            return ""
        exts = (".wav", ".mp3", ".m4a", ".ogg")
        names_to_try = [name]
        if name == "whoosh":
            names_to_try.append("woosh")
        elif name == "woosh":
            names_to_try.append("whoosh")

        for base_dir in dirs:
            for nm in names_to_try:
                for ext in exts:
                    cand = os.path.join(base_dir, f"{nm}{ext}")
                    if os.path.exists(cand):
                        return cand
        if folder == "music":
            for base_dir in dirs:
                for ext in exts:
                    fb = os.path.join(base_dir, f"ambient_soft{ext}")
                    if os.path.exists(fb):
                        return fb
                for fname in sorted(os.listdir(base_dir)):
                    if fname.lower().endswith(exts):
                        return os.path.join(base_dir, fname)
        return ""

    def _mix_bgm_and_sfx(self, audio_track_path: str, timeline: list, total_audio_dur: float, job_dir: str) -> str:
        """Multi-track sidechain-ducked BGM + transition SFX mixer across acts/moods."""
        # 1. Group consecutive segments into music spans by resolved BGM file
        raw_spans = []
        for e in timeline:
            m_name = e.get("music") or "none"
            m_path = self._find_audio_asset("music", m_name) if m_name != "none" else ""
            s_t = float(e.get("audio_start", 0.0))
            e_t = float(e.get("audio_end", s_t))
            raw_vol = float(e.get("music_volume", 0.15) or 0.15)
            vol = max(0.03, min(0.08, raw_vol * 0.35))
            if raw_spans and raw_spans[-1]["path"] == m_path:
                raw_spans[-1]["end"] = e_t
                raw_spans[-1]["vols"].append(vol)
            else:
                raw_spans.append({"path": m_path, "start": s_t, "end": e_t, "vols": [vol]})

        # Merge ultra-short (<15s) BGM spans into neighbors to avoid jarring music flips
        merged_spans = []
        for sp in raw_spans:
            if not sp["path"]:
                continue
            if merged_spans and (sp["end"] - sp["start"] < 15.0):
                merged_spans[-1]["end"] = sp["end"]
                merged_spans[-1]["vols"].extend(sp["vols"])
            else:
                merged_spans.append(sp)
        if len(merged_spans) > 1 and (merged_spans[0]["end"] - merged_spans[0]["start"] < 15.0):
            merged_spans[1]["start"] = merged_spans[0]["start"]
            merged_spans[1]["vols"] = merged_spans[0]["vols"] + merged_spans[1]["vols"]
            merged_spans.pop(0)

        # Fill gaps between spans & extend final span to total_audio_dur
        for idx_s, sp in enumerate(merged_spans):
            if idx_s == 0:
                sp["start"] = 0.0
            if idx_s + 1 < len(merged_spans):
                sp["end"] = merged_spans[idx_s + 1]["start"] + 0.8  # 0.8s smooth overlap
            else:
                sp["end"] = max(sp["end"], total_audio_dur)

        def _sfx_offset(name: str) -> float:
            nl = (name or "").lower()
            if "riser" in nl:
                return -1.80
            if "whoosh" in nl or "woosh" in nl:
                return -0.25
            if any(k in nl for k in ("hit", "boom", "impact", "slam", "sub")):
                return 0.06
            return -0.15

        sfx_events = []
        drop_windows = []
        for e in timeline:
            a_st = float(e.get("audio_start", 0.0))
            is_high = bool(e.get("is_twist") or int(e.get("intensity", 1) or 1) >= 4)
            if is_high and a_st > 0.5:
                drop_windows.append((max(0.0, a_st - 0.45), a_st))
            sfx_name = e.get("sfx", "none")
            if sfx_name and sfx_name != "none" and is_high:
                sfx_path = self._find_audio_asset("sfx", sfx_name)
                if sfx_path:
                    sfx_events.append((max(0.0, a_st + _sfx_offset(sfx_name)), sfx_path))

        if not merged_spans and not sfx_events:
            return audio_track_path

        mixed_out = os.path.join(job_dir, "narrator_mixed_audio.wav")
        try:
            import subprocess
            inputs = ["-i", audio_track_path]
            filter_parts = [
                "[0:a]highpass=f=85,equalizer=f=3200:t=q:w=1.2:g=2.5,asplit=2[vox][vox_sc]"
            ]
            mix_labels = ["[vox]"]
            idx = 1

            bgm_labels = []
            for sp in merged_spans:
                span_dur = max(0.5, sp["end"] - sp["start"])
                avg_vol = sum(sp["vols"]) / max(1, len(sp["vols"]))
                delay_ms = int(round(sp["start"] * 1000))
                fade_d = min(1.0, span_dur * 0.25)
                fade_out_st = max(0.0, span_dur - fade_d)
                inputs += ["-stream_loop", "-1", "-t", f"{span_dur:.2f}", "-i", sp["path"]]
                filter_parts.append(
                    f"[{idx}:a]volume={avg_vol:.3f},"
                    f"afade=t=in:st=0:d={fade_d:.2f},"
                    f"afade=t=out:st={fade_out_st:.2f}:d={fade_d:.2f},"
                    f"adelay={delay_ms}|{delay_ms}[bgm{idx}]"
                )
                bgm_labels.append(f"[bgm{idx}]")
                idx += 1

            if bgm_labels:
                if len(bgm_labels) == 1:
                    bgm_bed = bgm_labels[0]
                else:
                    filter_parts.append(
                        f"{''.join(bgm_labels)}amix=inputs={len(bgm_labels)}:duration=longest:normalize=0[bgm_bed]"
                    )
                    bgm_bed = "[bgm_bed]"
                if drop_windows:
                    cond_expr = "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in drop_windows[:20])
                    filter_parts.append(
                        f"{bgm_bed}volume='if(gt({cond_expr},0),0.08,1.0)':eval=frame[bgm_drop]"
                    )
                    bgm_bed = "[bgm_drop]"
                filter_parts.append(
                    f"{bgm_bed}[vox_sc]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=400[ducked]"
                )
                mix_labels.append("[ducked]")
            else:
                filter_parts.append("[vox_sc]anullsink")

            for ts, spath in sfx_events[:30]:
                delay_ms = int(round(ts * 1000))
                inputs += ["-i", spath]
                filter_parts.append(f"[{idx}:a]adelay={delay_ms}|{delay_ms},volume=0.35[sfx{idx}]")
                mix_labels.append(f"[sfx{idx}]")
                idx += 1

            filter_parts.append(
                f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:dropout_transition=0.3,"
                "loudnorm=I=-16:TP=-1.5:LRA=9[aout]"
            )
            cmd = [
                "ffmpeg", "-y", *inputs,
                "-filter_complex", ";".join(filter_parts),
                "-map", "[aout]", "-ac", "2", "-ar", "48000", mixed_out,
            ]
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            print(f"  [Audio Mix] 🎵 Mixed {len(bgm_labels)} BGM span(s) + {len(sfx_events)} SFX cue(s) -> {mixed_out}")
            return mixed_out
        except Exception as err:
            print(f"  [Audio Mix] ⚠️ Skipping BGM/SFX mix ({err}); using dry narrator WAV.")
            return audio_track_path

    def build_timeline(self, segments: list, original_video_path: str,
                       output_path: str, job_dir: str = "temp", watermark_settings=None, text_watermark_settings=None, skip_intervals=None,
                       channel_type: str = "movie_recap", intro_path: str = None, watermark_path: str = None, text_watermark_path: str = None,
                       burn_subtitles: bool = True, hide_bottom_subs: bool = False):
        """
        Produces the final video:
          0. Compute audio timeline  → where each sentence starts/ends in output
          A. Build unified lossless WAV  → pure Python PCM, zero glitches
          B. Build retimed video-only timeline  → driven by audio timestamps
          C. Mux A+B once with loudnorm  → single encode pass
          D. Prepend intro with crossfade + Burn-in styled captions (if enabled)

        Both audio (A) and video (B) are driven by the SAME timeline computed
        in step 0. This guarantees A/V sync at every sentence boundary.
        """
        # Select assets based on channel type
        if channel_type == "thriller_story":
            default_intro = "/Users/kedarbhokare/Desktop/code/ytstoryhindiautomation/backend/intro/intro_thriller.mp4"
            default_wm = "/Users/kedarbhokare/Desktop/code/ytstoryhindiautomation/backend/intro/watermark thriller.png"
            default_twm = "/Users/kedarbhokare/Desktop/code/ytstoryhindiautomation/backend/intro/textWatermark_thriller.png"
        elif channel_type in ["full_movie", "cartoon_story"]:
            default_intro = None
            default_wm = "/Users/kedarbhokare/Desktop/code/ytstoryhindiautomation/backend/intro/watermark.png"
            default_twm = "/Users/kedarbhokare/Desktop/code/ytstoryhindiautomation/backend/intro/textWatermark.png"
        else:
            default_intro = "/Users/kedarbhokare/Desktop/code/ytstoryhindiautomation/backend/intro/intro.mp4"
            default_wm = "/Users/kedarbhokare/Desktop/code/ytstoryhindiautomation/backend/intro/watermark.png"
            default_twm = "/Users/kedarbhokare/Desktop/code/ytstoryhindiautomation/backend/intro/textWatermark.png"

        active_intro = intro_path or default_intro
        active_wm = watermark_path or default_wm
        active_twm = text_watermark_path or default_twm

        # ── Step 0: Shared timeline ───────────────────────────────────────
        print("\n[Sync] Step 0: Computing audio timeline (sentence pacing)...")
        timeline, total_audio_dur = self._compute_audio_timeline(segments, job_dir)

        # ── Optional: Generate Styled Subtitles ────────────────────────────
        sub_paths = None
        if burn_subtitles:
            try:
                from core.subtitles import SubtitleGenerator
                sub_paths = SubtitleGenerator().generate(timeline, job_dir)
            except Exception as sub_err:
                print(f"  [Subtitles] ⚠️ Warning generating subtitles: {sub_err}")

        # ── Step A: Lossless audio WAV ────────────────────────────────────
        print(f"\n[Sync] Step A: Building unified narrator WAV ({total_audio_dur:.1f}s)...")
        audio_track_path = self._build_audio_track(timeline, total_audio_dur, job_dir)
        audio_track_path = self._mix_bgm_and_sfx(audio_track_path, timeline, total_audio_dur, job_dir)

        # ── Step B: Video timeline ────────────────────────────────────────
        print("\n[Sync] Step B: Building retimed video timeline...")
        video_only_path = self._build_video_timeline(
            timeline, original_video_path, total_audio_dur, job_dir,
            watermark_settings, text_watermark_settings, skip_intervals,
            watermark_path=active_wm, text_watermark_path=active_twm,
            channel_type=channel_type, hide_bottom_subs=hide_bottom_subs,
        )

        # ── Step C: Mux video + clean audio ──────────────────────────────
        print("\n[Sync] Step C: Muxing video + clean audio (single encode pass)...")
        mixed_video_path = os.path.join(job_dir, "mixed_temp.mp4")
        if not os.path.exists(mixed_video_path):
            try:
                video_in = ffmpeg.input(video_only_path).video
                audio_in = (
                    ffmpeg.input(audio_track_path).audio
                    # Loudnorm: normalize volume to YouTube -14 LUFS standard
                    .filter("loudnorm", I="-14", TP="-1.5", LRA="11")
                )
                out = ffmpeg.output(
                    video_in, audio_in,
                    mixed_video_path,
                    vcodec="copy",          # Video already encoded — no re-encode
                    acodec="aac",
                    ac=TARGET_CHANNELS,
                    ar=TARGET_RATE,
                    audio_bitrate="192k",
                    movflags="+faststart",
                )
                ffmpeg.run(out, quiet=True, overwrite_output=True)
            except ffmpeg.Error as e:
                print("FFmpeg Error (mux):", e.stderr.decode("utf8") if e.stderr else str(e))
                raise

        # ── Step D: Prepend Intro & Burn Captions ─────────────────────────
        has_subtitles = sub_paths and os.path.exists(sub_paths["ass_path"])
        safe_ass_path = None
        safe_ass_cleanup = None
        if has_subtitles:
            raw_ass_path = os.path.abspath(sub_paths["ass_path"])
            if "'" in raw_ass_path or ":" in raw_ass_path or " " in raw_ass_path:
                safe_ass_path = os.path.join(tempfile.gettempdir(), f"subtitles_burn_{os.getpid()}_{int(time.time())}.ass")
                shutil.copy2(raw_ass_path, safe_ass_path)
                safe_ass_cleanup = safe_ass_path
            else:
                safe_ass_path = raw_ass_path
        
        if active_intro and os.path.exists(active_intro):
            sub_msg = "with Burned-in Captions" if has_subtitles else "without Captions"
            print(f"\n[Sync] Step D: Prepending intro ({os.path.basename(active_intro)}) {sub_msg}...")
            intro_duration = self.get_video_duration(active_intro)
            
            fade_dur = 0.5
            fade_st = max(0, intro_duration - fade_dur)
            
            intro_in = ffmpeg.input(active_intro)
            intro_v = (
                intro_in.video
                .filter("scale", 1280, 720, out_color_matrix="bt709", out_range="tv")
                .filter("setsar", 1)
                .filter("fps", fps=30, round="near")
                .filter("format", "yuv420p")
                .filter("setpts", "PTS-STARTPTS")
                .filter("fade", type="out", start_time=fade_st, duration=fade_dur)
            )
            intro_a = (
                intro_in.audio
                .filter("aresample", TARGET_RATE)
                .filter("asetpts", "PTS-STARTPTS")
                .filter("apad")
                .filter("atrim", end=intro_duration)
                .filter("afade", type="out", start_time=fade_st, duration=fade_dur)
            )

            main_in = ffmpeg.input(mixed_video_path)
            main_v = (
                main_in.video
                .filter("scale", 1280, 720, out_color_matrix="bt709", out_range="tv")
                .filter("setsar", 1)
                .filter("fps", fps=30, round="near")
                .filter("format", "yuv420p")
                .filter("setpts", "PTS-STARTPTS")
            )
            
            # Burn styled subtitles into main story video (perfect sync with narration)
            if has_subtitles:
                print(f"  [Subtitles] 🔥 Burning styled subtitles into video stream: {safe_ass_path}")
                main_v = main_v.filter("ass", safe_ass_path)
                
            main_v = main_v.filter("fade", type="in", start_time=0, duration=0.3)
            
            main_a = (
                main_in.audio
                .filter("aresample", TARGET_RATE)
                .filter("asetpts", "PTS-STARTPTS")
            )

            joined_v = ffmpeg.concat(intro_v, main_v, v=1, a=0)
            joined_a = ffmpeg.concat(intro_a, main_a, v=0, a=1)
            out = ffmpeg.output(
                joined_v, joined_a, output_path,
                vcodec="libx264", acodec="aac",
                ac=TARGET_CHANNELS, ar=TARGET_RATE,
                pix_fmt="yuv420p",
                movflags="+faststart",
                **{"crf": "18", "preset": "fast"}
            )
            try:
                ffmpeg.run(out, quiet=True, overwrite_output=True)
            except ffmpeg.Error as e:
                print("FFmpeg Error (intro concat):", e.stderr.decode("utf8") if e.stderr else str(e))
                raise
        else:
            if has_subtitles:
                print(f"\n[Sync] Step D: Burning styled subtitles into final video (no intro)...")
                target_w = 1920 if channel_type == "cartoon_story" else 1280
                target_h = 1080 if channel_type == "cartoon_story" else 720
                main_in = ffmpeg.input(mixed_video_path)
                main_v = (
                    main_in.video
                    .filter("scale", target_w, target_h, out_color_matrix="bt709", out_range="tv")
                    .filter("setsar", 1)
                    .filter("fps", fps=30, round="near")
                    .filter("format", "yuv420p")
                    .filter("setpts", "PTS-STARTPTS")
                    .filter("ass", safe_ass_path)
                )
                main_a = (
                    main_in.audio
                    .filter("aresample", TARGET_RATE)
                    .filter("asetpts", "PTS-STARTPTS")
                )
                out = ffmpeg.output(
                    main_v, main_a, output_path,
                    vcodec="libx264", acodec="aac",
                    ac=TARGET_CHANNELS, ar=TARGET_RATE,
                    pix_fmt="yuv420p",
                    movflags="+faststart",
                    **{"crf": "18", "preset": "fast"}
                )
                ffmpeg.run(out, quiet=True, overwrite_output=True)
            else:
                ffmpeg.output(ffmpeg.input(mixed_video_path), output_path, c="copy", movflags="+faststart").run(
                    quiet=True, overwrite_output=True
                )

        if safe_ass_cleanup and os.path.exists(safe_ass_cleanup):
            try:
                os.remove(safe_ass_cleanup)
            except Exception:
                pass

        print(f"\n[Sync] ✅ Final output: {output_path}")
