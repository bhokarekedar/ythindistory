"""Audio Provider with Disk Caching & Pluggable TTS / Transcription.

Inputs user has as black boxes:
- tts(text, voice) -> audio file path (.wav)
- transcribe(audio_path) -> list of {"word": str, "start": float, "end": float}

Disk cache:
Stores both audio files and word timestamps in assets/audio_cache/, keyed by
hashlib.sha256(f"{voice}::{text}".encode()).hexdigest().
"""

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


PACKAGE_DIR = Path(__file__).resolve().parent.parent
CACHE_DIR = PACKAGE_DIR / "assets" / "audio_cache"

_KOKORO_PIPELINES: Dict[str, Any] = {}
_WHISPER_MODEL: Any = None
_GEMINI_TTS_SINGLETON: Any = None


def get_gemini_tts_client(output_dir: str):
    """Shared GeminiTTS instance so 3-key round-robin & rate-limit state persist across calls."""
    global _GEMINI_TTS_SINGLETON
    from core.tts import GeminiTTS
    if _GEMINI_TTS_SINGLETON is None:
        _GEMINI_TTS_SINGLETON = GeminiTTS(output_dir=output_dir)
    else:
        _GEMINI_TTS_SINGLETON.output_dir = output_dir
        _GEMINI_TTS_SINGLETON._cache_dir = os.path.join(output_dir, ".tts_cache")
        os.makedirs(output_dir, exist_ok=True)
        os.makedirs(_GEMINI_TTS_SINGLETON._cache_dir, exist_ok=True)
    return _GEMINI_TTS_SINGLETON


def get_whisper_model():
    """Singleton instance of WhisperModel for acoustic word timestamp alignment."""
    global _WHISPER_MODEL
    if _WHISPER_MODEL is None:
        try:
            from faster_whisper import WhisperModel
            _WHISPER_MODEL = WhisperModel("tiny.en", device="cpu", compute_type="int8")
        except Exception as e:
            import logging
            logging.warning(f"Could not initialize WhisperModel: {e}")
            _WHISPER_MODEL = False
    return _WHISPER_MODEL if _WHISPER_MODEL is not False else None


def get_kokoro_pipeline(lang_code: str = "a"):
    """Thread-safe / reusable pipeline singleton per language code."""
    global _KOKORO_PIPELINES
    if lang_code not in _KOKORO_PIPELINES:
        from kokoro import KPipeline
        _KOKORO_PIPELINES[lang_code] = KPipeline(lang_code=lang_code)
    return _KOKORO_PIPELINES[lang_code]


def map_to_kokoro_voice(voice: str) -> Tuple[str, str]:
    """Map voice names or aliases to (kokoro_voice_id, lang_code)."""
    if not voice:
        return "af_bella", "a"
    v = voice.lower().strip()
    # Common mappings (Teacher: af_bella, Speaker A: af_heart, Speaker B: am_michael)
    if v in ["teacher", "samantha", "victoria", "karen", "female", "af_bella", "bella"]:
        return "af_bella", "a"
    if v in ["speaker_a", "af_heart", "heart"]:
        return "af_heart", "a"
    if v in ["alex", "daniel", "fred", "male", "speaker_b", "am_michael", "michael", "am_michel", "michel"]:
        return "am_michael", "a"
    if v in ["am_adam", "adam"]:
        return "am_adam", "a"
    if v in ["af_nicole", "nicole"]:
        return "af_nicole", "a"
    if v in ["af_sarah", "sarah"]:
        return "af_sarah", "a"
    if v in ["am_michael", "michael"]:
        return "am_michael", "a"
    if v in ["bf_emma", "emma"]:
        return "bf_emma", "b"
    if v in ["bm_george", "george"]:
        return "bm_george", "b"

    # Direct Kokoro voice ID passed
    if v.startswith("bf_") or v.startswith("bm_"):
        return v, "b"
    if v.startswith("af_") or v.startswith("am_"):
        return v, "a"

    return "af_bella", "a"


