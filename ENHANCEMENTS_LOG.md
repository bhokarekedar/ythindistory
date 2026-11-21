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

## Phase 4: Visual Countdown Bar, Listen/Round Badges, End-of-Pause Chime (Feature 1 Visuals)
- **Changes**: In `visual_engine.py`, added visual countdown progress bar draining across pause duration with "Your turn" / "Answer in your own words" and remaining seconds. Configured transition to yellow in final 20%. Added "Listen" and "Round N of M" status badges. Flattened waveforms to `min_h` during pause. In `audio_builder.py`, generated soft 880Hz chime tick mixed into silence at pause end without changing audio clock duration.
- **Testing**: Added `TestPhase4CountdownAndChime` in `test_enhancements.py`; proved bit-exact audio duration with chime ON vs OFF. Rendered key test frames to `tests/output/phase_4/` and verified visual states and pixel color transitions.
- **Status**: Completed, 28/28 unit tests green.

## Phase 5: Visual Stress Word Highlighting (Feature 2)
- **Changes**: Added `stress_color` to `theme.json` and toggle `stress_highlighting` in `config.json`. In `visual_engine.py`, implemented case-insensitive and punctuation-agnostic word matching for stress words. During speech, stress words retain warm accent color; when actively spoken, the white pill background remains with stress accent border and text. During pauses, stress words remain highlighted in `stress_color`.
- **Testing**: Added `TestPhase5StressWordHighlighting` in `test_enhancements.py`. Rendered and verified key test frames in `tests/output/phase_5/`.
- **Status**: Completed, 29/29 unit tests green.

## Phase 6: Part Progress Indicator and Two-Voice Layout (Features 4 and 5)
- **Changes**: Added `show_part_counter`, `show_overall_progress`, and `show_speaker_labels` toggles to `config.json`. In `visual_engine.py`, rendered subtle "Part N of M" badge at top-right, thin 5px video progress bar along top, and distinct speaker name pill badges ("Emma" for Speaker A, "Alex" for Speaker B) with custom colors. Anchored Speaker A left and Speaker B +80px right for dialogue and shadow_pair. In `video_renderer.py`, streamed global video progress fraction.
- **Testing**: Added `TestPhase6PartProgressAndMultiVoice` in `test_enhancements.py`; validated layout coordinates shift for Speaker B and verified pixel colors for top progress bar.
- **Status**: Completed, 30/30 unit tests green.

## Phase 7: Chapters and YouTube Metadata Export (Feature 6)
- **Changes**: In `exporters.py`, upgraded `export_youtube_metadata()` to generate `metadata.json`, `video_metadata.json`, `description.txt`, `tags.txt`, and `pinned_comment.txt`. Enforces YouTube chapter rules (00:00 start, at least 3 chapters, each at least 10s apart); replaces `{{CHAPTERS}}` or safely omits with warning if requirements are not met.
- **Testing**: Added `TestPhase7ChaptersAndMetadataExport` in `test_enhancements.py` covering valid export and invalid chapter omissions.
- **Status**: Completed, 32/32 unit tests green.

## Phase 8: Scene Illustrations per Part (Feature 3)
- **Changes**: Created `scene_manager.py` with `generate_scene_image()` (appends `segment_id | prompt` to `scenes/prompts.txt`) and `load_and_prepare_scene_image()`. In `visual_engine.py`, implemented custom scene image resolution from `scenes/` folder per part with rounded corners, falling back gracefully to the default character without ever obscuring text. Wired prompt logging into `pipeline.py`.
- **Testing**: Added `TestPhase8SceneIllustrations` in `test_enhancements.py`; validated prompt file output and verified custom image rendering and fallback in `tests/output/phase_8/`.
- **Status**: Completed, 34/34 unit tests green.

## Phase 9: YouTube Shorts Export (Feature 7)
- **Changes**: Created `shorts_generator.py` with `ShortsGenerator` and `export_all_shorts()`. Renders 1080x1920 vertical format reusing cached audio and whisper timestamps without recalling TTS. Features top hook text banner, centered text card with active pill highlighting, lower-third illustration, animated waveforms, draining pause countdown, and bottom channel call-to-action. Handles missing segment IDs gracefully by logging an error and skipping. Wired into `pipeline.py`.
- **Testing**: Added `TestPhase9ShortsExport` in `test_enhancements.py`; verified vertical frame rendering (1080x1920) and non-crashing missing segment ID handling.
- **Status**: Completed, 36/36 unit tests green.

## Phase 10: Production Readiness (Rendering Workflow - Feature 9)
- **Changes**:
  - Implemented `resume=True` in `VideoRenderer` to verify and skip already-rendered outputs via ffprobe duration checks.
  - Implemented `preview_part` in `pipeline.py` to filter and render a single chosen part at fast preset speeds.
  - Added live single-line ETA and fps rendering progress in terminal.
  - Added `merge_chunks(chunk1_path, chunk2_path, out_path)` utility to merge script JSON chunks effortlessly.
  - Confirmed audio and whisper alignment caching based on voice + text hash.
- **Testing**: Added `TestPhase10ProductionReadiness` in `test_enhancements.py` testing merge chunks helper, resume verification, and preview part filtering.
- **Status**: Completed, 39/39 unit tests green.
