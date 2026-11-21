# Enhancements Log

## Phase 1: Schema and Chunk Merge
- **Changes**: Added `ShortsItem` and `merge_script_chunks()` in `schema.py`. Added optional `shorts` to `ShadowScript`, `stress` to speech segments/lines, and `scene` to `SectionTitleSegment`.
- **Testing**: Added `TestPhase1SchemaAndChunkMerge` in `test_enhancements.py`; verified parsing of shorts, stress, scene, and deep-copy chunk merging.
- **Status**: Completed, 20/20 unit tests green.

## Phase 2: Script Validator (Feature 8)
- **Changes**: Created `validator.py` with `validate_script_content()` and `ValidationReport`. Enforces blocking ERRORS (missing title, duplicate IDs, missing spoken for chapters or digits/currencies) and non-blocking WARNINGS (expected shadow lines threshold [default 64], estimated duration check outside 15-20 min, stress word not found). Wired directly into `pipeline.run()`.
- **Testing**: Added `TestPhase2ScriptValidator` in `test_enhancements.py` covering error and warning fixtures.
- **Status**: Completed, 22/22 unit tests green.

## Phase 3: Config and Pause Formulas, Countdown Metadata (Feature 1 Logic)
- **Changes**: Made pause buffers configurable in `config.json` with sentence length ranges (`buffer_short_range: [2.0, 3.0]`, `buffer_long_range: [3.0, 4.0]`), `min_pause_seconds` (3.0s), and `free_answer_pause_seconds` (12.0s). In `timeline.py`, updated `TimelineEvent` with `round_label`, `part_label`, `stress_words`, `scene_description`, `speaker_side`, and `pause_countdown_total`. In `shadow_pair`, calculated each line's pause from that line's own duration.
- **Testing**: Added `TestPhase3PauseFormulasAndMetadata` in `test_enhancements.py` testing short sentence buffer math, min pause clamping, fixed free answer duration, and shadow pair line-specific timings.
- **Status**: Completed, 26/26 unit tests green.