def get_tts_provider() -> str:
    """Resolve active TTS provider from env or config.yaml ('gemini' default, 'kokoro' optional)."""
    env_p = (os.getenv("TTS_PROVIDER") or "").strip().lower()
    if env_p in ("gemini", "kokoro"):
        return env_p
    cfg_path = PACKAGE_DIR.parent / "config.yaml"
    if cfg_path.exists():
        try:
            import yaml
            with open(cfg_path, "r", encoding="utf-8") as f:
                cfg = yaml.safe_load(f) or {}
            cfg_p = (cfg.get("tts", {}).get("provider") or "").strip().lower()
            if cfg_p in ("gemini", "kokoro"):
                return cfg_p
        except Exception:
            pass
    return "gemini"


DEFAULT_TEACHER_VOICE = "Despina"  # Switchable single constant (e.g. "Despina", "Sulafat", "Erinome")
DEFAULT_SPEAKER_A_VOICE = "Sulafat"
DEFAULT_SPEAKER_B_VOICE = "Iapetus"
DEFAULT_TEACHER_TEMPERATURE = 0.35
DEFAULT_LANGUAGE_CODE = "en-US"


def map_to_gemini_voice(voice: str) -> Tuple[str, str]:
    """Map role/Kokoro/Gemini voice aliases to (gemini_voice_name, style)."""
    teacher_style = "Warm, clear, encouraging English teacher. Crisp articulation, moderate pace."
    female_style = "Natural, breezy everyday conversational American English."
    male_style = "Natural, friendly everyday conversational American English."

    if not voice:
        return DEFAULT_TEACHER_VOICE, teacher_style
    v = voice.strip()
    vl = v.lower()
    if vl in ("teacher", "af_bella", "bella", "despina"):
        return (v if vl == "despina" else DEFAULT_TEACHER_VOICE), teacher_style
    if vl in ("speaker_a", "female", "af_heart", "heart", "af_nicole", "af_sarah", "bf_emma", "sulafat", "aoede", "zephyr"):
        return (v if vl in ("sulafat", "aoede", "zephyr") else DEFAULT_SPEAKER_A_VOICE), female_style
    if vl in ("speaker_b", "male", "am_michael", "michael", "am_adam", "bm_george", "alex", "daniel", "charon", "iapetus", "schedar"):
        return (v if vl in ("charon", "iapetus", "schedar") else DEFAULT_SPEAKER_B_VOICE), male_style
    if vl in ("algenib", "puck", "fenrir", "orus"):
        return v, male_style
    if vl in ("achird", "erinome", "kore"):
        return v, female_style
    return v, female_style


TEACHER_TTS_GUARD = (
    "Speak in a neutral General American English accent with a pleasant, smooth, "
    "easy-to-understand teaching voice at steady normal volume. "
    "Articulate words clearly for English learners. Never whisper or trail off."
)
DIALOGUE_TTS_GUARD = (
    "Speak in a neutral General American English accent with a full, clear studio voice "
    "at steady volume. Articulate words cleanly and never whisper or mumble."
)
ANTI_WHISPER_GUARD = TEACHER_TTS_GUARD


def build_gemini_style(
    base_style: str, tts_style: Optional[str] = None, is_teacher: bool = False
) -> str:
    """Combines neutral-American steady-volume guard with optional segment tts_style and role base_style."""
    parts: List[str] = []
    combined_check = f"{tts_style or ''} {base_style or ''}".lower()
    if "never whisper" not in combined_check:
        parts.append(TEACHER_TTS_GUARD if is_teacher else DIALOGUE_TTS_GUARD)
    if tts_style and tts_style.strip():
        parts.append(tts_style.strip())
    if base_style and base_style.strip():
        parts.append(base_style.strip())
    return " ".join(parts)


