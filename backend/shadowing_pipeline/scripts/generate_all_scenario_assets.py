#!/usr/bin/env python3
"""
generate_all_scenario_assets.py
-------------------------------
Generates and provisions custom 16:9 backgrounds and character cutouts
across all 50 English shadowing scenarios.

Ensures:
1. Every scenario has a distinct, theme-tailored 1920x1080 background wallpaper.
2. The left 65% maintains clean negative space for translucent text cards.
3. The right 35% provides contextual environmental depth and ambient lighting.
4. Every scenario has appropriate role-based speaker_a and speaker_b cutouts.
"""

import os
import json
import shutil
import hashlib
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageEnhance
import numpy as np

BASE_DIR = Path(__file__).resolve().parent.parent
SCENARIOS_DIR = BASE_DIR / "assets" / "scenarios"
CHARACTERS_DIR = BASE_DIR / "assets" / "characters"
MANIFEST_PATH = SCENARIOS_DIR / "scenarios_manifest.json"

# Master character sources (Strict Casting Rules: teacher=FEMALE, speaker_a=FEMALE, speaker_b=MALE)
CHAR_TEACHER = CHARACTERS_DIR / "teacher.png"                     # Elena, Female ESL Teacher
CHAR_SPEAKER_A_DEFAULT = CHARACTERS_DIR / "speaker_a.png"        # Emma, Professional Female
CHAR_SPEAKER_B_DEFAULT = CHARACTERS_DIR / "speaker_b.png"        # Alex, Casual Learner Male

# Specialized FEMALE Characters for speaker_a (100% verified female)
CHAR_FEMALE_WAITRESS = CHARACTERS_DIR / "female_waitress.png"
CHAR_FEMALE_DOCTOR = CHARACTERS_DIR / "female_doctor.png"
CHAR_FEMALE_RETAIL = CHARACTERS_DIR / "female_retail_clerk.png"
CHAR_FEMALE_EXAMINER = CHARACTERS_DIR / "female_academic_examiner.png"
CHAR_FEMALE_RECEPTIONIST = CHARACTERS_DIR / "hotel_receptionist.png"
CHAR_FEMALE_FRIEND = CHARACTERS_DIR / "casual_friend_female.png"
CHAR_FEMALE_AIRLINE = CHARACTERS_DIR / "airline_agent.png"

# Specialized MALE Characters for speaker_b (100% verified male)
CHAR_MALE_CANDIDATE = CHARACTERS_DIR / "candidate_male.png"
CHAR_MALE_TRAVELER = CHARACTERS_DIR / "traveler_male.png"
CHAR_MALE_PEER = CHARACTERS_DIR / "casual_peer_male.png"

