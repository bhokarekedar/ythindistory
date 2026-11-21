# Enhancements Log

## Phase 1: Schema and Chunk Merge
- **Changes**: Added `ShortsItem` and `merge_script_chunks()` in `schema.py`. Added optional `shorts` to `ShadowScript`, `stress` to speech segments/lines, and `scene` to `SectionTitleSegment`.
- **Testing**: Added `TestPhase1SchemaAndChunkMerge` in `test_enhancements.py`; verified parsing of shorts, stress, scene, and deep-copy chunk merging.
- **Status**: Completed, 20/20 unit tests green.
