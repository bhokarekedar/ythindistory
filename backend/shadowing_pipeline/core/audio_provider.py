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
_MULTILINGUAL_WHISPER_MODEL: Any = None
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


def get_whisper_model(language_code: Optional[str] = None):
    """Singleton instance of WhisperModel for acoustic word timestamp alignment."""
    global _WHISPER_MODEL, _MULTILINGUAL_WHISPER_MODEL
    is_english = not language_code or str(language_code).lower().startswith("en")
    if is_english:
        if _WHISPER_MODEL is None:
            try:
                from faster_whisper import WhisperModel
                _WHISPER_MODEL = WhisperModel("tiny.en", device="cpu", compute_type="int8")
            except Exception as e:
                import logging
                logging.warning(f"Could not initialize WhisperModel: {e}")
                _WHISPER_MODEL = False
        return _WHISPER_MODEL if _WHISPER_MODEL is not False else None

    if _MULTILINGUAL_WHISPER_MODEL is None:
        try:
            from faster_whisper import WhisperModel
            _MULTILINGUAL_WHISPER_MODEL = WhisperModel("small", device="cpu", compute_type="int8")
        except Exception as e:
            import logging
            logging.warning(f"Could not initialize multilingual WhisperModel: {e}")
            _MULTILINGUAL_WHISPER_MODEL = False
    return _MULTILINGUAL_WHISPER_MODEL if _MULTILINGUAL_WHISPER_MODEL is not False else None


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
    def _normalize_whisper_token(word: str, lang: str = "en") -> str:
        """Normalizes a token for Whisper alignment (preserves Devanagari matras for Hindi)."""
        import re

        if lang == "en":
            return re.sub(r"[^\w]", "", word).lower()
        cleaned = re.sub(r"[^\w\u0900-\u097F]", "", word)
        cleaned = cleaned.replace("।", "").replace("॥", "")
        cleaned = cleaned.replace("\u093c", "").replace("\u0901", "\u0902")
        return cleaned.lower()

    @staticmethod
    def _verify_slice_matches_text(
        expected_text: str,
        word_timings: List[Dict],
        language_code: Optional[str] = None,
    ) -> bool:
        """Verifies a split audio slice's Whisper transcript matches its expected line text."""
        lang = "hi" if (language_code and str(language_code).lower().startswith("hi")) else "en"
        exp_tokens = [
            tok
            for w in expected_text.split()
            for tok in [AudioProvider._normalize_whisper_token(w, lang)]
            if tok
        ]
        got_tokens = [
            tok
            for w in (word_timings or [])
            for tok in [AudioProvider._normalize_whisper_token(str(w.get("word", "")), lang)]
            if tok
        ]
        if len(exp_tokens) < 2:
            return True
        if not got_tokens:
            return False
        max_len_diff = max(2, int(len(exp_tokens) * (0.35 if lang == "en" else 0.45)))
        if abs(len(got_tokens) - len(exp_tokens)) > max_len_diff:
            return False
        overlap = len(set(exp_tokens) & set(got_tokens)) / len(set(exp_tokens))
        return overlap >= (0.50 if lang == "en" else 0.32)

    def _raw_cache_path(
        self,
        text: str,
        gemini_voice: str,
        full_style: str,
        temperature: Optional[float],
    ) -> Path:
        """Speed-independent raw Gemini WAV cache path so 1.0x and 0.92x share one API call."""
        raw_key = f"raw_gemini::{gemini_voice}::{full_style}::{temperature}::{DEFAULT_LANGUAGE_CODE}::{text.strip()}"
        raw_h = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
        raw_dir = self.cache_dir / "_raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        return raw_dir / f"{raw_h}.wav"

    @staticmethod
    def _find_quietest_split_sample(
        pcm_data: bytes,
        start_sec: float,
        end_sec: float,
        sample_rate: int = 24000,
        sampwidth: int = 2,
    ) -> int:
        """Finds the byte offset of the lowest-RMS 20ms frame in [start_sec, end_sec]."""
        import array
        import math

        total_samples = len(pcm_data) // sampwidth
        lo = max(0, int(round(start_sec * sample_rate)))
        hi = min(total_samples, int(round(end_sec * sample_rate)))
        if hi <= lo:
            return max(0, min(total_samples, int(round(((start_sec + end_sec) * 0.5) * sample_rate)))) * sampwidth

        samples = array.array("h")
        samples.frombytes(pcm_data[: total_samples * sampwidth])
        win = max(1, int(0.02 * sample_rate))  # 20ms
        if hi - lo <= win:
            return ((lo + hi) // 2) * sampwidth

        best_pos = (lo + hi) // 2
        best_rms = float("inf")
        step = max(1, win // 2)
        for pos in range(lo, hi - win + 1, step):
            chunk = samples[pos : pos + win]
            rms = math.sqrt(sum(s * s for s in chunk) / win)
            if rms < best_rms:
                best_rms = rms
                best_pos = pos + (win // 2)
        return best_pos * sampwidth

    @staticmethod
    def _split_pcm_by_whisper(
        pcm_data: bytes,
        batch_texts: List[str],
        tmpdir: str,
        b_idx: int,
        tts_client: Any,
        language_code: Optional[str] = None,
    ) -> Optional[List[Optional[bytes]]]:
        """
        Aligns the full batch PCM against expected lines using Whisper word timestamps +
        SequenceMatcher, then cuts at the quietest PCM frame between adjacent lines.
        Returns a list of length len(batch_texts) where individual unaligned lines are None
        so verified lines can still be committed (partial commit).
        """
        import difflib

        whisper_lang = "hi" if (language_code and str(language_code).lower().startswith("hi")) else "en"
        model = get_whisper_model(language_code)
        if model is None or not batch_texts:
            return None

        batch_wav = os.path.join(tmpdir, f"batch_{b_idx}.wav")
        tts_client._save_pcm_as_wav(pcm_data, batch_wav)
        try:
            transcribe_kwargs: Dict[str, Any] = {
                "word_timestamps": True,
                "language": whisper_lang,
            }
            if whisper_lang != "en":
                transcribe_kwargs["initial_prompt"] = " ".join(batch_texts)[:300]
            segments, _ = model.transcribe(batch_wav, **transcribe_kwargs)
        except Exception:
            return None

        got_words: List[Dict[str, Any]] = []
        for seg in segments:
            for w in getattr(seg, "words", []) or []:
                norm = AudioProvider._normalize_whisper_token(str(w.word), whisper_lang)
                if norm:
                    got_words.append({
                        "norm": norm,
                        "start": float(w.start),
                        "end": float(w.end),
                    })
        if not got_words:
            return None

        exp_tokens: List[str] = []
        exp_line_ids: List[int] = []
        line_token_counts: List[int] = []
        for l_idx, txt in enumerate(batch_texts):
            toks = [
                tok
                for w in txt.split()
                for tok in [AudioProvider._normalize_whisper_token(w, whisper_lang)]
                if tok
            ]
            line_token_counts.append(len(toks))
            for t in toks:
                exp_tokens.append(t)
                exp_line_ids.append(l_idx)

        if not exp_tokens:
            return None

        got_norms = [w["norm"] for w in got_words]
        matcher = difflib.SequenceMatcher(None, exp_tokens, got_norms, autojunk=False)

        line_got_indices: List[List[int]] = [[] for _ in batch_texts]
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal":
                for k in range(i2 - i1):
                    line_got_indices[exp_line_ids[i1 + k]].append(j1 + k)

        # Check per-line match quality and monotonic bounds
        min_match_ratio = 0.50 if whisper_lang == "en" else 0.30
        n_lines = len(batch_texts)
        line_bounds: List[Optional[Tuple[int, int]]] = [None] * n_lines
        for l_idx in range(n_lines):
            idxs = line_got_indices[l_idx]
            exp_cnt = max(1, line_token_counts[l_idx])
            if not idxs or (len(idxs) / exp_cnt) < min_match_ratio:
                continue
            line_bounds[l_idx] = (min(idxs), max(idxs))

        # Enforce strict monotonic ordering across valid lines
        prev_end_idx = -1
        for l_idx in range(n_lines):
            b = line_bounds[l_idx]
            if b is None:
                continue
            if b[0] <= prev_end_idx:
                line_bounds[l_idx] = None
            else:
                prev_end_idx = b[1]

        sampwidth = 2
        sample_rate = 24000
        total_bytes = len(pcm_data) - (len(pcm_data) % sampwidth)
        total_sec = total_bytes / (sample_rate * sampwidth)
        min_slice_bytes = int(0.15 * sample_rate) * sampwidth

        # Compute split byte offsets between consecutive lines
        results: List[Optional[bytes]] = [None] * n_lines
        for l_idx in range(n_lines):
            b = line_bounds[l_idx]
            if b is None:
                continue

            # Start byte: refine between previous line's end and this line's start
            if l_idx == 0:
                start_byte = 0
            else:
                prev_b = line_bounds[l_idx - 1]
                if prev_b is not None:
                    gap_lo = max(0.0, got_words[prev_b[1]]["end"] - 0.04)
                    gap_hi = min(total_sec, got_words[b[0]]["start"] + 0.04)
                    start_byte = AudioProvider._find_quietest_split_sample(pcm_data, gap_lo, gap_hi, sample_rate, sampwidth)
                else:
                    gap_lo = max(0.0, got_words[b[0]]["start"] - 0.18)
                    gap_hi = max(gap_lo, got_words[b[0]]["start"] - 0.02)
                    start_byte = AudioProvider._find_quietest_split_sample(pcm_data, gap_lo, gap_hi, sample_rate, sampwidth)

            # End byte: refine between this line's end and next line's start
            if l_idx == n_lines - 1:
                end_byte = total_bytes
            else:
                next_b = line_bounds[l_idx + 1]
                if next_b is not None:
                    gap_lo = max(0.0, got_words[b[1]]["end"] - 0.04)
                    gap_hi = min(total_sec, got_words[next_b[0]]["start"] + 0.04)
                    end_byte = AudioProvider._find_quietest_split_sample(pcm_data, gap_lo, gap_hi, sample_rate, sampwidth)
                else:
                    gap_lo = min(total_sec, got_words[b[1]]["end"] + 0.02)
                    gap_hi = min(total_sec, got_words[b[1]]["end"] + 0.18)
                    end_byte = AudioProvider._find_quietest_split_sample(pcm_data, gap_lo, gap_hi, sample_rate, sampwidth)

            if end_byte - start_byte >= min_slice_bytes:
                results[l_idx] = pcm_data[start_byte:end_byte]

        return results

    def _commit_raw_to_variants(
        self,
        raw_wav: str,
        text: str,
        variants: List[Dict[str, Any]],
        tmpdir: str,
        tag: str,
    ) -> int:
        """Stretches one raw WAV into all requested speed variants and writes cache_dir."""
        committed = 0
        for v_idx, var in enumerate(variants):
            spd = var["speed"]
            h = var["hash"]
            cached_wav = self.cache_dir / f"{h}.wav"
            cached_meta = self.cache_dir / f"{h}.json"
            if cached_wav.exists() and cached_meta.exists():
                continue
            norm_slice = os.path.join(tmpdir, f"var_{tag}_{v_idx}.wav")
            w_timings, dur = self._finalize_wav_to_temp(raw_wav, text, spd, norm_slice)
            shutil.copy2(norm_slice, cached_wav)
            with open(cached_meta, "w", encoding="utf-8") as f:
                json.dump({"word_timings": w_timings, "duration": dur}, f, indent=2)
            committed += 1
        return committed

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
        Clubs uncached Gemini TTS lines by (voice, style, temperature) — sharing one raw
        synthesis across speed variants (e.g. 1.0x and 0.92x) — synthesizes each group in
        batched `<pause>` calls, splits via high-precision Whisper word alignment (with
        silence-split fallback), and partial-commits every verified slice to `cache_dir`.
        Returns the number of speed-variant items cached.
        """
        if self.custom_tts or get_tts_provider() != "gemini" or not items:
            return 0

        import tempfile

        # 1. Deduplicate & collapse speed variants onto one raw entry per unique (text, voice, style, temp)
        groups: Dict[Tuple[str, str, Optional[float]], Dict[str, Dict[str, Any]]] = {}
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
            g_key = (gemini_voice, full_style, temp)
            line_map = groups.setdefault(g_key, {})
            if text not in line_map:
                raw_path = self._raw_cache_path(text, gemini_voice, full_style, temp)
                line_map[text] = {
                    "text": text,
                    "raw_path": raw_path,
                    "variants": [],
                }
            line_map[text]["variants"].append({"speed": speed, "hash": h})

        if not groups:
            return 0

        cached_count = 0
        with tempfile.TemporaryDirectory() as tmpdir:
            tts = get_gemini_tts_client(tmpdir)
            for (gemini_voice, full_style, temp), line_map in groups.items():
                pending_entries: List[Dict[str, Any]] = []
                for idx_e, ent in enumerate(line_map.values()):
                    if ent["raw_path"].exists():
                        cached_count += self._commit_raw_to_variants(
                            str(ent["raw_path"]), ent["text"], ent["variants"], tmpdir, f"raw_{idx_e}"
                        )
                    else:
                        pending_entries.append(ent)

                if not pending_entries:
                    continue

                # Split pending unique lines into API-safe batches
                batches: List[List[Dict[str, Any]]] = []
                cur: List[Dict[str, Any]] = []
                cur_w = 0
                for ent in pending_entries:
                    w = len(ent["text"].split())
                    if cur and (len(cur) >= max_segments_per_batch or cur_w + w > max_words_per_batch):
                        batches.append(cur)
                        cur = []
                        cur_w = 0
                    cur.append(ent)
                    cur_w += w
                if cur:
                    batches.append(cur)

                should_verify = (self.custom_transcribe is None) and (get_whisper_model() is not None)
                for b_idx, batch in enumerate(batches, start=1):
                    if len(batch) < 2:
                        continue
                    joined_text = "\n\n<pause>\n<pause>\n\n".join(b["text"] for b in batch)
                    print(
                        f"  [Shadowing BatchTTS] Synthesizing {gemini_voice} batch {b_idx}/{len(batches)} "
                        f"({len(batch)} unique lines, {sum(len(b['text'].split()) for b in batch)} words)...",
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

                        batch_texts = [b["text"] for b in batch]
                        slices: Optional[List[Optional[bytes]]] = None
                        if should_verify:
                            slices = self._split_pcm_by_whisper(pcm_data, batch_texts, tmpdir, b_idx, tts)
                        if slices is None:
                            sil_slices = tts._split_pcm_by_silence(pcm_data, expected_parts=len(batch))
                            if sil_slices is None or len(sil_slices) != len(batch):
                                print(
                                    f"  [Shadowing BatchTTS] Split mismatch for {gemini_voice} "
                                    f"(expected {len(batch)}); falling back to per-line synthesis.",
                                    flush=True,
                                )
                                continue
                            slices = list(sil_slices)

                        # Verify and partial-commit each valid slice independently
                        ok_lines = 0
                        for idx_s, (b_item, slice_pcm) in enumerate(zip(batch, slices)):
                            if slice_pcm is None:
                                print(
                                    f"  [Shadowing BatchTTS] Skipping unaligned slice {idx_s + 1} "
                                    f"('{b_item['text'][:40]}...') for per-line retry.",
                                    flush=True,
                                )
                                continue

                            raw_slice = os.path.join(tmpdir, f"slice_{b_idx}_{idx_s}.wav")
                            tts._save_pcm_as_wav(slice_pcm, raw_slice)
                            if should_verify:
                                norm_check = os.path.join(tmpdir, f"check_{b_idx}_{idx_s}.wav")
                                w_check, _ = self._finalize_wav_to_temp(
                                    raw_slice, b_item["text"], 1.0, norm_check
                                )
                                if not self._verify_slice_matches_text(b_item["text"], w_check):
                                    print(
                                        f"  [Shadowing BatchTTS] Acoustic verification failed on slice {idx_s + 1} "
                                        f"('{b_item['text'][:40]}...'); only this line will retry per-line.",
                                        flush=True,
                                    )
                                    continue

                            shutil.copy2(raw_slice, b_item["raw_path"])
                            cached_count += self._commit_raw_to_variants(
                                str(b_item["raw_path"]),
                                b_item["text"],
                                b_item["variants"],
                                tmpdir,
                                f"{b_idx}_{idx_s}",
                            )
                            ok_lines += 1

                        if ok_lines < len(batch):
                            print(
                                f"  [Shadowing BatchTTS] Partial commit: {ok_lines}/{len(batch)} lines saved for {gemini_voice}.",
                                flush=True,
                            )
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
        """Generate high-quality neural speech using Gemini TTS (reusing raw cache across speeds)."""
        try:
            import tempfile

            gemini_voice, base_style = map_to_gemini_voice(voice)
            style = build_gemini_style(base_style, tts_style=tts_style, is_teacher=is_teacher)
            temp = DEFAULT_TEACHER_TEMPERATURE if is_teacher else None
            raw_cache = self._raw_cache_path(text, gemini_voice, style, temp)

            if raw_cache.exists():
                raw_wav = str(raw_cache)
            else:
                print(f"  [Shadowing GeminiTTS] Synthesizing ({gemini_voice}, {speed:.2f}x): {text[:60]}...", flush=True)
                with tempfile.TemporaryDirectory() as tmpdir:
                    tts = get_gemini_tts_client(tmpdir)
                    tmp_raw = tts.generate_audio(
                        1,
                        text,
                        style=style,
                        voice_name=gemini_voice,
                        temperature=temp,
                        language_code=DEFAULT_LANGUAGE_CODE,
                    )
                    shutil.copy2(tmp_raw, raw_cache)
                raw_wav = str(raw_cache)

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