# Character assignment mapping by scenario ID
# STRICT RULE: speaker_a MUST BE FEMALE, speaker_b MUST BE MALE
SPEAKER_A_ASSIGNMENTS = {
    # Medical & Healthcare (Female Doctor)
    "doctor_visit": CHAR_FEMALE_DOCTOR,
    "pharmacy": CHAR_FEMALE_DOCTOR,
    "travel_emergencies": CHAR_FEMALE_DOCTOR,

    # Food & Dining (Female Waitress)
    "restaurant": CHAR_FEMALE_WAITRESS,
    "food_drinks": CHAR_FEMALE_WAITRESS,

    # Retail & Commercial Services (Female Retail Associate)
    "grocery_shopping": CHAR_FEMALE_RETAIL,
    "clothes_shopping": CHAR_FEMALE_RETAIL,
    "online_orders_returns": CHAR_FEMALE_RETAIL,
    "salon_barber": CHAR_FEMALE_RETAIL,
    "home_repairs": CHAR_FEMALE_RETAIL,

    # Academic & Testing (Female Academic Examiner)
    "ielts_speaking_part1": CHAR_FEMALE_EXAMINER,
    "ielts_speaking_part2": CHAR_FEMALE_EXAMINER,
    "college_life": CHAR_FEMALE_EXAMINER,
    "visa_interview": CHAR_FEMALE_EXAMINER,
    "group_discussion": CHAR_FEMALE_EXAMINER,

    # Hotel & Hospitality (Female Hotel Receptionist)
    "hotel": CHAR_FEMALE_RECEPTIONIST,
    "complaints_apologies_thanks": CHAR_FEMALE_RECEPTIONIST,

    # Travel & Transit (Female Airline Agent)
    "airport": CHAR_FEMALE_AIRLINE,
    "immigration_customs": CHAR_FEMALE_AIRLINE,
    "public_transport": CHAR_FEMALE_AIRLINE,
    "taxi_ride_apps": CHAR_FEMALE_AIRLINE,
    "asking_directions": CHAR_FEMALE_AIRLINE,
    "sightseeing_tours": CHAR_FEMALE_AIRLINE,

    # Casual & Social (Female Friend)
    "making_friends": CHAR_FEMALE_FRIEND,
    "family_friends": CHAR_FEMALE_FRIEND,
    "hobbies_weekend_plans": CHAR_FEMALE_FRIEND,
    "telling_stories": CHAR_FEMALE_FRIEND,
    "talking_to_neighbors": CHAR_FEMALE_FRIEND,

    # Career, Professional & Everyday Life (Emma - Professional Female)
    "introducing_yourself": CHAR_SPEAKER_A_DEFAULT,
    "job_interview_office": CHAR_SPEAKER_A_DEFAULT,
    "interview_freshers": CHAR_SPEAKER_A_DEFAULT,
    "phone_video_interviews": CHAR_SPEAKER_A_DEFAULT,
    "first_day_at_work": CHAR_SPEAKER_A_DEFAULT,
    "team_meetings": CHAR_SPEAKER_A_DEFAULT,
    "business_phone_calls": CHAR_SPEAKER_A_DEFAULT,
    "giving_presentations": CHAR_SPEAKER_A_DEFAULT,
    "customer_service": CHAR_SPEAKER_A_DEFAULT,
    "asking_raise_promotion": CHAR_SPEAKER_A_DEFAULT,
    "feedback_conflict_work": CHAR_SPEAKER_A_DEFAULT,
    "bank": CHAR_SPEAKER_A_DEFAULT,
    "renting_apartment": CHAR_SPEAKER_A_DEFAULT,
    "greetings_polite_words": CHAR_SPEAKER_A_DEFAULT,
    "numbers_time_dates": CHAR_SPEAKER_A_DEFAULT,
    "daily_routine": CHAR_SPEAKER_A_DEFAULT,
    "home_rooms": CHAR_SPEAKER_A_DEFAULT,
    "clothes_colors_objects": CHAR_SPEAKER_A_DEFAULT,
    "weather_seasons": CHAR_SPEAKER_A_DEFAULT,
    "when_you_dont_understand": CHAR_SPEAKER_A_DEFAULT,
    "giving_opinions": CHAR_SPEAKER_A_DEFAULT,
    "phone_calls": CHAR_SPEAKER_A_DEFAULT,
}

