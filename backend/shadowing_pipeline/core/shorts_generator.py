"""YouTube Shorts Generator (Vertical 9:16 - 1080x1920).

Reuses generated speech audio and whisper timestamps to render standalone
vertical mobile video clips with hook header, centered text card, illustration,
waveform bars, and channel call-to-action end text.
"""

import copy
import json
import logging
import math
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from shadowing_pipeline.core.audio_builder import AudioBuilder
from shadowing_pipeline.core.schema import ShadowScript, ShortsItem
from shadowing_pipeline.core.timeline import TimelineEvent

logger = logging.getLogger("shadowing_pipeline.shorts")
PACKAGE_DIR = Path(__file__).resolve().parent.parent


class ShortsGenerator:
    def __init__(self, config: Optional[Dict] = None, theme_dict: Optional[Dict] = None):
        self.config = config or {}
        self.width = 1080
        self.height = 1920
        self.fps = 30

        # Load fonts
        font_dir = PACKAGE_DIR / "assets" / "fonts"
        bold_font_path = font_dir / "Poppins-Bold.ttf"
        xbold_font_path = font_dir / "Poppins-ExtraBold.ttf"

        if not bold_font_path.exists():
            bold_font_path = Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf")
        if not xbold_font_path.exists():
            xbold_font_path = Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf")

        self.font_hook = ImageFont.truetype(str(xbold_font_path), 46)
        self.font_main = ImageFont.truetype(str(bold_font_path), 50)
        self.font_badge = ImageFont.truetype(str(bold_font_path), 28)
        self.font_cta = ImageFont.truetype(str(xbold_font_path), 32)
        self.font_small = ImageFont.truetype(str(bold_font_path), 24)

        # Settings
        s_cfg = self.config.get("shorts", {})
        self.hook_color = tuple(s_cfg.get("hook_color", [255, 235, 100]))
        self.end_card_text = s_cfg.get("end_card_text", "Full lesson on our channel")
        self.base_background = self._create_vertical_background()

        # Reel/Shorts videos use clean procedural gradient background only (no image background)
        self.illustration_img = None

    def _create_vertical_background(self) -> Image.Image:
        """Creates vertical 1080x1920 gradient background."""
        top_col = np.array([255, 145, 40], dtype=np.float32)
        bot_col = np.array([255, 215, 75], dtype=np.float32)

        y_factors = np.linspace(0.0, 1.0, self.height)[:, None, None]
        gradient = top_col + (bot_col - top_col) * y_factors
        grad_img = Image.fromarray(
            np.tile(gradient, (1, self.width, 1)).astype(np.uint8), mode="RGB"
        )

        overlay = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        wave_rgba = (255, 255, 255, 30)

        for offset in range(-200, self.height + 300, 180):
            points = []
            for x in range(0, self.width + 40, 30):
                y = offset + int(45 * math.sin(x * 0.005 + offset * 0.008))
                points.append((x, y))
            draw.line(points, fill=wave_rgba, width=3)

        grad_img.paste(overlay, (0, 0), overlay)
        return grad_img

    def render_vertical_frame(
        self,
        hook_text: str,
        event: TimelineEvent,
        local_time: float,
        is_speech: bool,
        wf_bars: np.ndarray,
    ) -> Image.Image:
        """Renders a single 1080x1920 frame."""
        frame = self.base_background.copy()
        draw = ImageDraw.Draw(frame, "RGBA")

        # 1. Top Hook Banner (Safe Zone y=180..340)
        hk_lines = []
        words = hook_text.split()
        curr_l = []
        for w in words:
            curr_l.append(w)
            bbox = self.font_hook.getbbox(" ".join(curr_l))
            if (bbox[2] - bbox[0]) > 880 and len(curr_l) > 1:
                curr_l.pop()
                hk_lines.append(" ".join(curr_l))
                curr_l = [w]
        if curr_l:
            hk_lines.append(" ".join(curr_l))

        line_h = 58
        total_hk_h = len(hk_lines) * line_h + 30
        hk_y0 = 200
        draw.rounded_rectangle(
            [70, hk_y0, self.width - 70, hk_y0 + total_hk_h],
            radius=20,
            fill=(30, 24, 20, 215),
            outline=(255, 255, 255, 80),
            width=2,
        )
        curr_y = hk_y0 + 15
        for l in hk_lines:
            draw.text(
                (self.width // 2, curr_y + line_h // 2),
                l,
                font=self.font_hook,
                fill=self.hook_color,
                anchor="mm",
            )
            curr_y += line_h

        # 2. Status Badge (Listen vs Your turn)
        badge_y = hk_y0 + total_hk_h + 50
        main_label = "Listen" if is_speech else "Your turn"
        badge_bg = (42, 140, 80) if is_speech else (235, 85, 25)
        b_bbox = self.font_badge.getbbox(main_label)
        bw = (b_bbox[2] - b_bbox[0]) + 40
        bh = (b_bbox[3] - b_bbox[1]) + 24
        bx = (self.width - bw) // 2
        draw.rounded_rectangle([bx, badge_y, bx + bw, badge_y + bh], radius=14, fill=badge_bg + (245,))
        draw.text((bx + bw // 2, badge_y + bh // 2), main_label, font=self.font_badge, fill=(255, 255, 255), anchor="mm")

        # 3. Center Third Text Card (y=620..1150)
        card_y0 = badge_y + bh + 30
        card_w = self.width - 140
        card_x0 = 70
        card_x1 = card_x0 + card_w

        # Word layout for 1080p vertical
        max_text_w = card_w - 60
        font = self.font_main
        space_bbox = font.getbbox(" ")
        space_w = space_bbox[2] - space_bbox[0]
        ascent, descent = font.getmetrics()
        text_line_h = ascent + descent
        spacing = 20

        lines: List[List[Dict[str, Any]]] = [[]]
        cx = card_x0 + 30
        cy = card_y0 + 40
        word_timings = event.word_timings or []

        stress_clean_set = set()
        if event.stress_words:
            for sw in event.stress_words:
                c = re.sub(r"^[^\w]+|[^\w]+$", "", str(sw)).lower()
                if c:
                    stress_clean_set.add(c)

        for w_info in word_timings:
            w_str = w_info["word"]
            bbox = font.getbbox(w_str)
            w_w = bbox[2] - bbox[0]
            w_h = bbox[3] - bbox[1]
            if cx + w_w > card_x1 - 30 and lines[-1]:
                cy += text_line_h + spacing
                cx = card_x0 + 30
                lines.append([])
            lines[-1].append({"word": w_str, "start": w_info["start"], "end": w_info["end"], "x": cx, "y": cy, "w": w_w, "h": w_h})
            cx += w_w + space_w

        total_card_h = (cy - card_y0) + text_line_h + 50
        draw.rounded_rectangle(
            [card_x0, card_y0, card_x1, card_y0 + total_card_h],
            radius=24,
            fill=(255, 255, 255, 185),
            outline=(255, 255, 255, 220),
            width=2,
        )

        # Active word pill index
        active_w_idx = -1
        last_spk_idx = -1
        if is_speech and event.word_timings:
            for idx, w_info in enumerate(event.word_timings):
                if w_info["start"] <= local_time <= w_info["end"]:
                    active_w_idx = idx
                    last_spk_idx = idx
                    break
                elif local_time > w_info["end"]:
                    last_spk_idx = idx

        g_idx = 0
        stress_color = (225, 110, 15)
        for line in lines:
            for item in line:
                wx = item["x"]
                wy = item["y"]
                w_str = item["word"]
                ww = item["w"]
                c_w = re.sub(r"^[^\w]+|[^\w]+$", "", w_str).lower()
                is_stress = c_w in stress_clean_set

                if not is_speech:
                    col = stress_color if is_stress else (32, 28, 26)
                    draw.text((wx, wy), w_str, font=font, fill=col)
                else:
                    if g_idx == active_w_idx:
                        pill_rect = [wx - 12, wy + 6, wx + ww + 12, wy + 74]
                        draw.rounded_rectangle(pill_rect, radius=12, fill=(255, 255, 255, 255), outline=stress_color if is_stress else (255, 235, 180, 255), width=2)
                        t_col = stress_color if is_stress else (25, 20, 18)
                        draw.text((wx, wy), w_str, font=font, fill=t_col)
                    elif g_idx <= last_spk_idx:
                        draw.text((wx, wy), w_str, font=font, fill=stress_color if is_stress else (32, 28, 26))
                    else:
                        draw.text((wx, wy), w_str, font=font, fill=stress_color if is_stress else (140, 115, 95))
                g_idx += 1

        # 4. Waveform Bars or Pause Progress
        bar_y = card_y0 + total_card_h + 40
        if not is_speech:
            # Drain countdown bar
            total_pause = float(event.pause_countdown_total or event.duration or 3.0)
            rem = max(0.0, total_pause - local_time)
            frac = max(0.0, min(1.0, rem / total_pause if total_pause > 0 else 0.0))
            pw = self.width - 180
            px = 90
            ph = 16
            draw.rounded_rectangle([px, bar_y, px + pw, bar_y + ph], radius=ph // 2, fill=(255, 255, 255, 80))
            fill_col = (253, 224, 71) if frac <= 0.20 else (74, 222, 128)
            fill_w = int(round(pw * frac))
            if fill_w > 0:
                draw.rounded_rectangle([px, bar_y, px + fill_w, bar_y + ph], radius=ph // 2, fill=fill_col + (240,))
        else:
            # Waveform bars
            num_bars = 40
            bar_w = 8
            gap = 6
            tot_w = num_bars * bar_w + (num_bars - 1) * gap
            sx = (self.width - tot_w) // 2
            for bi in range(num_bars):
                val = float(wf_bars[bi]) if bi < len(wf_bars) else 0.0
                h = 6 + val * 55
                draw.rounded_rectangle([sx + bi * (bar_w + gap), bar_y + 35 - h, sx + bi * (bar_w + gap) + bar_w, bar_y + 35], radius=3, fill=(255, 255, 255, 230))

        # 5. Lower Third: Illustration
        if self.illustration_img:
            ix = (self.width - self.illustration_img.width) // 2
            iy = 1250
            frame.paste(self.illustration_img, (ix, iy), self.illustration_img)

        # 6. Bottom End Card Banner
        cta_y = 1790
        cta_bbox = self.font_cta.getbbox(self.end_card_text)
        cw = (cta_bbox[2] - cta_bbox[0]) + 50
        ch = (cta_bbox[3] - cta_bbox[1]) + 24
        cx = (self.width - cw) // 2
        draw.rounded_rectangle([cx, cta_y, cx + cw, cta_y + ch], radius=16, fill=(35, 28, 24, 220), outline=(255, 255, 255, 80), width=1)
        draw.text((cx + cw // 2, cta_y + ch // 2), self.end_card_text, font=self.font_cta, fill=(255, 255, 255, 230), anchor="mm")

        return frame

    def generate_short(
        self,
        short_item: ShortsItem,
        all_events: List[TimelineEvent],
        out_path: Union[str, Path],
    ) -> Optional[str]:
        """Renders one vertical 9:16 Short MP4 using the cached events matching segment_ids."""
        out_file = Path(out_path).resolve()
        out_file.parent.mkdir(parents=True, exist_ok=True)

        target_ids = set(short_item.segment_ids)
        # Check if all segment_ids exist in the events
        available_ids = {ev.segment_id for ev in all_events}
        # Also handle line IDs like pair_01_L1
        matched_events: List[TimelineEvent] = []

        for tid in short_item.segment_ids:
            found = [ev for ev in all_events if ev.segment_id == tid or ev.segment_id.startswith(f"{tid}_")]
            if not found:
                logger.error(
                    "Short '%s': segment_id '%s' was not found in the script! Skipping short.",
                    short_item.title,
                    tid,
                )
                return None
            matched_events.extend(found)

        if not matched_events:
            logger.error("Short '%s': no events found to render.", short_item.title)
            return None

        # Re-clock matched events starting from 0.0s
        cloned_events: List[TimelineEvent] = []
        clock = 0.0
        for ev in matched_events:
            c_ev = copy.copy(ev)
            c_ev.start_time = round(clock, 3)
            c_ev.end_time = round(clock + c_ev.duration, 3)
            cloned_events.append(c_ev)
            clock += c_ev.duration

        total_dur = clock
        total_frames = int(math.ceil(total_dur * self.fps))

        with tempfile.TemporaryDirectory() as td:
            temp_path = Path(td)
            # Assemble audio
            audio_builder = AudioBuilder(temp_path, config=self.config)
            short_master_wav = str(temp_path / "short_master.wav")
            audio_builder.assemble_master_audio(cloned_events, short_master_wav)
            amp_matrix = audio_builder.extract_frame_amplitudes(short_master_wav, fps=self.fps, num_bars=40)

            # FFmpeg encoding command for vertical 1080x1920
            cmd = [
                "ffmpeg",
                "-y",
                "-f",
                "rawvideo",
                "-vcodec",
                "rawvideo",
                "-s",
                f"{self.width}x{self.height}",
                "-pix_fmt",
                "rgb24",
                "-r",
                str(self.fps),
                "-i",
                "-",
                "-i",
                short_master_wav,
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-preset",
                "veryfast",
                "-crf",
                "20",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-shortest",
                str(out_file),
            ]

            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

            curr_idx = 0
            for f in range(total_frames):
                t_sec = f / float(self.fps)
                while curr_idx + 1 < len(cloned_events) and t_sec >= cloned_events[curr_idx + 1].start_time:
                    curr_idx += 1

                ev = cloned_events[curr_idx]
                loc_t = max(0.0, t_sec - ev.start_time)
                is_spk = ev.type == "speech"
                wf_bars = amp_matrix[f] if f < len(amp_matrix) else np.zeros(40, dtype=np.float32)

                frame_img = self.render_vertical_frame(
                    hook_text=short_item.hook_text,
                    event=ev,
                    local_time=loc_t,
                    is_speech=is_spk,
                    wf_bars=wf_bars,
                )
                proc.stdin.write(frame_img.tobytes())

            proc.stdin.close()
            proc.wait()
            if proc.returncode != 0:
                err = proc.stderr.read().decode("utf-8", errors="replace")
                logger.error("FFmpeg failed encoding short '%s': %s", short_item.title, err)
                return None

        logger.info("✅ Short exported: %s", out_file)
        return str(out_file)


def export_all_shorts(
    script: ShadowScript,
    all_events: List[TimelineEvent],
    output_dir: Union[str, Path],
    config: Optional[Dict] = None,
    progress_callback: Optional[Any] = None,
) -> List[str]:
    """Generates all configured Shorts into output_dir/shorts/."""
    out_dir = Path(output_dir).resolve() / "shorts"
    out_dir.mkdir(parents=True, exist_ok=True)

    if not script.shorts:
        return []

    generator = ShortsGenerator(config=config)
    results = []
    total = len(script.shorts)

    for idx, s_item in enumerate(script.shorts, start=1):
        if progress_callback:
            progress_callback(idx - 1, total, ((idx - 1) / total) * 100.0)
        target_mp4 = out_dir / f"short_{idx:02d}.mp4"
        res = generator.generate_short(s_item, all_events, target_mp4)
        if res:
            results.append(res)
        if progress_callback:
            progress_callback(idx, total, (idx / total) * 100.0)

    return results

