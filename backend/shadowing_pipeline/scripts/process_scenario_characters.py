"""Utility script to remove backgrounds from generated scenario character assets
and deploy clean transparent PNG cutouts to scenario directories.
"""

import os
from pathlib import Path
from PIL import Image
import rembg

BASE_SCENARIOS_DIR = Path("/Users/kedarbhokare/Desktop/code/ytstoryhindiautomation/backend/shadowing_pipeline/assets/scenarios")

ARCHETYPE_SCENARIO_MAPPING = {
    "waiter": {
        "role": "speaker_a",
        "scenarios": ["restaurant", "food_drinks"]
    },
    "airline_agent": {
        "role": "speaker_a",
        "scenarios": ["airport", "immigration_customs", "public_transport", "taxi_ride_apps", "sightseeing_tours", "travel_emergencies"]
    },
    "doctor": {
        "role": "speaker_a",
        "scenarios": ["doctor_visit", "pharmacy"]
    },
    "hotel_receptionist": {
        "role": "speaker_a",
        "scenarios": ["hotel", "complaints_apologies_thanks"]
    },
    "examiner": {
        "role": "speaker_a",
        "scenarios": ["ielts_speaking_part1", "ielts_speaking_part2", "college_life", "visa_interview", "group_discussion"]
    },
    "retail_clerk": {
        "role": "speaker_a",
        "scenarios": ["grocery_shopping", "clothes_shopping", "online_orders_returns", "salon_barber", "home_repairs"]
    },
    "traveler": {
        "role": "speaker_b",
        "scenarios": ["airport", "immigration_customs", "hotel", "asking_directions", "sightseeing_tours", "travel_emergencies"]
    },
    "student": {
        "role": "speaker_b",
        "scenarios": ["ielts_speaking_part1", "ielts_speaking_part2", "college_life", "visa_interview", "group_discussion"]
    }
}


def process_and_deploy_character(input_image_path: str, archetype_key: str):
    """Removes background from input image and saves to all matching scenario folders."""
    in_p = Path(input_image_path)
    if not in_p.exists():
        print(f"Error: {in_p} does not exist.")
        return

    mapping = ARCHETYPE_SCENARIO_MAPPING.get(archetype_key)
    if not mapping:
        print(f"Unknown archetype key: {archetype_key}")
        return

    role = mapping["role"]
    scenarios = mapping["scenarios"]

    print(f"✂️ Removing background with rembg for '{archetype_key}' ({in_p.name})...")
    with open(in_p, "rb") as f:
        input_data = f.read()

    output_data = rembg.remove(input_data)

    import io
    cutout = Image.open(io.BytesIO(output_data)).convert("RGBA")

    # Resize to standard character dimensions (bounded within 560x680)
    cutout.thumbnail((560, 680), Image.Resampling.LANCZOS)

    # Save to archetype library
    char_lib = Path("/Users/kedarbhokare/Desktop/code/ytstoryhindiautomation/backend/shadowing_pipeline/assets/characters")
    char_lib.mkdir(parents=True, exist_ok=True)
    archetype_out = char_lib / f"{archetype_key}.png"
    cutout.save(archetype_out, "PNG")
    print(f"✅ Saved master cutout to: {archetype_out}")

    # Deploy to each scenario directory
    for sc_name in scenarios:
        sc_dir = BASE_SCENARIOS_DIR / sc_name
        sc_dir.mkdir(parents=True, exist_ok=True)
        dest_p = sc_dir / f"{role}.png"
        cutout.save(dest_p, "PNG")
        print(f"   -> Deployed {role}.png to {sc_name}")


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 3:
        print("Usage: python process_scenario_characters.py <image_path> <archetype_key>")
    else:
        process_and_deploy_character(sys.argv[1], sys.argv[2])