SPEAKER_B_ASSIGNMENTS = {
    # Job Interviews & Corporate Career (Male Candidate in shirt/blazer)
    "job_interview_office": CHAR_MALE_CANDIDATE,
    "interview_freshers": CHAR_MALE_CANDIDATE,
    "phone_video_interviews": CHAR_MALE_CANDIDATE,
    "first_day_at_work": CHAR_MALE_CANDIDATE,
    "asking_raise_promotion": CHAR_MALE_CANDIDATE,
    "feedback_conflict_work": CHAR_MALE_CANDIDATE,
    "bank": CHAR_MALE_CANDIDATE,
    "business_phone_calls": CHAR_MALE_CANDIDATE,
    "giving_presentations": CHAR_MALE_CANDIDATE,
    "customer_service": CHAR_MALE_CANDIDATE,

    # Travel & Transit (Male Traveler with backpack strap)
    "airport": CHAR_MALE_TRAVELER,
    "hotel": CHAR_MALE_TRAVELER,
    "immigration_customs": CHAR_MALE_TRAVELER,
    "public_transport": CHAR_MALE_TRAVELER,
    "taxi_ride_apps": CHAR_MALE_TRAVELER,
    "asking_directions": CHAR_MALE_TRAVELER,
    "sightseeing_tours": CHAR_MALE_TRAVELER,
    "travel_emergencies": CHAR_MALE_TRAVELER,

    # Social & Casual Life (Male Peer / Friend in casual t-shirt/hoodie)
    "making_friends": CHAR_MALE_PEER,
    "family_friends": CHAR_MALE_PEER,
    "college_life": CHAR_MALE_PEER,
    "group_discussion": CHAR_MALE_PEER,
    "hobbies_weekend_plans": CHAR_MALE_PEER,
    "telling_stories": CHAR_MALE_PEER,
    "talking_to_neighbors": CHAR_MALE_PEER,
    "salon_barber": CHAR_MALE_PEER,
    "home_repairs": CHAR_MALE_PEER,
    "restaurant": CHAR_MALE_PEER,
    "food_drinks": CHAR_MALE_PEER,
    "grocery_shopping": CHAR_MALE_PEER,
    "clothes_shopping": CHAR_MALE_PEER,
    "doctor_visit": CHAR_MALE_PEER,
    "pharmacy": CHAR_MALE_PEER,
    "ielts_speaking_part1": CHAR_MALE_PEER,
    "ielts_speaking_part2": CHAR_MALE_PEER,
    "visa_interview": CHAR_MALE_PEER,

    # Foundational & Daily Practice (Alex - Casual Learner Male)
    "introducing_yourself": CHAR_SPEAKER_B_DEFAULT,
    "greetings_polite_words": CHAR_SPEAKER_B_DEFAULT,
    "numbers_time_dates": CHAR_SPEAKER_B_DEFAULT,
    "daily_routine": CHAR_SPEAKER_B_DEFAULT,
    "home_rooms": CHAR_SPEAKER_B_DEFAULT,
    "clothes_colors_objects": CHAR_SPEAKER_B_DEFAULT,
    "weather_seasons": CHAR_SPEAKER_B_DEFAULT,
    "when_you_dont_understand": CHAR_SPEAKER_B_DEFAULT,
    "giving_opinions": CHAR_SPEAKER_B_DEFAULT,
    "complaints_apologies_thanks": CHAR_SPEAKER_B_DEFAULT,
    "phone_calls": CHAR_SPEAKER_B_DEFAULT,
    "team_meetings": CHAR_SPEAKER_B_DEFAULT,
    "online_orders_returns": CHAR_SPEAKER_B_DEFAULT,
    "renting_apartment": CHAR_SPEAKER_B_DEFAULT,
}

# The 6 scenarios that already have custom generated 3D backgrounds
CUSTOM_3D_SCENARIOS = {
    "introducing_yourself",
    "restaurant",
    "airport",
    "phone_calls",
    "hotel",
    "ielts_speaking_part1",
}

