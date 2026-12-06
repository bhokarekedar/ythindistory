"""Vertical 9:16 Reels Renderer (1080x1920).

Standalone renderer for Instagram Reels and YouTube Shorts with safe-zone-aware
hook banner, listen/your-turn badge, karaoke word highlighting, waveform/countdown,
and bottom CTA placement above platform UI overlays.
"""

import logging
import math
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from shadowing_pipeline.core.audio_builder import AudioBuilder
from shadowing_pipeline.core.timeline import TimelineEvent

logger = logging.getLogger("shadowing_pipeline.reels_renderer")
PACKAGE_DIR = Path(__file__).resolve().parent.parent


class ReelsRenderer:
    """Renders standalone 1080x1920 (9:16) vertical Reel MP4s."""

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self.config = config or {}
        canvas = self.config.get("canvas", {})
        self.width = int(canvas.get("width", 1080))
        self.height = int(canvas.get("height", 1920))
        self.fps = int(canvas.get("fps", 30))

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

        r_cfg = self.config.get("reels", {})
        self.hook_color = tuple(r_cfg.get("hook_color", [255, 235, 100]))
        self.channel_name = r_cfg.get("channel_name", "Shadow English Daily")
        self.cta_y = int(r_cfg.get("cta_y", 1440))
        self.logo_img = self._load_logo(r_cfg.get("logo_path", "assets/images/logo.png"))
        self.scenario: Optional[str] = None
        self.characters: Dict[str, Optional[Image.Image]] = {}
        self.set_scenario(None)
        self.base_background = self._create_vertical_background()

    def set_scenario(self, scenario_name: Optional[str]) -> None:
        """Loads scenario-specific character cutouts (with fallback to default characters)."""
        self.scenario = scenario_name
        self.characters = {
            "teacher": self._load_character("teacher"),
            "speaker_a": self._load_character("speaker_a"),
            "speaker_b": self._load_character("speaker_b"),
        }

    def _load_character(self, role: str) -> Optional[Image.Image]:
        """Loads and scales a transparent character PNG for 9:16 Reels."""
        cand_names = [f"{role}.png", f"{role}.jpg"]
        if role == "speaker_a":
            cand_names.extend(["emma.png", "emma.jpg", "speaker_a_default.png"])
        elif role == "speaker_b":
            cand_names.extend(["alex.png", "alex.jpg", "speaker_b_default.png"])
        elif role == "teacher":
            cand_names.extend(["teacher_default.png", "host.png"])

        cand_dirs = []
        if self.scenario:
            cand_dirs.append(PACKAGE_DIR / "assets" / "scenarios" / self.scenario)
        cand_dirs.extend([
            PACKAGE_DIR / "assets" / "characters",
            PACKAGE_DIR / "assets" / "scenarios" / "general",
        ])

        for cdir in cand_dirs:
            for cname in cand_names:
                cpath = cdir / cname
                if cpath.exists():
                    try:
                        im = Image.open(cpath).convert("RGBA")
                        im.thumbnail((460, 600), Image.Resampling.LANCZOS)
                        return im
                    except Exception as e:
                        logger.warning("Failed to load Reels character %s: %s", cpath, e)
        return None

    def _resolve_character(self, event: TimelineEvent) -> Optional[Image.Image]:
        """Selects teacher, speaker_a, or speaker_b cutout for the current event."""
        speaker = getattr(event, "speaker", "") or ""
        side = getattr(event, "speaker_side", None)
        spk_lower = speaker.lower()
        if side == "left" or "speaker_a" in spk_lower or "emma" in spk_lower:
            return self.characters.get("speaker_a")
        if side == "right" or "speaker_b" in spk_lower or "alex" in spk_lower:
            return self.characters.get("speaker_b")
        return self.characters.get("teacher")

    def _load_logo(self, logo_path: Optional[str]) -> Optional[Image.Image]:
        """Loads and scales the channel logo for the vertical brand pill."""
        if not logo_path:
            return None
        p = Path(logo_path)
        if not p.is_absolute():
            p = PACKAGE_DIR / logo_path
        if not p.exists():
            logger.warning("Reels logo not found at %s", p)
            return None
        try:
            img = Image.open(p).convert("RGBA")
            img.thumbnail((84, 50), Image.Resampling.LANCZOS)
            return img
        except Exception as e:
            logger.warning("Failed to load Reels logo %s: %s", p, e)
            return None

    def _create_vertical_background(self) -> Image.Image:
        """Creates vertical 1080x1920 gradient background with subtle wave lines."""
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
        end_text: Optional[str] = None,
    ) -> Image.Image:
        """Renders a single 1080x1920 Reel frame."""
        frame = self.base_background.copy()
        draw = ImageDraw.Draw(frame, "RGBA")

        # 1. Top Hook Banner (Safe Zone y=200+)
        hk_lines: List[str] = []
        curr_l: List[str] = []
        for w in hook_text.split():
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
        for line_str in hk_lines:
            draw.text(
                (self.width // 2, curr_y + line_h // 2),
                line_str,
                font=self.font_hook,
                fill=self.hook_color,
                anchor="mm",
            )
            curr_y += line_h

        # 2. Status Badge (Listen vs Your turn, with recall_prompt 3-phase badges)
        badge_y = hk_y0 + total_hk_h + 45
        sub_type = getattr(event, "sub_type", "") or ""
        if sub_type == "recall_prompt_listen":
            main_label = "QUICK TEST"
            badge_bg = (37, 99, 235)
        elif sub_type == "recall_user_turn":
            main_label = "YOUR TURN — ANSWER OUT LOUD"
            badge_bg = (235, 85, 25)
        elif sub_type == "recall_model_answer":
            main_label = "MODEL ANSWER"
            badge_bg = (22, 163, 74)
        else:
            main_label = "Listen" if is_speech else "Your turn"
            badge_bg = (42, 140, 80) if is_speech else (235, 85, 25)
        b_bbox = self.font_badge.getbbox(main_label)
        bw = (b_bbox[2] - b_bbox[0]) + 40
        bh = (b_bbox[3] - b_bbox[1]) + 24
        bx = (self.width - bw) // 2
        draw.rounded_rectangle([bx, badge_y, bx + bw, badge_y + bh], radius=14, fill=badge_bg + (245,))
        draw.text(
            (bx + bw // 2, badge_y + bh // 2),
            main_label,
            font=self.font_badge,
            fill=(255, 255, 255),
            anchor="mm",
        )

        # 3. Center Text Card
        card_y0 = badge_y + bh + 30
        card_w = self.width - 140
        card_x0 = 70
        card_x1 = card_x0 + card_w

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
                cleaned = re.sub(r"^[^\w]+|[^\w]+$", "", str(sw)).lower()
                if cleaned:
                    stress_clean_set.add(cleaned)

        for w_info in word_timings:
            w_str = w_info["word"]
            bbox = font.getbbox(w_str)
            w_w = bbox[2] - bbox[0]
            w_h = bbox[3] - bbox[1]
            if cx + w_w > card_x1 - 30 and lines[-1]:
                cy += text_line_h + spacing
                cx = card_x0 + 30
                lines.append([])
            lines[-1].append(
                {
                    "word": w_str,
                    "start": w_info["start"],
                    "end": w_info["end"],
                    "x": cx,
                    "y": cy,
                    "w": w_w,
                    "h": w_h,
                }
            )
            cx += w_w + space_w

        is_recall_dimmed = sub_type == "recall_user_turn"
        total_card_h = (cy - card_y0) + text_line_h + 50
        draw.rounded_rectangle(
            [card_x0, card_y0, card_x1, card_y0 + total_card_h],
            radius=24,
            fill=(255, 255, 255, 145 if is_recall_dimmed else 185),
            outline=(255, 255, 255, 190 if is_recall_dimmed else 220),
            width=2,
        )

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
                    if is_recall_dimmed:
                        col = (195, 120, 55) if is_stress else (85, 75, 70)
                    else:
                        col = stress_color if is_stress else (32, 28, 26)
                    draw.text((wx, wy), w_str, font=font, fill=col)
                else:
                    if g_idx == active_w_idx:
                        pill_rect = [wx - 12, wy + 6, wx + ww + 12, wy + 74]
                        draw.rounded_rectangle(
                            pill_rect,
                            radius=12,
                            fill=(255, 255, 255, 255),
                            outline=stress_color if is_stress else (255, 235, 180, 255),
                            width=2,
                        )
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
            if sub_type == "recall_user_turn":
                sec_lbl = f"{max(1, int(math.ceil(rem)))}s"
                draw.text(
                    (self.width // 2, bar_y + ph + 24),
                    sec_lbl,
                    font=self.font_badge,
                    fill=(255, 255, 255, 240),
                    anchor="mm",
                )
        else:
            num_bars = 40
            bar_w = 8
            gap = 6
            tot_w = num_bars * bar_w + (num_bars - 1) * gap
            sx = (self.width - tot_w) // 2
            for bi in range(num_bars):
                val = float(wf_bars[bi]) if bi < len(wf_bars) else 0.0
                h = 6 + val * 55
                draw.rounded_rectangle(
                    [sx + bi * (bar_w + gap), bar_y + 35 - h, sx + bi * (bar_w + gap) + bar_w, bar_y + 35],
                    radius=3,
                    fill=(255, 255, 255, 230),
                )

        # 5. Bottom-Right Character (anchored firmly to bottom edge, no mid-air floating)
        char_img = self._resolve_character(event)
        if char_img:
            if is_speech:
                pulse = 1.0 + 0.012 * math.sin(local_time * 2.8)
                pw = int(round(char_img.width * pulse))
                ph = int(round(char_img.height * pulse))
                draw_char = char_img.resize((pw, ph), Image.Resampling.BILINEAR)
            else:
                draw_char = char_img
            char_x = self.width - draw_char.width - 20
            char_y = self.height - draw_char.height
            frame.paste(draw_char, (char_x, char_y), draw_char)

        # 6. Centered Channel Brand Pill (Logo + Channel Name)
        if self.logo_img or self.channel_name:
            cta_y = max(bar_y + 70, 1180)
            if char_img:
                cta_y = min(cta_y, (self.height - char_img.height) - 95)
            else:
                cta_y = min(cta_y, self.height - 460)
            pad_x = 24
            pad_y = 12
            gap = 14 if (self.logo_img and self.channel_name) else 0
            brand_font = self.font_cta

            logo_w = self.logo_img.width if self.logo_img else 0
            logo_h = self.logo_img.height if self.logo_img else 0

            text_w, text_h = 0, 0
            if self.channel_name:
                t_bbox = brand_font.getbbox(self.channel_name)
                text_w = t_bbox[2] - t_bbox[0]
                text_h = t_bbox[3] - t_bbox[1]

            cw = pad_x * 2 + logo_w + gap + text_w
            ch = max(logo_h, text_h) + pad_y * 2
            cx_box = (self.width - cw) // 2

            draw.rounded_rectangle(
                [cx_box, cta_y, cx_box + cw, cta_y + ch],
                radius=18,
                fill=(35, 28, 24, 225),
                outline=(255, 255, 255, 95),
                width=2,
            )

            curr_x = cx_box + pad_x
            if self.logo_img:
                ly = cta_y + (ch - logo_h) // 2
                frame.paste(self.logo_img, (curr_x, ly), self.logo_img)
                curr_x += logo_w + gap

            if self.channel_name:
                draw.text(
                    (curr_x + text_w // 2, cta_y + ch // 2),
                    self.channel_name,
                    font=brand_font,
                    fill=(255, 255, 255, 245),
                    anchor="mm",
                )

        return frame

    def render_reel(
        self,
        hook_text: str,
        events: List[TimelineEvent],
        out_path: Union[str, Path],
        end_text: Optional[str] = None,
    ) -> Optional[str]:
        """Renders a complete vertical 9:16 Reel MP4 from its TimelineEvents."""
        if not events:
            logger.error("Cannot render Reel '%s': no timeline events.", hook_text)
            return None

        out_file = Path(out_path).resolve()
        out_file.parent.mkdir(parents=True, exist_ok=True)
        tmp_out_file = out_file.with_suffix(".tmp.mp4")
        if tmp_out_file.exists():
            tmp_out_file.unlink()
        total_dur = events[-1].end_time
        total_frames = int(math.ceil(total_dur * self.fps))

        with tempfile.TemporaryDirectory() as td:
            temp_path = Path(td)
            audio_builder = AudioBuilder(temp_path, config=self.config)
            reel_master_wav = str(temp_path / "reel_master.wav")
            audio_builder.assemble_master_audio(events, reel_master_wav)
            amp_matrix = audio_builder.extract_frame_amplitudes(reel_master_wav, fps=self.fps, num_bars=40)
            ffmpeg_log = temp_path / "ffmpeg_stderr.log"

            cmd = [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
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
                reel_master_wav,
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
                str(tmp_out_file),
            ]

            with open(ffmpeg_log, "w", encoding="utf-8") as log_fh:
                with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=log_fh) as proc:
                    curr_idx = 0
                    for f in range(total_frames):
                        t_sec = f / float(self.fps)
                        while curr_idx + 1 < len(events) and t_sec >= events[curr_idx + 1].start_time:
                            curr_idx += 1

                        ev = events[curr_idx]
                        loc_t = max(0.0, t_sec - ev.start_time)
                        is_spk = ev.type == "speech"
                        wf_bars = amp_matrix[f] if f < len(amp_matrix) else np.zeros(40, dtype=np.float32)

                        frame_img = self.render_vertical_frame(
                            hook_text=hook_text,
                            event=ev,
                            local_time=loc_t,
                            is_speech=is_spk,
                            wf_bars=wf_bars,
                            end_text=end_text,
                        )
                        proc.stdin.write(frame_img.tobytes())

                    proc.stdin.close()
                    proc.wait()
                    if proc.returncode != 0:
                        err_text = ffmpeg_log.read_text(encoding="utf-8", errors="replace")
                        if tmp_out_file.exists():
                            tmp_out_file.unlink()
                        logger.error("FFmpeg failed encoding Reel: %s", err_text)
                        return None

        tmp_out_file.replace(out_file)
        logger.info("Reel exported: %s", out_file)
        return str(out_file)

