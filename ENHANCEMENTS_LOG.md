# Enhancements Log

## Phase 1: Schema and Chunk Merge
- **Changes**: Added `ShortsItem` and `merge_script_chunks()` in `schema.py`. Added optional `shorts` to `ShadowScript`, `stress` to speech segments/lines, and `scene` to `SectionTitleSegment`.
- **Testing**: Added `TestPhase1SchemaAndChunkMerge` in `test_enhancements.py`; verified parsing of shorts, stress, scene, and deep-copy chunk merging.
- **Status**: Completed, 20/20 unit tests green.

## Phase 2: Script Validator (Feature 8)
- **Changes**: Created `validator.py` with `validate_script_content()` and `ValidationReport`. Enforces blocking ERRORS (missing title, duplicate IDs, missing spoken for chapters or digits/currencies) and non-blocking WARNINGS (expected shadow lines threshold [default 64], estimated duration check outside 15-20 min, stress word not found). Wired directly into `pipeline.run()`.
- **Testing**: Added `TestPhase2ScriptValidator` in `test_enhancements.py` covering error and warning fixtures.
- **Status**: Completed, 22/22 unit tests green.