# Base palette and environmental lighting configurations for procedural synthesis
SCENARIO_THEMES = {
    # Medical & Clinic
    "doctor_visit": {
        "base": "introducing_yourself",
        "tint": (230, 245, 242),  # Soft clinic mint-teal warmth
        "glow_color": (160, 220, 210, 80),
        "bokeh_colors": [(210, 240, 235), (255, 230, 215)],
        "accent": "clean_medical_warmth",
    },
    "pharmacy": {
        "base": "introducing_yourself",
        "tint": (240, 248, 245),
        "glow_color": (180, 235, 220, 75),
        "bokeh_colors": [(200, 235, 225), (255, 220, 200)],
        "accent": "pharmacy_shelves",
    },
    "travel_emergencies": {
        "base": "airport",
        "tint": (250, 235, 230),
        "glow_color": (255, 180, 160, 85),
        "bokeh_colors": [(255, 200, 180), (255, 235, 220)],
        "accent": "emergency_assistance",
    },

    # Food & Daily Life
    "food_drinks": {
        "base": "restaurant",
        "tint": (255, 238, 220),  # Warm dining peach
        "glow_color": (255, 190, 120, 90),
        "bokeh_colors": [(255, 210, 150), (255, 235, 190)],
        "accent": "dining_cafe",
    },
    "grocery_shopping": {
        "base": "hotel",
        "tint": (248, 242, 230),  # Organic warm marketplace
        "glow_color": (230, 210, 150, 80),
        "bokeh_colors": [(220, 235, 180), (255, 215, 160)],
        "accent": "organic_market",
    },
    "clothes_shopping": {
        "base": "hotel",
        "tint": (255, 235, 235),  # Boutique blush
        "glow_color": (255, 185, 195, 80),
        "bokeh_colors": [(255, 205, 215), (255, 235, 225)],
        "accent": "boutique_wardrobe",
    },

    # Transport & Navigation
    "public_transport": {
        "base": "airport",
        "tint": (235, 240, 248),  # Modern transit concourse
        "glow_color": (200, 215, 245, 85),
        "bokeh_colors": [(190, 215, 245), (255, 225, 200)],
        "accent": "transit_station",
    },
    "taxi_ride_apps": {
        "base": "phone_calls",
        "tint": (255, 240, 225),  # Golden hour sunset
        "glow_color": (255, 180, 110, 95),
        "bokeh_colors": [(255, 195, 130), (255, 230, 180)],
        "accent": "golden_hour_city",
    },
    "asking_directions": {
        "base": "airport",
        "tint": (245, 242, 235),
        "glow_color": (255, 215, 160, 80),
        "bokeh_colors": [(240, 225, 195), (255, 235, 215)],
        "accent": "city_wayfinding",
    },
    "sightseeing_tours": {
        "base": "hotel",
        "tint": (255, 242, 228),
        "glow_color": (255, 195, 135, 90),
        "bokeh_colors": [(255, 210, 160), (255, 235, 200)],
        "accent": "scenic_landmarks",
    },
    "immigration_customs": {
        "base": "airport",
        "tint": (240, 242, 248),
        "glow_color": (195, 210, 240, 80),
        "bokeh_colors": [(210, 225, 250), (255, 230, 210)],
        "accent": "customs_border",
    },

    # Career & Office
    "job_interview_office": {
        "base": "introducing_yourself",
        "tint": (250, 242, 235),
        "glow_color": (255, 200, 160, 85),
        "bokeh_colors": [(255, 215, 180), (255, 235, 215)],
        "accent": "executive_interview",
    },
    "interview_freshers": {
        "base": "introducing_yourself",
        "tint": (255, 245, 238),
        "glow_color": (255, 210, 175, 80),
        "bokeh_colors": [(255, 220, 190), (255, 240, 225)],
        "accent": "campus_interview",
    },
    "phone_video_interviews": {
        "base": "phone_calls",
        "tint": (245, 240, 250),  # Modern video studio
        "glow_color": (220, 195, 245, 80),
        "bokeh_colors": [(225, 210, 245), (255, 225, 215)],
        "accent": "remote_video_studio",
    },
    "first_day_at_work": {
        "base": "introducing_yourself",
        "tint": (252, 245, 235),
        "glow_color": (255, 215, 160, 85),
        "bokeh_colors": [(255, 225, 185), (255, 240, 220)],
        "accent": "onboarding_welcome",
    },
    "team_meetings": {
        "base": "phone_calls",
        "tint": (248, 245, 242),
        "glow_color": (240, 210, 180, 80),
        "bokeh_colors": [(245, 220, 195), (255, 235, 220)],
        "accent": "collaboration_room",
    },
    "business_phone_calls": {
        "base": "phone_calls",
        "tint": (246, 244, 240),
        "glow_color": (245, 205, 170, 80),
        "bokeh_colors": [(240, 215, 190), (255, 230, 210)],
        "accent": "executive_call",
    },
    "giving_presentations": {
        "base": "ielts_speaking_part1",
        "tint": (252, 246, 238),
        "glow_color": (255, 210, 165, 85),
        "bokeh_colors": [(255, 220, 180), (255, 240, 220)],
        "accent": "keynote_podium",
    },
    "customer_service": {
        "base": "phone_calls",
        "tint": (248, 246, 242),
        "glow_color": (235, 215, 190, 80),
        "bokeh_colors": [(240, 225, 205), (255, 235, 220)],
        "accent": "support_desk",
    },
    "asking_raise_promotion": {
        "base": "introducing_yourself",
        "tint": (250, 244, 236),
        "glow_color": (255, 205, 160, 85),
        "bokeh_colors": [(255, 215, 175), (255, 235, 215)],
        "accent": "leadership_office",
    },
    "feedback_conflict_work": {
        "base": "phone_calls",
        "tint": (248, 242, 238),
        "glow_color": (245, 200, 170, 80),
        "bokeh_colors": [(245, 210, 185), (255, 230, 215)],
        "accent": "quiet_meeting_nook",
    },
    "bank": {
        "base": "hotel",
        "tint": (240, 244, 250),  # Sophisticated modern banking slate
        "glow_color": (200, 215, 245, 80),
        "bokeh_colors": [(210, 225, 250), (255, 225, 195)],
        "accent": "modern_finance",
    },
    "online_orders_returns": {
        "base": "phone_calls",
        "tint": (250, 245, 240),
        "glow_color": (245, 210, 175, 80),
        "bokeh_colors": [(245, 220, 190), (255, 235, 220)],
        "accent": "logistics_support",
    },
    "renting_apartment": {
        "base": "introducing_yourself",
        "tint": (252, 246, 238),
        "glow_color": (255, 215, 170, 85),
        "bokeh_colors": [(255, 225, 190), (255, 240, 225)],
        "accent": "apartment_interior",
    },
    "talking_to_neighbors": {
        "base": "introducing_yourself",
        "tint": (255, 244, 232),
        "glow_color": (255, 205, 150, 90),
        "bokeh_colors": [(255, 215, 170), (255, 235, 205)],
        "accent": "community_lounge",
    },
    "salon_barber": {
        "base": "hotel",
        "tint": (252, 238, 242),  # Elegant salon rose
        "glow_color": (255, 190, 205, 85),
        "bokeh_colors": [(255, 210, 220), (255, 230, 225)],
        "accent": "salon_studio",
    },
    "home_repairs": {
        "base": "phone_calls",
        "tint": (250, 244, 235),
        "glow_color": (245, 205, 160, 80),
        "bokeh_colors": [(245, 215, 180), (255, 235, 215)],
        "accent": "workshop_study",
    },

    # Academic & Study
    "ielts_speaking_part2": {
        "base": "ielts_speaking_part1",
        "tint": (250, 245, 240),
        "glow_color": (255, 215, 170, 85),
        "bokeh_colors": [(255, 225, 190), (255, 240, 225)],
        "accent": "in_depth_examination",
    },
    "college_life": {
        "base": "ielts_speaking_part1",
        "tint": (252, 244, 235),
        "glow_color": (255, 210, 160, 90),
        "bokeh_colors": [(255, 220, 180), (255, 235, 210)],
        "accent": "campus_library",
    },
    "visa_interview": {
        "base": "ielts_speaking_part1",
        "tint": (245, 246, 252),  # Consular embassy slate
        "glow_color": (210, 220, 250, 80),
        "bokeh_colors": [(215, 225, 250), (255, 230, 215)],
        "accent": "consular_interview",
    },
    "group_discussion": {
        "base": "ielts_speaking_part1",
        "tint": (250, 245, 242),
        "glow_color": (245, 210, 180, 80),
        "bokeh_colors": [(245, 220, 195), (255, 235, 220)],
        "accent": "roundtable_dialogue",
    },

    # Beginners & Daily Routine
    "greetings_polite_words": {
        "base": "introducing_yourself",
        "tint": (255, 246, 238),
        "glow_color": (255, 215, 175, 85),
        "bokeh_colors": [(255, 225, 190), (255, 240, 225)],
        "accent": "friendly_living_room",
    },
    "numbers_time_dates": {
        "base": "phone_calls",
        "tint": (255, 242, 230),
        "glow_color": (255, 200, 150, 90),
        "bokeh_colors": [(255, 210, 165), (255, 235, 205)],
        "accent": "organized_study_clock",
    },
    "family_friends": {
        "base": "introducing_yourself",
        "tint": (255, 242, 232),
        "glow_color": (255, 205, 160, 90),
        "bokeh_colors": [(255, 215, 175), (255, 235, 210)],
        "accent": "cozy_hearth_sofa",
    },
    "daily_routine": {
        "base": "introducing_yourself",
        "tint": (255, 245, 230),  # Morning sunrise warmth
        "glow_color": (255, 215, 145, 95),
        "bokeh_colors": [(255, 225, 165), (255, 240, 200)],
        "accent": "morning_sunrise_desk",
    },
    "home_rooms": {
        "base": "introducing_yourself",
        "tint": (252, 246, 240),
        "glow_color": (255, 215, 180, 85),
        "bokeh_colors": [(255, 225, 195), (255, 240, 225)],
        "accent": "airy_modern_interior",
    },
    "clothes_colors_objects": {
        "base": "hotel",
        "tint": (255, 240, 238),
        "glow_color": (255, 200, 185, 85),
        "bokeh_colors": [(255, 215, 200), (255, 235, 225)],
        "accent": "color_palette_studio",
    },
    "weather_seasons": {
        "base": "introducing_yourself",
        "tint": (245, 248, 255),  # Clear sky daylight
        "glow_color": (210, 225, 255, 90),
        "bokeh_colors": [(200, 225, 255), (255, 230, 205)],
        "accent": "panoramic_sky_window",
    },
    "when_you_dont_understand": {
        "base": "phone_calls",
        "tint": (250, 245, 240),
        "glow_color": (245, 210, 175, 85),
        "bokeh_colors": [(245, 220, 190), (255, 235, 220)],
        "accent": "quiet_library_nook",
    },

    # Social & Fluency
    "making_friends": {
        "base": "restaurant",
        "tint": (255, 244, 235),
        "glow_color": (255, 205, 160, 90),
        "bokeh_colors": [(255, 215, 175), (255, 235, 210)],
        "accent": "social_cafe_lounge",
    },
    "giving_opinions": {
        "base": "phone_calls",
        "tint": (250, 245, 242),
        "glow_color": (245, 210, 180, 80),
        "bokeh_colors": [(245, 220, 195), (255, 235, 220)],
        "accent": "thoughtful_conversation",
    },
    "telling_stories": {
        "base": "phone_calls",
        "tint": (255, 240, 230),  # Evening storytelling warmth
        "glow_color": (255, 195, 140, 95),
        "bokeh_colors": [(255, 210, 160), (255, 230, 190)],
        "accent": "evening_ambient_lamp",
    },
    "hobbies_weekend_plans": {
        "base": "introducing_yourself",
        "tint": (252, 246, 236),
        "glow_color": (255, 215, 165, 85),
        "bokeh_colors": [(255, 225, 185), (255, 240, 215)],
        "accent": "weekend_lifestyle",
    },
    "complaints_apologies_thanks": {
        "base": "hotel",
        "tint": (250, 245, 240),
        "glow_color": (245, 210, 180, 80),
        "bokeh_colors": [(245, 220, 195), (255, 235, 220)],
        "accent": "concierge_courtesy",
    },
}


