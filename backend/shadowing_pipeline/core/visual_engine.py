"""Visual Rendering Engine for English Shadowing Videos.

Renders 1920x1080 frames with:
- Warm orange-yellow gradient background with soft wavy curves
- Left 65% text layout with dynamic word pill highlighting
- Top badge (Listen, Your turn, Dialogue, Section, Question)
- Right side illustration area and bottom-right channel logo
- Animated audio waveform bars along the bottom
- Smooth progress bar during silence/your-turn intervals
- Full-screen centered layout for section title cards
"""

import json
import logging
import math
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from shadowing_pipeline.core.scene_manager import load_and_prepare_scene_image
from shadowing_pipeline.core.timeline import TimelineEvent


logger = logging.getLogger("shadowing_pipeline.visual_engine")
PACKAGE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_THEME_PATH = PACKAGE_DIR / "config" / "theme.json"


class VisualEngine:
    def __init__(
        self,
        theme_config_path: Optional[str] = None,
        app_config: Optional[Dict] = None,
    ):
        cfg_path = Path(theme_config_path) if theme_config_path else DEFAULT_THEME_PATH
        if not cfg_path.exists():
            cfg_path = DEFAULT_THEME_PATH

        with open(cfg_path, "r", encoding="utf-8") as f:
            self.theme = json.load(f)

        self.config = app_config or {}
        if not self.config:
            default_app_cfg = PACKAGE_DIR / "config" / "config.json"
            if default_app_cfg.exists():
                try:
                    with open(default_app_cfg, "r", encoding="utf-8") as f:
                        self.config = json.load(f)
                except Exception:
                    self.config = {}

        self.width = self.theme["canvas"]["width"]
        self.height = self.theme["canvas"]["height"]
        self.fps = self.theme["canvas"]["fps"]

        # Load fonts
        font_bold_path = self._resolve_path(self.theme["typography"]["font_bold"])
        font_xbold_path = self._resolve_path(self.theme["typography"]["font_extrabold"])

        self.font_main = ImageFont.truetype(
            font_bold_path, self.theme["typography"]["font_size_main"]
        )
        self.font_title = ImageFont.truetype(
            font_xbold_path, self.theme["typography"]["font_size_title"]
        )
        self.font_badge = ImageFont.truetype(
            font_bold_path, self.theme["typography"]["font_size_badge"]
        )
        self.font_small = ImageFont.truetype(font_bold_path, 22)

        # Scenario support
        self.scenario: Optional[str] = None

        # Pre-render base background
        self.base_background = self._create_base_background()

        # Load static assets
        self.illustration_img = self._load_image(
            self.theme["layout"]["illustration_path"], max_size=(560, 680)
        )
        self.logo_img = self._load_image(
            self.theme["layout"]["logo_path"], max_size=(260, 100)
        )

        # Dynamic character assets: Teacher (host/narration), Speaker A (Emma/interviewer), Speaker B (Alex/candidate)
        self.characters: Dict[str, Optional[Image.Image]] = {
            "teacher": self._load_character("teacher"),
            "speaker_a": self._load_character("speaker_a"),
            "speaker_b": self._load_character("speaker_b"),
        }

        # Cache for word wrap layouts: event_id -> layout dict
        self._layout_cache: Dict[int, Dict[str, Any]] = {}
        # Cache for loaded scene images
        self._scene_cache: Dict[str, Optional[Image.Image]] = {}

    def _resolve_path(self, rel_path: str) -> str:
        """Finds file relative to workspace root or file itself."""
        p = Path(rel_path)
        if p.exists():
            return str(p.resolve())
        # Try relative to PACKAGE_DIR
        sub = rel_path.replace("backend/", "").replace("shadowing_pipeline/", "")
        pkg_p = PACKAGE_DIR / sub
        if pkg_p.exists():
            return str(pkg_p.resolve())
        # Check assets/images or assets/fonts
        for subfolder in ["assets/images", "assets/fonts", "assets"]:
            cand = PACKAGE_DIR / subfolder / p.name
            if cand.exists():
                return str(cand.resolve())
        root_p = PACKAGE_DIR.parent.parent / rel_path
        if root_p.exists():
            return str(root_p.resolve())
        # Try fallback system fonts if not found
        return "/System/Library/Fonts/Supplemental/Arial Bold.ttf"

    def _load_image(self, rel_path: Optional[str], max_size: Tuple[int, int]) -> Optional[Image.Image]:
        if not rel_path:
            return None
        path = self._resolve_path(rel_path)
        if os.path.exists(path):
            img = Image.open(path).convert("RGBA")
            img.thumbnail(max_size, Image.Resampling.LANCZOS)
            return img
        return None

    def _load_character(self, role: str) -> Optional[Image.Image]:
        """Loads transparent PNG character for teacher, speaker_a, or speaker_b."""
        cand_names = [f"{role}.png", f"{role}.jpg"]
        if role == "speaker_a":
            cand_names.extend(["emma.png", "emma.jpg", "speaker_a_default.png"])
        elif role == "speaker_b":
            cand_names.extend(["alex.png", "alex.jpg", "speaker_b_default.png"])
        elif role == "teacher":
            cand_names.extend(["teacher_default.png", "host.png"])

        cand_dirs = []
        if getattr(self, "scenario", None):
            cand_dirs.append(PACKAGE_DIR / "assets" / "scenarios" / self.scenario)
            cand_dirs.append(Path("assets/scenarios") / self.scenario)
            cand_dirs.append(Path("backend/shadowing_pipeline/assets/scenarios") / self.scenario)
        cand_dirs.extend([
            PACKAGE_DIR / "assets" / "characters",
            PACKAGE_DIR / "assets" / "scenarios" / "general",
            PACKAGE_DIR / "assets" / "images",
            Path("assets/characters"),
            Path("backend/shadowing_pipeline/assets/characters"),
        ])
        for cdir in cand_dirs:
            for cname in cand_names:
                cpath = cdir / cname
                if cpath.exists():
                    try:
                        im = Image.open(cpath).convert("RGBA")
                        # Scale to consistent presenter height (760px) so character anchors cleanly flush to bottom
                        target_h = 760
                        scale = target_h / float(im.height)
                        new_w = int(round(im.width * scale))
                        return im.resize((new_w, target_h), Image.Resampling.LANCZOS)
                    except Exception as e:
                        logger.warning(f"Failed to load character {cpath}: {e}")
        return None

    def set_scenario(self, scenario_name: str):
        """Switches visual engine to a specific scenario (updates bg and character cutouts)."""
        self.scenario = scenario_name
        self.base_background = self._create_base_background()
        self.characters = {
            "teacher": self._load_character("teacher"),
            "speaker_a": self._load_character("speaker_a"),
            "speaker_b": self._load_character("speaker_b"),
        }
        self._scene_cache.clear()
        self._layout_cache.clear()

    def _create_base_background(self) -> Image.Image:
        """Loads custom background image (scaled/cropped to 1080p), dynamically resolved per scenario or falling back to theme."""
        # 1. Try scenario-specific background if scenario is active
        if getattr(self, "scenario", None):
            cand_bgs = [
                PACKAGE_DIR / "assets" / "scenarios" / self.scenario / "bg.png",
                PACKAGE_DIR / "assets" / "scenarios" / self.scenario / "bg.jpg",
                Path("assets/scenarios") / self.scenario / "bg.png",
                Path("backend/shadowing_pipeline/assets/scenarios") / self.scenario / "bg.png",
            ]
            for sc_bg in cand_bgs:
                if sc_bg.exists():
                    try:
                        im = Image.open(sc_bg).convert("RGB")
                        scale = max(self.width / im.width, self.height / im.height)
                        new_w = int(round(im.width * scale))
                        new_h = int(round(im.height * scale))
                        im_resized = im.resize((new_w, new_h), Image.Resampling.LANCZOS)
                        left = (new_w - self.width) // 2
                        top = (new_h - self.height) // 2
                        return im_resized.crop((left, top, left + self.width, top + self.height))
                    except Exception as e:
                        logger.warning(f"Failed loading scenario background {sc_bg}: {e}")

        # 2. Try theme background
        bg_path_cfg = self.theme.get("background", {}).get("image_path")
        if bg_path_cfg:
            resolved_bg = self._resolve_path(bg_path_cfg)
            if os.path.exists(resolved_bg):
                im = Image.open(resolved_bg).convert("RGB")
                scale = max(self.width / im.width, self.height / im.height)
                new_w = int(round(im.width * scale))
                new_h = int(round(im.height * scale))
                im_resized = im.resize((new_w, new_h), Image.Resampling.LANCZOS)
                left = (new_w - self.width) // 2
                top = (new_h - self.height) // 2
                return im_resized.crop((left, top, left + self.width, top + self.height))

        return self._create_wavy_gradient_background()

    def _create_wavy_gradient_background(self) -> Image.Image:
        """Pre-renders 1920x1080 gradient with decorative wavy lines."""
        bg = Image.new("RGB", (self.width, self.height))

        top_col = np.array(self.theme["background"]["gradient_top"], dtype=np.float32)
        bot_col = np.array(self.theme["background"]["gradient_bottom"], dtype=np.float32)

        # Vertical linear gradient
        y_factors = np.linspace(0.0, 1.0, self.height)[:, None, None]
        gradient = top_col + (bot_col - top_col) * y_factors
        grad_img = Image.fromarray(
            np.tile(gradient, (1, self.width, 1)).astype(np.uint8), mode="RGB"
        )
        bg.paste(grad_img, (0, 0))

        # Soft wavy line pattern overlay
        overlay = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        wave_rgba = tuple(self.theme["background"]["wave_color"])

        for offset in range(-250, self.height + 350, 150):
            points = []
            for x in range(0, self.width + 40, 30):
                y = offset + int(
                    45 * math.sin(x * 0.0032 + offset * 0.008)
                    + 22 * math.cos(x * 0.0065)
                )
                points.append((x, y))
            draw.line(points, fill=wave_rgba, width=self.theme["background"]["wave_thickness"])

        bg.paste(overlay, (0, 0), overlay)
        return bg

    def _get_or_compute_text_layout(self, event: TimelineEvent) -> Dict[str, Any]:
        """Computes and caches word positions and bounding boxes for the 65% left frame."""
        if event.event_id in self._layout_cache:
            return self._layout_cache[event.event_id]

        # Strict 65/35 split: text stays strictly within the left 65% learning zone
        max_width = int(self.width * self.theme["layout"]["text_area_width_ratio"]) - 20
        start_x = self.theme["layout"]["margin_left"]
        start_y = self.theme["layout"]["margin_top"]
        line_spacing = self.theme["typography"]["line_spacing"]

        font = self.font_main
        # Space width & fixed line height from font metrics
        space_bbox = font.getbbox(" ")
        space_w = space_bbox[2] - space_bbox[0]
        ascent, descent = font.getmetrics()
        line_height = ascent + descent

        lines: List[List[Dict[str, Any]]] = [[]]
        curr_x = start_x
        curr_y = start_y

        word_timings = event.word_timings or []
        for w_info in word_timings:
            word = w_info["word"]
            bbox = font.getbbox(word)
            w_width = bbox[2] - bbox[0]
            w_height = bbox[3] - bbox[1]

            if curr_x + w_width > max_width and lines[-1]:
                # Wrap to next line with uniform line height
                curr_y += line_height + line_spacing
                curr_x = start_x
                lines.append([])

            word_entry = {
                "word": word,
                "start": w_info["start"],
                "end": w_info["end"],
                "x": curr_x,
                "y": curr_y,
                "w": w_width,
                "h": w_height,
            }
            lines[-1].append(word_entry)
            curr_x += w_width + space_w

        layout_data = {
            "lines": lines,
            "total_height": (curr_y - start_y) + line_height + 20,
        }
        self._layout_cache[event.event_id] = layout_data
        return layout_data

    def _resolve_scene_image(self, event: TimelineEvent) -> Optional[Image.Image]:
        """Resolves custom scene illustration for this event, or returns default illustration."""
        if not self.config.get("visual", {}).get("show_scene_illustrations", True):
            return self.illustration_img

        desc = getattr(event, "scene_description", None)
        seg_id = getattr(event, "segment_id", "")
        cache_key = f"{seg_id}::{desc}"
        if cache_key in self._scene_cache:
            return self._scene_cache[cache_key]

        cand_paths = []
        if seg_id:
            clean_id = seg_id.split("_L")[0]
            cand_paths.extend([
                f"scenes/{clean_id}.png",
                f"scenes/{clean_id}.jpg",
                f"assets/scenes/{clean_id}.png",
                f"assets/scenes/{clean_id}.jpg",
            ])
        if getattr(event, "part_label", None):
            m = re.search(r"Part\s+(\d+)", event.part_label, re.IGNORECASE)
            if m:
                p_num = int(m.group(1))
                cand_paths.extend([
                    f"scenes/part_{p_num:02d}.png",
                    f"scenes/part_{p_num:02d}.jpg",
                    f"scenes/part_{p_num}.png",
                    f"assets/scenes/part_{p_num:02d}.png",
                ])

        for cp in cand_paths:
            resolved = self._resolve_path(cp)
            if os.path.exists(resolved):
                loaded = load_and_prepare_scene_image(resolved)
                if loaded:
                    self._scene_cache[cache_key] = loaded
                    return loaded

        # Fallback to dynamic character illustration based on role/speaker
        speaker = getattr(event, "speaker", "") or ""
        side = getattr(event, "speaker_side", None)
        spk_lower = speaker.lower()
        if side == "left" or "speaker_a" in spk_lower or "emma" in spk_lower:
            char_img = self.characters.get("speaker_a")
        elif side == "right" or "speaker_b" in spk_lower or "alex" in spk_lower:
            char_img = self.characters.get("speaker_b")
        else:
            char_img = self.characters.get("teacher")

        resolved_img = char_img or self.illustration_img
        self._scene_cache[cache_key] = resolved_img
        return resolved_img

    def render_frame(
        self,
        event: TimelineEvent,
        local_time: float,
        waveform_heights: np.ndarray,
        is_speech: bool,
        global_progress: Optional[float] = None,
    ) -> Image.Image:
        """Renders a single frame at the given local event timestamp."""
        # 1. Base background
        frame = self.base_background.copy()
        draw = ImageDraw.Draw(frame, "RGBA")

        # 2. Right-side illustration (scene image or dynamic character) & Bottom-Right logo
        # Hide character during full-screen section title splash cards so title has full cinematic presence
        if event.sub_type != "section_title":
            active_illus = self._resolve_scene_image(event) or self.illustration_img
            if active_illus:
                base_x = int(self.theme["layout"]["illustration_pos"][0])
                # Stick character firmly to the bottom of the video frame (no mid-air floating)
                char_y = self.height - active_illus.height

                # Subtle breathing pulse during active speech (1.0 to 1.012 scale)
                if is_speech and self.config.get("visual", {}).get("enable_character_pulse", True):
                    import math
                    pulse = 1.0 + 0.012 * math.sin(local_time * 2.8)
                    pw = int(round(active_illus.width * pulse))
                    ph = int(round(active_illus.height * pulse))
                    scaled_illus = active_illus.resize((pw, ph), Image.Resampling.BILINEAR)
                    dx = (pw - active_illus.width) // 2
                    # Anchor firmly to bottom edge of video so feet/waist never lift
                    char_pos = (base_x - dx, self.height - ph)
                    frame.paste(scaled_illus, char_pos, scaled_illus)
                else:
                    char_pos = (base_x, char_y)
                    frame.paste(active_illus, char_pos, active_illus)

        if self.logo_img:
            pos = tuple(self.theme["layout"]["logo_pos"])
            frame.paste(self.logo_img, pos, self.logo_img)

        # 3. Render Content by Subtype
        if event.sub_type == "section_title":
            self._render_section_title(draw, event, local_time)
        else:
            self._render_sentence_view(draw, event, local_time, is_speech)

        # 4. Animated Waveform Bars
        self._render_waveform(draw, waveform_heights, is_speech)

        # 5. Part Counter Pill (Top-Right)
        v_cfg = self.config.get("visual", {})
        if v_cfg.get("show_part_counter", True) and getattr(event, "part_label", None):
            p_text = event.part_label.upper()
            bbox = self.font_small.getbbox(p_text)
            pw = (bbox[2] - bbox[0]) + 28
            ph = (bbox[3] - bbox[1]) + 16
            px = self.width - pw - 110
            py = 50
            draw.rounded_rectangle(
                [px, py, px + pw, py + ph],
                radius=ph // 2,
                fill=(28, 22, 18, 175),
                outline=(255, 255, 255, 60),
                width=1,
            )
            draw.text(
                (px + pw / 2, py + ph / 2),
                p_text,
                font=self.font_small,
                fill=(255, 255, 255, 220),
                anchor="mm",
            )

        # 6. Overall Video Progress Bar (Thin 5px along top)
        if v_cfg.get("show_overall_progress", True):
            g_frac = max(0.0, min(1.0, float(global_progress))) if global_progress is not None else 0.0
            bar_h = 5
            draw.rectangle([0, 0, self.width, bar_h], fill=(255, 255, 255, 45))
            if g_frac > 0:
                draw.rectangle([0, 0, int(round(self.width * g_frac)), bar_h], fill=(245, 105, 25, 240))

        return frame

    def _render_section_title(
        self, draw: ImageDraw.ImageDraw, event: TimelineEvent, local_time: float
    ):
        """Renders an impactful centered section title card with automatic fitting."""
        cx = int(self.width * 0.50)
        cy = int(self.height * 0.48)

        text = event.text.strip()
        font_path = self._resolve_path(self.theme["typography"]["font_extrabold"])

        chosen_font = self.font_title
        chosen_lines = [text]
        max_card_text_w = 1400

        for f_size in [64, 56, 48, 42, 36]:
            test_font = ImageFont.truetype(font_path, f_size)
            bbox = test_font.getbbox(text)
            text_w = bbox[2] - bbox[0]
            if text_w <= max_card_text_w:
                chosen_font = test_font
                chosen_lines = [text]
                break
            else:
                words = text.split()
                if len(words) > 1:
                    mid = len(words) // 2
                    line1 = " ".join(words[:mid])
                    line2 = " ".join(words[mid:])
                    bb1 = test_font.getbbox(line1)
                    bb2 = test_font.getbbox(line2)
                    w1 = bb1[2] - bb1[0]
                    w2 = bb2[2] - bb2[0]
                    if max(w1, w2) <= max_card_text_w:
                        chosen_font = test_font
                        chosen_lines = [line1, line2]
                        break
        else:
            chosen_font = ImageFont.truetype(font_path, 36)
            chosen_lines = [text]

        line_heights = []
        line_widths = []
        for l in chosen_lines:
            bb = chosen_font.getbbox(l)
            line_widths.append(bb[2] - bb[0])
            line_heights.append(bb[3] - bb[1])

        max_text_w = max(line_widths) if line_widths else 300
        line_spacing = 16
        total_text_h = sum(line_heights) + (len(chosen_lines) - 1) * line_spacing

        badge_text = event.part_label or "CHAPTER"
        b_box = self.font_badge.getbbox(badge_text)
        bw = b_box[2] - b_box[0] + 40
        bh = b_box[3] - b_box[1] + 20

        card_w = max(700, min(max_text_w + 140, 1600))
        card_h = bh + total_text_h + 120
        x0 = cx - card_w // 2
        y0 = cy - card_h // 2
        x1 = x0 + card_w
        y1 = y0 + card_h

        draw.rounded_rectangle(
            [x0, y0, x1, y1],
            radius=28,
            fill=tuple(self.theme["colors"]["card_bg"]),
            outline=tuple(self.theme["colors"]["card_outline"]),
            width=3,
        )

        bx = cx - bw // 2
        by = y0 + 32
        draw.rounded_rectangle(
            [bx, by, bx + bw, by + bh],
            radius=16,
            fill=(235, 95, 30, 240),
        )
        draw.text(
            (cx, by + bh // 2 - 2),
            badge_text,
            font=self.font_badge,
            fill=(255, 255, 255),
            anchor="mm",
        )

        curr_text_y = by + bh + 30
        for i, l in enumerate(chosen_lines):
            lh = line_heights[i]
            draw.text(
                (cx, curr_text_y + lh // 2),
                l,
                font=chosen_font,
                fill=tuple(self.theme["colors"]["text_normal"]),
                anchor="mm",
            )
            curr_text_y += lh + line_spacing

    def _render_sentence_view(
        self,
        draw: ImageDraw.ImageDraw,
        event: TimelineEvent,
        local_time: float,
        is_speech: bool,
    ):
        """Renders speech/shadow sentence with badge, text card, and word pill highlighting."""
        # 1. Top Status Badges
        ct_cfg = self.config.get("timing", {}).get("countdown_timer", {})
        timer_enabled = ct_cfg.get("enabled", True)

        sub_type = getattr(event, "sub_type", "") or ""
        if sub_type == "recall_prompt_listen":
            main_label = "QUICK SPEAKING TEST"
            badge_bg = (37, 99, 235)
        elif sub_type == "recall_user_turn":
            main_label = "YOUR TURN — ANSWER OUT LOUD"
            badge_bg = (235, 85, 25)
        elif sub_type == "recall_model_answer":
            main_label = "MODEL ANSWER"
            badge_bg = (22, 163, 74)
        elif is_speech:
            main_label = "Listen"
            badge_bg = tuple(self.theme["badges"]["listen"]["bg_color"])
        else:
            if "QUESTION" in (event.badge_text or "") or "ANSWER" in (event.badge_text or "") or event.sub_type == "free_answer":
                main_label = "Answer in your own words"
                badge_bg = tuple(self.theme["badges"]["free_answer"]["bg_color"])
            else:
                main_label = "Your turn"
                badge_bg = tuple(self.theme["badges"]["your_turn"]["bg_color"])

        if event.sub_type == "dialogue":
            main_label = "Dialogue"
            badge_bg = tuple(self.theme["badges"]["dialogue"]["bg_color"])

        bx = self.theme["layout"]["margin_left"]
        by = 130
        bbox = self.font_badge.getbbox(main_label)
        bw = (bbox[2] - bbox[0]) + 44
        bh = (bbox[3] - bbox[1]) + 28

        # 1. Text Container Card (Drawn FIRST as background)
        # Strict 65/35 boundary: learning card stays cleanly separated from character on the right
        layout = self._get_or_compute_text_layout(event)
        card_x0 = bx - 20
        card_y0 = self.theme["layout"]["margin_top"] - 30
        card_x1 = int(self.width * self.theme["layout"]["text_area_width_ratio"]) + 20
        card_y1 = card_y0 + layout["total_height"] + 40

        is_recall_dimmed = sub_type == "recall_user_turn"
        card_fill = (255, 255, 255, 145) if is_recall_dimmed else tuple(self.theme["colors"]["card_bg"])
        card_outline = (255, 255, 255, 190) if is_recall_dimmed else tuple(self.theme["colors"]["card_outline"])
        draw.rounded_rectangle(
            [card_x0, card_y0, card_x1, card_y1],
            radius=24,
            fill=card_fill,
            outline=card_outline,
            width=2,
        )

        # 2. Top Status Badges (Main action badge + optional round badge + speaker badge)
        draw.rounded_rectangle(
            [bx, by, bx + bw, by + bh],
            radius=14,
            fill=badge_bg + (245,),
        )
        draw.text(
            (bx + bw / 2, by + bh / 2),
            main_label,
            font=self.font_badge,
            fill=(255, 255, 255),
            anchor="mm",
        )

        curr_bx = bx + bw + 14
        if event.round_label:
            r_bbox = self.font_badge.getbbox(event.round_label)
            r_bw = (r_bbox[2] - r_bbox[0]) + 36
            r_bh = bh
            draw.rounded_rectangle(
                [curr_bx, by, curr_bx + r_bw, by + r_bh],
                radius=14,
                fill=(45, 35, 30, 210),
                outline=(255, 255, 255, 120),
                width=1,
            )
            draw.text(
                (curr_bx + r_bw / 2, by + r_bh / 2),
                event.round_label,
                font=self.font_badge,
                fill=(255, 255, 255),
                anchor="mm",
            )
            curr_bx += r_bw + 14

        # Speaker Label badge (if dialogue or shadow_pair)
        v_cfg = self.config.get("visual", {})
        if v_cfg.get("show_speaker_labels", True) and getattr(event, "speaker_side", None) in ("left", "right"):
            voices_cfg = self.config.get("voices", {})
            if event.speaker_side == "left":
                spk_name = getattr(event, "speaker", None) or voices_cfg.get("speaker_a", {}).get("name", "Speaker A")
                spk_bg = (30, 130, 160)
            else:
                spk_name = getattr(event, "speaker", None) or voices_cfg.get("speaker_b", {}).get("name", "Speaker B")
                spk_bg = (130, 60, 180)

            s_bbox = self.font_badge.getbbox(spk_name)
            s_bw = (s_bbox[2] - s_bbox[0]) + 32
            s_bh = bh
            draw.rounded_rectangle(
                [curr_bx, by, curr_bx + s_bw, by + s_bh],
                radius=14,
                fill=spk_bg + (240,),
                outline=(255, 255, 255, 140),
                width=1,
            )
            draw.text(
                (curr_bx + s_bw / 2, by + s_bh / 2),
                spk_name,
                font=self.font_badge,
                fill=(255, 255, 255),
                anchor="mm",
            )
            curr_bx += s_bw + 14

        # 3. Words and Pill Highlighting
        normal_col = tuple(self.theme["colors"]["text_normal"])
        dimmed_col = tuple(self.theme["colors"]["text_dimmed"])
        pill_bg_col = tuple(self.theme["colors"]["pill_bg"])
        pill_txt_col = tuple(self.theme["colors"]["pill_text"])
        stress_col = tuple(self.theme["colors"].get("stress_color", [225, 110, 15]))
        stress_enabled = self.config.get("visual", {}).get("stress_highlighting", True)

        stress_clean_set = set()
        if stress_enabled and event.stress_words:
            for sw in event.stress_words:
                c_sw = re.sub(r"^[^\w]+|[^\w]+$", "", str(sw)).lower()
                if c_sw:
                    stress_clean_set.add(c_sw)

        # Determine currently spoken word and past-spoken progress during speech
        active_word_idx = -1
        last_spoken_idx = -1
        if is_speech and event.word_timings:
            first_start = event.word_timings[0]["start"]
            last_end = event.word_timings[-1]["end"]

            if local_time < first_start:
                # Speech hasn't started yet
                active_word_idx = -1
                last_spoken_idx = -1
            elif local_time >= last_end:
                # Finished speaking entire sentence
                active_word_idx = -1
                last_spoken_idx = len(event.word_timings) - 1
            else:
                for idx, w_info in enumerate(event.word_timings):
                    if w_info["start"] <= local_time <= w_info["end"]:
                        active_word_idx = idx
                        last_spoken_idx = idx
                        break
                    # Check if inside micro-pause before next word
                    next_start = (
                        event.word_timings[idx + 1]["start"]
                        if idx + 1 < len(event.word_timings)
                        else w_info["end"]
                    )
                    if w_info["end"] < local_time < next_start:
                        # Smooth transition: keep previous word pill active if micro-pause is short (< 0.22s)
                        if (next_start - w_info["end"]) < 0.22:
                            active_word_idx = idx
                        else:
                            active_word_idx = -1
                        last_spoken_idx = idx
                        break

        global_w_idx = 0
        for line in layout["lines"]:
            for item in line:
                wx = item["x"]
                wy = item["y"]
                w_str = item["word"]
                ww = item["w"]
                wh = item["h"]

                clean_w = re.sub(r"^[^\w]+|[^\w]+$", "", w_str).lower()
                is_stress = clean_w in stress_clean_set

                if not is_speech:
                    # In "Your Turn" pause: all words are clear and readable (slightly dimmed for recall_user_turn reference)
                    if is_recall_dimmed:
                        col = (195, 120, 55) if is_stress else (85, 75, 70)
                    else:
                        col = stress_col if is_stress else normal_col
                    draw.text((wx, wy), w_str, font=self.font_main, fill=col)
                else:
                    if global_w_idx == active_word_idx:
                        # ACTIVE CURRENT WORD: Stable line-based pill enclosing entire word vertically
                        pad_x = 14
                        pill_rect = [
                            wx - pad_x,
                            wy + 6,
                            wx + ww + pad_x,
                            wy + 78,
                        ]
                        # Pill with subtle drop shadow
                        draw.rounded_rectangle(
                            [
                                pill_rect[0] + 1,
                                pill_rect[1] + 2,
                                pill_rect[2] + 1,
                                pill_rect[3] + 2,
                            ],
                            radius=14,
                            fill=(0, 0, 0, 25),
                        )
                        # When spoken word is ALSO a stress word, white pill stays, with accent stress border
                        pill_border = stress_col if is_stress else (255, 235, 180, 255)
                        draw.rounded_rectangle(
                            pill_rect,
                            radius=14,
                            fill=pill_bg_col + (255,),
                            outline=pill_border,
                            width=3 if is_stress else 2,
                        )
                        # Pill text color: warm stress accent if stress, else pill_txt_col
                        text_pill_col = stress_col if is_stress else pill_txt_col
                        draw.text((wx, wy), w_str, font=self.font_main, fill=text_pill_col)
                    elif global_w_idx <= last_spoken_idx:
                        # Already spoken: stress words keep stress color, others normal color
                        col = stress_col if is_stress else normal_col
                        draw.text((wx, wy), w_str, font=self.font_main, fill=col)
                    else:
                        # Future word: dimmed unless stress word
                        col = stress_col if is_stress else dimmed_col
                        draw.text((wx, wy), w_str, font=self.font_main, fill=col)

                global_w_idx += 1

        # 4. Countdown Progress Bar during pause
        if not is_speech and timer_enabled:
            total_pause = float(event.pause_countdown_total or event.duration or 3.0)
            rem_time = max(0.0, total_pause - local_time)
            frac = max(0.0, min(1.0, rem_time / total_pause if total_pause > 0 else 0.0))

            p_cfg = self.theme.get("progressbar", {})
            px = p_cfg.get("x", self.theme["layout"]["margin_left"])
            py = p_cfg.get("y", 800)
            pw = p_cfg.get("width", 1080)
            ph = p_cfg.get("height", 18)

            # Background bar
            draw.rounded_rectangle(
                [px, py, px + pw, py + ph],
                radius=ph // 2,
                fill=tuple(p_cfg.get("bg_color", [255, 255, 255, 80])),
            )

            # Fill bar (changes color in last 20% to yellow/white)
            col_start = tuple(ct_cfg.get("bar_color_start", [74, 222, 128]))
            col_end = tuple(ct_cfg.get("bar_color_end_20pct", [253, 224, 71]))
            fill_col = col_end if frac <= 0.20 else col_start

            fill_w = int(round(pw * frac))
            if fill_w > 0:
                draw.rounded_rectangle(
                    [px, py, px + fill_w, py + ph],
                    radius=ph // 2,
                    fill=fill_col + (240,),
                )

            # Countdown labels: "Your turn" / "Answer in your own words" / "YOUR TURN — ANSWER OUT LOUD"
            if sub_type == "recall_user_turn":
                bar_lbl = "YOUR TURN — ANSWER OUT LOUD"
            elif "Answer" in main_label:
                bar_lbl = "Answer in your own words"
            else:
                bar_lbl = "Your turn"
            draw.text(
                (px + 4, py - 28),
                bar_lbl.upper(),
                font=self.font_small,
                fill=(255, 255, 255, 240),
            )
            if ct_cfg.get("show_seconds", True):
                sec_text = f"{int(math.ceil(rem_time))}s"
                draw.text(
                    (px + pw - 4, py - 28),
                    sec_text,
                    font=self.font_small,
                    fill=fill_col + (255,),
                    anchor="ra",
                )

    def _render_waveform(
        self, draw: ImageDraw.ImageDraw, bar_heights: np.ndarray, is_speech: bool
    ):
        """Draws animated waveform frequency bars along bottom center with dynamic retention gradient."""
        cfg = self.theme["waveform"]
        num_bars = cfg.get("num_bars", 64)
        bar_w = cfg.get("bar_width", 10)
        gap = cfg.get("bar_gap", 6)
        max_h = cfg.get("max_height", 125)
        min_h = cfg.get("min_height", 10)
        cx = cfg.get("center_x", 920)
        by = cfg.get("bottom_y", 1015)

        total_width = num_bars * bar_w + (num_bars - 1) * gap
        start_x = cx - total_width // 2

        dim_color = tuple(cfg.get("dim_color", [220, 160, 125, 110]))
        style = cfg.get("style", "sunset_gradient")

        for i in range(num_bars):
            # Animate only during audio; keep flat at min_height during pause
            val = float(bar_heights[i]) if (i < len(bar_heights) and is_speech) else 0.0
            h = int(round(min_h + val * (max_h - min_h)))
            bx0 = start_x + i * (bar_w + gap)
            by0 = by - h
            bx1 = bx0 + bar_w
            by1 = by

            if not is_speech:
                color = dim_color
            else:
                # Dynamic retention gradient across frequency spectrum
                norm_dist = abs(i - (num_bars - 1) / 2) / max(1, ((num_bars - 1) / 2))
                if style == "electric_cyan":
                    r = int(35 + norm_dist * 40)
                    g = int(220 - norm_dist * 35 + val * 35)
                    b = int(215 - norm_dist * 45)
                    color = (r, g, b, int(235 + val * 20))
                elif style == "amber_gold":
                    r = 255
                    g = int(170 + (1.0 - norm_dist) * 45 + val * 25)
                    b = int(30 + (1.0 - norm_dist) * 50)
                    color = (r, g, b, 245)
                else:  # sunset_gradient (warm coral to golden honey glow)
                    # Glowing golden amber at vocal core (center), transitioning to rich sunset coral at edges
                    r = int(255 - norm_dist * 12)
                    g = int(212 - norm_dist * 115 + val * 25)
                    b = int(55 - norm_dist * 20)
                    color = (r, g, b, int(235 + val * 20))

            draw.rounded_rectangle([bx0, by0, bx1, by1], radius=bar_w // 2, fill=color)

