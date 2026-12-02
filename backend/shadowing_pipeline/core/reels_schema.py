"""Independent Pydantic schema and validation for 9:16 Reels scripts.

Reels scripts are standalone and do not require 16:9 YouTube lesson metadata,
section chapters, or 36-line lesson durations.
"""

from typing import Any, Dict, List, Optional, Tuple, Union
from pydantic import BaseModel, Field, ValidationError

from shadowing_pipeline.core.schema import SegmentUnion


class ReelScript(BaseModel):
    """Schema for a single standalone 9:16 Reel."""

    title: str = Field(min_length=1, description="Reel title / filename slug")
    hook_text: str = Field(min_length=1, description="Hook text displayed at top of Reel")
    scenario: Optional[str] = Field(default=None, description="Scenario folder name for character assets")
    segments: List[SegmentUnion] = Field(min_length=1, description="Ordered segments for this Reel")
    caption: Optional[str] = Field(default="", description="Social caption for Instagram Reels / YouTube Shorts")
    hashtags: List[str] = Field(default_factory=list, description="Hashtags e.g. ['#english', '#shadowing']")
    end_text: Optional[str] = Field(default=None, description="Optional custom CTA text at bottom")
    max_duration_seconds: Optional[float] = Field(default=None, description="Optional override for max duration")
    youtube: Optional[Dict[str, Any]] = Field(default=None, description="Optional YouTube Shorts metadata")
    settings: Optional[Dict[str, Any]] = Field(default=None, description="Optional voice/speed overrides")


class ReelsBatchScript(BaseModel):
    """Schema for a batch of standalone 9:16 Reels."""

    reels: List[ReelScript] = Field(min_length=1, description="List of independent Reels to render")
    settings: Optional[Dict[str, Any]] = Field(default=None, description="Shared voice/speed overrides")


def parse_and_validate_reel_script(
    raw_data: Dict[str, Any],
) -> Tuple[List[ReelScript], Optional[Dict[str, Any]], List[str]]:
    """Parses either a single ReelScript or a ReelsBatchScript dict.

    Returns:
        (reels_list, top_level_settings, warnings)
    Raises:
        ValueError on invalid schema.
    """
    warnings: List[str] = []

    if "reels" in raw_data and isinstance(raw_data["reels"], list):
        try:
            batch = ReelsBatchScript.model_validate(raw_data)
        except ValidationError as e:
            raise ValueError(f"Reels batch validation failed:\n{e}") from e
        return batch.reels, batch.settings, warnings

    # Single Reel script
    try:
        reel = ReelScript.model_validate(raw_data)
    except ValidationError as e:
        raise ValueError(f"Reel script validation failed:\n{e}") from e
    return [reel], reel.settings, warnings
