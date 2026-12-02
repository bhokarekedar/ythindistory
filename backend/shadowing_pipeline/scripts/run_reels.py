"""Standalone CLI to render 9:16 English shadowing Reels.

Usage:
    python -m shadowing_pipeline.scripts.run_reels path/to/reels_script.json -o output/reels
"""

import argparse
import json
import sys
from pathlib import Path

from shadowing_pipeline.core.reels_pipeline import ReelsPipeline


def main() -> int:
    parser = argparse.ArgumentParser(description="Render standalone 9:16 English shadowing Reels.")
    parser.add_argument("script", help="Path to a ReelScript or ReelsBatchScript JSON file.")
    parser.add_argument("-o", "--output-dir", default="output/reels", help="Directory to write Reel MP4s and metadata.")
    parser.add_argument("-c", "--config", default=None, help="Optional path to custom reels_config.json.")
    parser.add_argument("--no-resume", action="store_true", help="Re-render even if output MP4 already exists.")
    args = parser.parse_args()

    script_path = Path(args.script)
    if not script_path.exists():
        print(f"Error: Script file not found: {script_path}", file=sys.stderr)
        return 1

    pipeline = ReelsPipeline(config_path=args.config)
    result = pipeline.run(
        script_input=str(script_path),
        output_dir=args.output_dir,
        resume=not args.no_resume,
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