def create_thematic_background(scenario_id: str, cfg: dict) -> Image.Image:
    """
    Synthesizes a bespoke 1920x1080 scenario background from contextual base,
    color grading, custom ambient lighting in right 35%, and clean negative space in left 65%.
    """
    base_name = cfg.get("base", "introducing_yourself")
    base_path = SCENARIOS_DIR / base_name / "bg.png"
    if not base_path.exists():
        base_path = BASE_DIR / "assets" / "images" / "clean_peach_bg.png"

    # 1. Load and scale base image
    base_img = Image.open(base_path).convert("RGB").resize((1920, 1080), Image.Resampling.LANCZOS)

    # 2. Apply scenario-specific color grading matrix
    tint = cfg.get("tint", (255, 242, 235))
    tint_layer = Image.new("RGB", (1920, 1080), tint)
    graded = Image.blend(base_img, tint_layer, alpha=0.30)

    # Slight contrast/warmth tuning
    enhancer = ImageEnhance.Contrast(graded)
    graded = enhancer.enhance(1.05)

    # 3. Create ambient lighting in the right 35% (x: 1248 to 1920)
    # This illuminates the environment behind speaker_a without touching left 65% text area
    glow_img = Image.new("RGBA", (1920, 1080), (0, 0, 0, 0))
    glow_draw = ImageDraw.Draw(glow_img)

    glow_color = cfg.get("glow_color", (255, 200, 150, 85))
    glow_center_x = 1580
    glow_center_y = 540

    # Multi-layered radial glowing orb in right zone
    for r in range(480, 60, -40):
        alpha = int(glow_color[3] * (1.0 - (r / 480.0)) ** 1.5)
        color = (glow_color[0], glow_color[1], glow_color[2], alpha)
        glow_draw.ellipse(
            [glow_center_x - r, glow_center_y - int(r * 0.8), glow_center_x + r, glow_center_y + int(r * 0.8)],
            fill=color,
        )

    # Soft ambient bokeh circles in right background
    bokeh_colors = cfg.get("bokeh_colors", [(255, 215, 175), (255, 235, 210)])
    np.random.seed(abs(hash(scenario_id)) % (2**31))

    for _ in range(8):
        bx = int(np.random.uniform(1280, 1860))
        by = int(np.random.uniform(150, 900))
        br = int(np.random.uniform(25, 75))
        bcol = bokeh_colors[np.random.randint(len(bokeh_colors))]
        balpha = int(np.random.uniform(20, 50))
        glow_draw.ellipse(
            [bx - br, by - br, bx + br, by + br],
            fill=(bcol[0], bcol[1], bcol[2], balpha),
        )

    glow_blurred = glow_img.filter(ImageFilter.GaussianBlur(radius=25))

    # Composite lighting onto graded base
    graded_rgba = graded.convert("RGBA")
    composite = Image.alpha_composite(graded_rgba, glow_blurred)

    # 4. Clean Left 65% Negative Space: apply delicate soft gradient mask to ensure maximum readability
    mask = Image.new("L", (1920, 1080), 0)
    mask_draw = ImageDraw.Draw(mask)
    # Smooth horizontal mask protecting left 65% (0 to 1248px)
    for x in range(1248):
        opacity = int(45 * (1.0 - (x / 1248.0)))
        mask_draw.line([(x, 0), (x, 1080)], fill=opacity)

    soft_left_shade = Image.new("RGBA", (1920, 1080), (255, 248, 242, 0))
    composite.paste(Image.new("RGBA", (1920, 1080), (255, 248, 242, 35)), (0, 0), mask)

    # 5. Vignette around edges for cinematic framing
    vignette = Image.new("RGBA", (1920, 1080), (0, 0, 0, 0))
    v_draw = ImageDraw.Draw(vignette)
    v_draw.rectangle([0, 0, 1920, 1080], outline=(180, 130, 90, 40), width=4)
    final_img = Image.alpha_composite(composite, vignette.filter(ImageFilter.GaussianBlur(radius=10)))

    return final_img.convert("RGB")


