"""Scene Illustration Manager for English Shadowing Pipeline.

Handles scene prompt recording and image loading per video part.
"""

import os
from pathlib import Path
from typing import Optional
from PIL import Image, ImageDraw


def generate_scene_image(
    prompt: str, out_path: str, segment_id: Optional[str] = None
) -> None:
    """NO-OP scene generator.

    Appends 'segment_id | prompt' to scenes/prompts.txt so images can be batch-generated
    using external tools (e.g. Midjourney, DALL-E, Stable Diffusion).
    """
    out_p = Path(out_path).resolve()
    prompts_file = out_p.parent / "prompts.txt"
    prompts_file.parent.mkdir(parents=True, exist_ok=True)

    line = f"{segment_id or 'unknown'} | {prompt.strip()}\n"
    with open(prompts_file, "a", encoding="utf-8") as f:
        f.write(line)


def load_and_prepare_scene_image(
    image_path: str, max_size: tuple = (560, 680), corner_radius: int = 24
) -> Optional[Image.Image]:
    """Loads a scene image and applies smooth rounded corners and alpha mask."""
    if not os.path.exists(image_path):
        return None

    try:
        img = Image.open(image_path).convert("RGBA")
        img.thumbnail(max_size, Image.Resampling.LANCZOS)

        # Create rounded corner mask
        mask = Image.new("L", img.size, 0)
        draw = ImageDraw.Draw(mask)
        draw.rounded_rectangle([0, 0, img.width, img.height], radius=corner_radius, fill=255)

        rounded = Image.new("RGBA", img.size, (0, 0, 0, 0))
        rounded.paste(img, (0, 0), mask)
        return rounded
    except Exception:
        return None