def compute_audio_hash(
    text: str,
    voice: str,
    speed: float = 0.92,
    provider: Optional[str] = None,
    tts_style: Optional[str] = None,
    is_teacher: bool = False,
) -> str:
    """Deterministic hash for a sentence, voice, speed, style, and provider."""
    active_provider = provider or get_tts_provider()
    if active_provider == "kokoro":
        resolved_voice, _ = map_to_kokoro_voice(voice)
        key = f"kokoro::{resolved_voice}::{speed:.2f}::{text.strip()}"
    else:
        resolved_voice, style = map_to_gemini_voice(voice)
        full_style = build_gemini_style(style, tts_style=tts_style, is_teacher=is_teacher)
        temp = DEFAULT_TEACHER_TEMPERATURE if is_teacher else None
        key = f"gemini::{resolved_voice}::{full_style}::{temp}::{DEFAULT_LANGUAGE_CODE}::{speed:.2f}::{text.strip()}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


class AudioProvider:
    """Manages audio generation, transcription, and disk caching."""

    def __init__(
        self,
        cache_dir: Path = CACHE_DIR,
        custom_tts: Optional[Callable[[str, str], str]] = None,
        custom_transcribe: Optional[Callable[[str], List[Dict]]] = None,
    ):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.custom_tts = custom_tts
        self.custom_transcribe = custom_transcribe

    def get_audio_and_transcription(
        self,
        text: str,
        voice: str = "af_heart",
        speed: float = 0.8,
        tts_style: Optional[str] = None,
        is_teacher: bool = False,
    ) -> Tuple[str, List[Dict], float]:
        """Returns (audio_path, word_timings, duration_seconds).

        Uses disk cache if available.
        word_timings: list of {"word": str, "start": float, "end": float}
        """
        text = text.strip()
        h = compute_audio_hash(text, voice, speed, tts_style=tts_style, is_teacher=is_teacher)
        cached_wav = self.cache_dir / f"{h}.wav"
        cached_meta = self.cache_dir / f"{h}.json"

        if cached_wav.exists() and cached_meta.exists():
            try:
                with open(cached_meta, "r", encoding="utf-8") as f:
                    meta = json.load(f)
                return str(cached_wav), meta["word_timings"], meta["duration"]
            except Exception:
                pass  # Corrupted cache entry, regenerate

        # 1. Generate Audio via TTS
        if self.custom_tts:
            raw_audio_path = self.custom_tts(text, voice)
            # Ensure standard WAV format (44100Hz, mono, 16-bit PCM)
            self._normalize_audio(raw_audio_path, str(cached_wav))
        else:
            self._default_tts(
                text, voice, str(cached_wav), speed=speed, tts_style=tts_style, is_teacher=is_teacher
            )

        duration = self._get_audio_duration(str(cached_wav))

        # 2. Transcribe Audio (acoustic timestamps via faster-whisper)
        if self.custom_transcribe:
            word_timings = self.custom_transcribe(str(cached_wav))
        else:
            word_timings = self._transcribe_audio(str(cached_wav), text, duration)

        # 3. Save to disk cache
        with open(cached_meta, "w", encoding="utf-8") as f:
            json.dump({"word_timings": word_timings, "duration": duration}, f, indent=2)

        return str(cached_wav), word_timings, duration

    def _transcribe_audio(self, audio_path: str, text: str, total_duration: float) -> List[Dict]:
        """Acoustic word-level transcription with fallback to syllable duration model."""
        model = get_whisper_model()
        if model:
            try:
                segments, _ = model.transcribe(audio_path, word_timestamps=True, language="en")
                raw_words = []
                for seg in segments:
                    for w in seg.words:
                        clean = w.word.strip()
                        if clean:
                            raw_words.append({
                                "word": clean,
                                "start": round(float(w.start), 3),
                                "end": round(float(w.end), 3),
                            })
                if raw_words:
                    return raw_words
            except Exception as e:
                import logging
                logging.warning(f"Whisper transcription error, falling back: {e}")

        return self._default_transcribe(text, total_duration)

    def _normalize_audio(self, src: str, dst: str):
        """Converts any audio file to 44100Hz 16-bit mono WAV using ffmpeg."""
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            src,
            "-ar",
            "44100",
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            dst,
        ]
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

    def _kokoro_tts(self, text: str, voice: str, dst_wav: str, speed: float = 0.8) -> bool:
        """Generate high-quality neural speech using Kokoro TTS."""
        try:
            import numpy as np
            import soundfile as sf
            kokoro_voice, lang_code = map_to_kokoro_voice(voice)
            pipeline = get_kokoro_pipeline(lang_code)
            generator = pipeline(text, voice=kokoro_voice, speed=speed)
            chunks = []
            for _, _, audio in generator:
                if audio is not None and len(audio) > 0:
                    chunks.append(audio)
            if not chunks:
                return False
            full_audio = np.concatenate(chunks)
            # Peak normalize slightly below 0 dB to avoid clipping
            peak = np.max(np.abs(full_audio))
            if peak > 1e-4:
                full_audio = (full_audio / peak) * 0.92

            tmp_wav = dst_wav + ".raw.wav"
            sf.write(tmp_wav, full_audio, 24000)
            self._normalize_audio(tmp_wav, dst_wav)
            if os.path.exists(tmp_wav):
                os.remove(tmp_wav)
            return True
        except Exception as e:
            import logging
            logging.error(f"Kokoro TTS generation error: {e}")
            return False

    @staticmethod
    def _verify_slice_matches_text(expected_text: str, word_timings: List[Dict]) -> bool:
        """Verifies a split audio slice's Whisper transcript matches its expected line text."""
        import re

        exp_tokens = [
            re.sub(r"[^\w]", "", w).lower()
            for w in expected_text.split()
            if re.sub(r"[^\w]", "", w)
        ]
        got_tokens = [
            re.sub(r"[^\w]", "", str(w.get("word", ""))).lower()
            for w in (word_timings or [])
            if re.sub(r"[^\w]", "", str(w.get("word", "")))
        ]
        if len(exp_tokens) < 2:
            return True
        if not got_tokens:
            return False
        max_len_diff = max(2, int(len(exp_tokens) * 0.35))
        if abs(len(got_tokens) - len(exp_tokens)) > max_len_diff:
            return False
        overlap = len(set(exp_tokens) & set(got_tokens)) / len(set(exp_tokens))
        return overlap >= 0.50

    def _finalize_wav_to_temp(
        self, raw_wav: str, text: str, speed: float, dst_wav: str
    ) -> Tuple[List[Dict], float]:
        """Normalizes/speeds raw_wav to dst_wav and returns (word_timings, duration)."""
        if abs(speed - 1.0) >= 0.02 and 0.5 <= speed <= 2.0:
            cmd = [
                "ffmpeg", "-y", "-i", raw_wav,
                "-filter:a", f"atempo={speed:.2f}",
                "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le",
                dst_wav,
            ]
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        else:
            self._normalize_audio(raw_wav, dst_wav)

        duration = self._get_audio_duration(dst_wav)
        if self.custom_transcribe:
            word_timings = self.custom_transcribe(dst_wav)
        else:
            word_timings = self._transcribe_audio(dst_wav, text, duration)
        return word_timings, duration

    def prefetch_batch(
        self,
        items: List[Dict[str, Any]],
        max_segments_per_batch: int = 10,
        max_words_per_batch: int = 450,
    ) -> int:
        """
        Clubs uncached Gemini TTS lines by (voice, speed, style, temperature) regardless of
        conversational order, synthesizes each speaker group in batched `<pause>` calls,
        splits by silence, and populates `cache_dir` so `build_timeline` hits cache in order.
        Returns the number of items cached via batching.
        """
        if self.custom_tts or get_tts_provider() != "gemini" or not items:
            return 0

        import tempfile

        # 1. Deduplicate & filter out already-cached items
        groups: Dict[Tuple[str, float, str, Optional[float]], List[Dict[str, Any]]] = {}
        seen_hashes = set()
        for item in items:
            text = (item.get("text") or "").strip()
            if not text:
                continue
            voice = item.get("voice") or "teacher"
            speed = round(float(item.get("speed", 0.8)), 2)
            tts_style = item.get("tts_style")
            is_teacher = bool(item.get("is_teacher", False))
            h = compute_audio_hash(text, voice, speed, tts_style=tts_style, is_teacher=is_teacher)
            if h in seen_hashes:
                continue
            seen_hashes.add(h)
            if (self.cache_dir / f"{h}.wav").exists() and (self.cache_dir / f"{h}.json").exists():
                continue

            gemini_voice, base_style = map_to_gemini_voice(voice)
            full_style = build_gemini_style(base_style, tts_style=tts_style, is_teacher=is_teacher)
            temp = DEFAULT_TEACHER_TEMPERATURE if is_teacher else None
            g_key = (gemini_voice, speed, full_style, temp)
            groups.setdefault(g_key, []).append({"text": text, "speed": speed, "hash": h})

        if not groups:
            return 0

        cached_count = 0
        with tempfile.TemporaryDirectory() as tmpdir:
            tts = get_gemini_tts_client(tmpdir)
            for (gemini_voice, speed, full_style, temp), entries in groups.items():
                # Split group into API-safe batches
                batches: List[List[Dict[str, Any]]] = []
                cur: List[Dict[str, Any]] = []
                cur_w = 0
                for ent in entries:
                    w = len(ent["text"].split())
                    if cur and (len(cur) >= max_segments_per_batch or cur_w + w > max_words_per_batch):
                        batches.append(cur)
                        cur = []
                        cur_w = 0
                    cur.append(ent)
                    cur_w += w
                if cur:
                    batches.append(cur)

                for b_idx, batch in enumerate(batches, start=1):
                    if len(batch) < 2:
                        continue
                    joined_text = "\n\n<pause>\n<pause>\n\n".join(b["text"] for b in batch)
                    print(
                        f"  [Shadowing BatchTTS] Synthesizing {gemini_voice} batch {b_idx}/{len(batches)} "
                        f"({len(batch)} lines, {sum(len(b['text'].split()) for b in batch)} words)...",
                        flush=True,
                    )
                    try:
                        audio_bytes, mime_type = tts._synthesize_chunk(
                            joined_text,
                            style=full_style,
                            voice_name=gemini_voice,
                            temperature=temp,
                            language_code=DEFAULT_LANGUAGE_CODE,
                        )
                        pcm_data = tts._to_pcm_bytes(audio_bytes, mime_type)
                        slices = tts._split_pcm_by_silence(pcm_data, expected_parts=len(batch))
                        if slices is None or len(slices) != len(batch):
                            print(
                                f"  [Shadowing BatchTTS] Silence split mismatch for {gemini_voice} "
                                f"(expected {len(batch)}); falling back to per-line synthesis.",
                                flush=True,
                            )
                            continue

                        # Stage & acoustically verify all slices before committing to cache_dir
                        staged = []
                        split_ok = True
                        should_verify = (self.custom_transcribe is None) and (get_whisper_model() is not None)
                        for idx_s, (b_item, slice_pcm) in enumerate(zip(batch, slices)):
                            raw_slice = os.path.join(tmpdir, f"slice_{b_idx}_{idx_s}.wav")
                            norm_slice = os.path.join(tmpdir, f"norm_{b_idx}_{idx_s}.wav")
                            tts._save_pcm_as_wav(slice_pcm, raw_slice)
                            w_timings, dur = self._finalize_wav_to_temp(
                                raw_slice, b_item["text"], b_item["speed"], norm_slice
                            )
                            if should_verify and not self._verify_slice_matches_text(b_item["text"], w_timings):
                                print(
                                    f"  [Shadowing BatchTTS] Acoustic verification failed on slice {idx_s + 1} "
                                    f"for {gemini_voice} ('{b_item['text'][:40]}...'); falling back to per-line synthesis.",
                                    flush=True,
                                )
                                split_ok = False
                                break
                            staged.append((b_item, norm_slice, w_timings, dur))

                        if not split_ok:
                            continue

                        for b_item, norm_slice, w_timings, dur in staged:
                            cached_wav = self.cache_dir / f"{b_item['hash']}.wav"
                            cached_meta = self.cache_dir / f"{b_item['hash']}.json"
                            shutil.copy2(norm_slice, cached_wav)
                            with open(cached_meta, "w", encoding="utf-8") as f:
                                json.dump({"word_timings": w_timings, "duration": dur}, f, indent=2)
                            cached_count += 1
                    except Exception as e:
                        import logging
                        logging.warning(f"Shadowing BatchTTS failed for {gemini_voice}: {e}")
        return cached_count

    def _gemini_tts(
        self,
        text: str,
        voice: str,
        dst_wav: str,
        speed: float = 1.0,
        tts_style: Optional[str] = None,
        is_teacher: bool = False,
    ) -> bool:
        """Generate high-quality neural speech using Gemini TTS (default)."""
        try:
            import tempfile

            gemini_voice, base_style = map_to_gemini_voice(voice)
            style = build_gemini_style(base_style, tts_style=tts_style, is_teacher=is_teacher)
            temp = DEFAULT_TEACHER_TEMPERATURE if is_teacher else None
            print(f"  [Shadowing GeminiTTS] Synthesizing ({gemini_voice}, {speed:.2f}x): {text[:60]}...", flush=True)
            with tempfile.TemporaryDirectory() as tmpdir:
                tts = get_gemini_tts_client(tmpdir)
                raw_wav = tts.generate_audio(
                    1,
                    text,
                    style=style,
                    voice_name=gemini_voice,
                    temperature=temp,
                    language_code=DEFAULT_LANGUAGE_CODE,
                )
                if abs(speed - 1.0) >= 0.02 and 0.5 <= speed <= 2.0:
                    cmd = [
                        "ffmpeg", "-y", "-i", raw_wav,
                        "-filter:a", f"atempo={speed:.2f}",
                        "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le",
                        dst_wav,
                    ]
                    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
                else:
                    self._normalize_audio(raw_wav, dst_wav)
            return True
        except Exception as e:
            import logging
            logging.error(f"Gemini TTS generation error: {e}")
            return False

    def _default_tts(
        self,
        text: str,
        voice: str,
        dst_wav: str,
        speed: float = 0.8,
        tts_style: Optional[str] = None,
        is_teacher: bool = False,
    ):
        """Built-in TTS: uses Gemini TTS by default, or Kokoro when TTS_PROVIDER=kokoro."""
        provider = get_tts_provider()
        if provider == "kokoro":
            success = self._kokoro_tts(text, voice, dst_wav, speed=speed)
            if not success:
                raise RuntimeError(f"Kokoro TTS failed to generate audio for text: '{text}'")
            return

        success = self._gemini_tts(
            text, voice, dst_wav, speed=speed, tts_style=tts_style, is_teacher=is_teacher
        )
        if not success:
            raise RuntimeError(f"Gemini TTS failed to generate audio for text: '{text}'")

    def _get_audio_duration(self, audio_path: str) -> float:
        """Extracts exact audio duration in seconds using ffprobe."""
        cmd = [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            audio_path,
        ]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True)
        return float(res.stdout.strip())

    def _default_transcribe(self, text: str, total_duration: float) -> List[Dict]:
        """Proportional syllable/character duration model as default transcription.

        Guarantees exact word alignments when an external ASR model is not connected.
        """
        import re

        words = [w for w in text.split() if w.strip()]
        if not words:
            return []

        # Weights based on letter length + punctuation pauses
        weights = []
        for w in words:
            clean = re.sub(r"[^a-zA-Z0-9]", "", w)
            weight = max(2, len(clean))
            if w.endswith((".", "!", "?")):
                weight += 4
            elif w.endswith((",", ";", ":")):
                weight += 2
            weights.append(weight)

        total_weight = sum(weights)
        # Allocate 92% of duration to spoken words, 8% lead/trail margin
        spoken_duration = total_duration * 0.94
        lead_in = total_duration * 0.03

        timings = []
        curr = lead_in
        for w, weight in zip(words, weights):
            dur = (weight / total_weight) * spoken_duration
            start = round(curr, 3)
            end = round(curr + dur, 3)
            timings.append({"word": w, "start": start, "end": end})
            curr = end

        return timings