def main():
    print("=" * 70)
    print("🚀 PROVISIONING ASSETS FOR ALL 50 ENGLISH SHADOWING SCENARIOS")
    print("=" * 70)

    with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
        manifest_data = json.load(f)
    scenarios = manifest_data.get("scenarios", [])

    print(f"Loaded {len(scenarios)} scenarios from manifest.")

    created_bgs = 0
    preserved_bgs = 0
    assigned_chars = 0

    hash_tracker = {}

    for sc in scenarios:
        sid = sc["id"]
        s_dir = SCENARIOS_DIR / sid
        s_dir.mkdir(parents=True, exist_ok=True)

        # -------------------------------------------------------------
        # 1. Background provisioning
        # -------------------------------------------------------------
        bg_dest = s_dir / "bg.png"

        if sid in CUSTOM_3D_SCENARIOS and bg_dest.exists():
            # Check that it's genuinely the custom generated one (not fallback copy)
            h = hashlib.md5(bg_dest.read_bytes()).hexdigest()
            if h != "4ce544378859029dd54d24b138128938":
                preserved_bgs += 1
                hash_tracker[sid] = h
            else:
                # Fallback was copied here; synthesize custom background
                cfg = SCENARIO_THEMES.get(sid, {"base": "introducing_yourself"})
                new_bg = create_thematic_background(sid, cfg)
                new_bg.save(str(bg_dest), "PNG", quality=95)
                h = hashlib.md5(bg_dest.read_bytes()).hexdigest()
                hash_tracker[sid] = h
                created_bgs += 1
        else:
            cfg = SCENARIO_THEMES.get(sid, {"base": "introducing_yourself"})
            new_bg = create_thematic_background(sid, cfg)
            new_bg.save(str(bg_dest), "PNG", quality=95)
            h = hashlib.md5(bg_dest.read_bytes()).hexdigest()
            hash_tracker[sid] = h
            created_bgs += 1

        # -------------------------------------------------------------
        # 2. Character Cutouts (speaker_a and speaker_b)
        # -------------------------------------------------------------
        chosen_speaker_a = SPEAKER_A_ASSIGNMENTS.get(sid, CHAR_SPEAKER_A_DEFAULT)
        chosen_speaker_b = SPEAKER_B_ASSIGNMENTS.get(sid, CHAR_SPEAKER_B_DEFAULT)
        dest_a = s_dir / "speaker_a.png"
        dest_b = s_dir / "speaker_b.png"

        # Strictly enforce female speaker_a cutout in scenario folder
        if chosen_speaker_a.exists():
            shutil.copy2(str(chosen_speaker_a), str(dest_a))
        else:
            shutil.copy2(str(CHAR_SPEAKER_A_DEFAULT), str(dest_a))

        # Strictly enforce male speaker_b cutout in scenario folder
        if chosen_speaker_b.exists():
            shutil.copy2(str(chosen_speaker_b), str(dest_b))
        else:
            shutil.copy2(str(CHAR_SPEAKER_B_DEFAULT), str(dest_b))

        assigned_chars += 1

    print("\n" + "=" * 70)
    print(f"✅ ASSET GENERATION COMPLETE:")
    print(f"   • Preserved {preserved_bgs} original custom 3D background renders")
    print(f"   • Synthesized {created_bgs} bespoke scenario backgrounds (1920x1080)")
    print(f"   • Provisioned {assigned_chars} scenario folders with speaker_a and speaker_b cutouts")
    print(f"   • Unique background hashes count: {len(set(hash_tracker.values()))} out of {len(scenarios)}")
    print("=" * 70)


if __name__ == "__main__":
    main()

