import array
import base64
import hashlib
import io
import json
import math
import os
import re
import shutil
import time
import wave
from typing import Any, Dict, List, Optional, Tuple, Union
from google import genai
from google.genai import types

# ─────────────────────────────────────────────────────────────────────────────
# Gemini TTS output spec
# Standard format expected by downstream pipeline (FFmpeg, subtitles, sync):
# 24 kHz, 16-bit signed little-endian PCM, mono WAV
# ─────────────────────────────────────────────────────────────────────────────
GEMINI_TTS_RATE = 24000
GEMINI_TTS_CHANNELS = 1
GEMINI_TTS_SAMPWIDTH = 2   # 16-bit = 2 bytes/sample

DEFAULT_PRIMARY_MODEL = "gemini-3.8-flash-tts"
DEFAULT_FALLBACK_MODEL = "gemini-3.8-flash-lite-tts"
DEFAULT_VOICE_NAME = "Charon"
DEFAULT_STYLE = (
    "Low, tense, chilling psychological thriller documentary narration. "
    "Measured pace, serious and grounded tone, subtle pauses before twists, "
    "never overly theatrical."
)
DEFAULT_REQUEST_DELAY_SECONDS = 21.0  # ~3 RPM per key -> ~9 RPM across 3 keys
DEFAULT_MAX_WORDS_PER_CHUNK = 550
DEFAULT_TEACHER_VOICE = "Despina"  # Switchable single constant (e.g. "Despina", "Sulafat", "Erinome")
DEFAULT_SPEAKER_A_VOICE = "Sulafat"
DEFAULT_SPEAKER_B_VOICE = "Iapetus"
DEFAULT_TEACHER_TEMPERATURE = 0.35
DEFAULT_LANGUAGE_CODE = "en-US"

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

DEFAULT_VOICE_PROFILES: Dict[str, Dict[str, str]] = {
    "teacher": {
        "voice": DEFAULT_TEACHER_VOICE,
        "style": "Warm, clear, encouraging English teacher. Crisp articulation, moderate pace.",
    },
    "male": {
        "voice": DEFAULT_SPEAKER_B_VOICE,
        "style": "Natural, friendly everyday conversational American English.",
    },
    "female": {
        "voice": DEFAULT_SPEAKER_A_VOICE,
        "style": "Natural, breezy everyday conversational American English.",
    },
}

INTENSITY_PROFILE: Dict[int, Dict[str, Any]] = {
    1: {  # Calm setup / exposition
        "tts_temp": 0.45,
        "tts_style": "Engaging cinematic narrator, crisp steady pace, calm authority, clear projection",
        "post_pause_sec": 0.35,
        "max_shot_sec": 5.5,
        "zoom_end": 1.03,
    },
    2: {  # Building mystery / clues
        "tts_temp": 0.50,
        "tts_style": "Suspenseful deliberate storytelling, measured pacing, clear studio projection",
        "post_pause_sec": 0.45,
        "max_shot_sec": 4.8,
        "zoom_end": 1.05,
    },
    3: {  # Escalation / uneasy turn
        "tts_temp": 0.55,
        "tts_style": "Tense thriller narrator, focused urgency, crisp articulation, steady volume",
        "post_pause_sec": 0.30,
        "max_shot_sec": 4.0,
        "zoom_end": 1.06,
    },
    4: {  # Major reveal / act shift
        "tts_temp": 0.62,
        "tts_style": "Gripping thriller storyteller, sharp dramatic emphasis, controlled urgency, full clear voice",
        "post_pause_sec": 0.60,
        "max_shot_sec": 3.2,
        "zoom_end": 1.08,
    },
    5: {  # Climax / final twist
        "tts_temp": 0.68,
        "tts_style": "Intense dramatic reveal, heightened stakes, punchy pacing, full clear projection",
        "post_pause_sec": 0.70,
        "max_shot_sec": 2.6,
        "zoom_end": 1.09,
    },
}

ROLE_ALIASES: Dict[str, str] = {
    "teacher": "teacher",
    "narrator": "teacher",
    "male": "male",
    "speaker_b": "male",
    "man": "male",
    "female": "female",
    "speaker_a": "female",
    "woman": "female",
}


class GeminiTTS:
    """
    Text-to-Speech using the Google GenAI SDK (`google-genai`).

    Reads API keys in priority order: `GEMINI_STUDIO_KEY_NEW`, then
    `GEMINI_STUDIO_KEY_TWO_NEW`, then `GEMINI_STUDIO_KEY_THREE_NEW`, then
    `GEMINI_STUDIO_KEY_FOUR_NEW`
    (falling back to `GEMINI_STUDIO_KEY` only if none of those are set).
    Primary model: `gemini-3.8-flash-tts`, with automatic fallback to
    `gemini-3.8-flash-lite-tts` on HTTP 429 / quota exhaustion.
    Output: 24 kHz mono 16-bit PCM WAV.
    """

    def __init__(
        self,
        output_dir: str = "temp/segments",
        voice_name: Optional[str] = None,
        model: Optional[str] = None,
        fallback_model: Optional[str] = None,
        style: Optional[str] = None,
        voice_profiles: Optional[Dict[str, Dict[str, str]]] = None,
        request_delay_seconds: Optional[float] = None,
        max_words_per_chunk: int = DEFAULT_MAX_WORDS_PER_CHUNK,
        language_code: Optional[str] = None,
        cache_dir: Optional[str] = None,
    ):
        self.output_dir = output_dir
        self.voice_name = voice_name or os.environ.get("GEMINI_TTS_VOICE") or DEFAULT_VOICE_NAME
        self.model = model or os.environ.get("GEMINI_TTS_MODEL") or DEFAULT_PRIMARY_MODEL
        self.fallback_model = (
            fallback_model
            if fallback_model is not None
            else (os.environ.get("GEMINI_TTS_FALLBACK_MODEL") or DEFAULT_FALLBACK_MODEL)
        )
        self.style = style or os.environ.get("GEMINI_TTS_STYLE") or DEFAULT_STYLE
        self.language_code = language_code or DEFAULT_LANGUAGE_CODE

        profiles: Dict[str, Dict[str, str]] = {
            k: dict(v) for k, v in DEFAULT_VOICE_PROFILES.items()
        }
        env_profiles_raw = (os.environ.get("GEMINI_TTS_VOICE_PROFILES") or "").strip()
        if env_profiles_raw:
            try:
                parsed = json.loads(env_profiles_raw)
                if isinstance(parsed, dict):
                    for role_k, role_v in parsed.items():
                        if isinstance(role_v, dict):
                            profiles[role_k.lower().strip()] = role_v
            except Exception:
                pass
        if voice_profiles:
            for role_k, role_v in voice_profiles.items():
                if isinstance(role_v, dict):
                    profiles[role_k.lower().strip()] = dict(role_v)
        self.voice_profiles = profiles
        if request_delay_seconds is not None:
            self.request_delay_seconds = float(request_delay_seconds)
        else:
            self.request_delay_seconds = float(
                os.environ.get("GEMINI_TTS_DELAY_SECONDS", DEFAULT_REQUEST_DELAY_SECONDS)
            )
        self.max_words_per_chunk = max_words_per_chunk

        key_pool: List[Tuple[str, str]] = []
        seen_keys = set()
        for env_name in (
            "GEMINI_STUDIO_KEY_NEW",
            "GEMINI_STUDIO_KEY_TWO_NEW",
            "GEMINI_STUDIO_KEY_THREE_NEW",
            "GEMINI_STUDIO_KEY_FOUR_NEW",
        ):
            val = (os.environ.get(env_name) or "").strip()
            if val and val not in seen_keys:
                key_pool.append((env_name, val))
                seen_keys.add(val)

        if not key_pool:
            legacy_val = (os.environ.get("GEMINI_STUDIO_KEY") or "").strip()
            if legacy_val:
                key_pool.append(("GEMINI_STUDIO_KEY", legacy_val))

        if not key_pool:
            raise ValueError(
                "GEMINI_STUDIO_KEY_NEW (or TWO/THREE) is missing from environment."
            )

        self.api_keys: List[Tuple[str, str]] = key_pool
        self._clients: List[genai.Client] = [genai.Client(api_key=k) for _, k in self.api_keys]
        self._active_key_index: int = 0
        self._tier_index: int = 0
        self._rr_cursor: int = 0
        self._exhausted_pairs: set = set()
        self.client: genai.Client = self._clients[0]
        self._last_request_times: Dict[int, float] = {}
        self._cache_dir = cache_dir or os.path.join(self.output_dir, ".tts_cache")
        os.makedirs(self.output_dir, exist_ok=True)
        os.makedirs(self._cache_dir, exist_ok=True)

    def normalize_role(self, role: Optional[str]) -> Optional[str]:
        if not role:
            return None
        r = role.lower().strip()
        if r in self.voice_profiles:
            return r
        return ROLE_ALIASES.get(r)

    def resolve_role(
        self,
        role: Optional[str] = None,
        override_voice: Optional[str] = None,
        override_style: Optional[str] = None,
    ) -> Tuple[str, str]:
        """Resolves (voice_name, style) for a speaker role or falls back to default single-voice."""
        norm = self.normalize_role(role)
        if norm and norm in self.voice_profiles:
            prof = self.voice_profiles[norm]
            v = override_voice or prof.get("voice") or self.voice_name
            s = (override_style or prof.get("style") or self.style).strip()
            return v, s
        return override_voice or self.voice_name, (override_style or self.style).strip()

    def _compute_cache_hash(
        self,
        text: str,
        style: str,
        model_name: Optional[str] = None,
        voice_name: Optional[str] = None,
        speaker_map: Optional[Dict[str, Dict[str, str]]] = None,
        temperature: Optional[float] = None,
        language_code: str = DEFAULT_LANGUAGE_CODE,
    ) -> str:
        """Computes SHA-256 cache key over (text, voice/speaker_map, style, model_name, temperature, language_code)."""
        payload = json.dumps(
            {
                "text": text,
                "voice_name": voice_name or self.voice_name,
                "speaker_map": speaker_map,
                "style": style,
                "model_name": model_name or self.model,
                "temperature": temperature,
                "language_code": language_code,
            },
            sort_keys=True,
            ensure_ascii=False,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _get_cached_wav(self, cache_hash: str) -> Optional[str]:
        cached_path = os.path.join(self._cache_dir, f"{cache_hash}.wav")
        if os.path.exists(cached_path):
            return cached_path
        return None

    def _store_cached_wav(self, cache_hash: str, wav_path: str):
        cached_path = os.path.join(self._cache_dir, f"{cache_hash}.wav")
        if os.path.abspath(wav_path) != os.path.abspath(cached_path):
            shutil.copy2(wav_path, cached_path)

    def _clean_text(self, text: str) -> str:
        """
        Light cleanup — preserves natural punctuation and optional inline vocal
        tags like `<pause>` or `<sigh>` while collapsing excess whitespace.
        """
        text = re.sub(r"\s+", " ", text).strip()
        # Keep Devanagari, Latin alphanum, spaces, punctuation, brackets [], and vocal tags <>
        text = re.sub(r"[^\w\s\u0900-\u097F.,!?'\"\-\[\]<>]", " ", text)
        text = re.sub(r"\s+", " ", text).strip()
        return text

    def _chunk_text(self, text: str) -> List[str]:
        """
        Splits long scripts into ~550-word (~4-minute) chunks on sentence
        boundaries to stay safely within Gemini TTS free-tier limits.
        """
        words = text.split()
        if len(words) <= self.max_words_per_chunk:
            return [text]

        sentences = re.split(r"(?<=[.!?।])\s+", text)
        chunks: List[str] = []
        current_words: List[str] = []

        for sentence in sentences:
            sentence_words = sentence.split()
            if not sentence_words:
                continue
            if len(current_words) + len(sentence_words) <= self.max_words_per_chunk:
                current_words.extend(sentence_words)
            else:
                if current_words:
                    chunks.append(" ".join(current_words))
                    current_words = []
                while len(sentence_words) > self.max_words_per_chunk:
                    chunks.append(" ".join(sentence_words[: self.max_words_per_chunk]))
                    sentence_words = sentence_words[self.max_words_per_chunk :]
                current_words.extend(sentence_words)

        if current_words:
            chunks.append(" ".join(current_words))

        return chunks

    def _save_pcm_as_wav(
        self,
        pcm_data: bytes,
        path: str,
        rate: int = GEMINI_TTS_RATE,
        channels: int = GEMINI_TTS_CHANNELS,
        sampwidth: int = GEMINI_TTS_SAMPWIDTH,
    ):
        """Wraps raw PCM bytes in a standard WAV header and saves to disk."""
        with wave.open(path, "wb") as wf:
            wf.setnchannels(channels)
            wf.setsampwidth(sampwidth)
            wf.setframerate(rate)
            wf.writeframes(pcm_data)

    def _wait_for_rate_limit(self, key_index: int):
        """Enforces configurable delay between consecutive Gemini TTS requests per API key."""
        last_req = self._last_request_times.get(key_index)
        if last_req is not None and self.request_delay_seconds > 0:
            elapsed = time.monotonic() - last_req
            remaining = self.request_delay_seconds - elapsed
            if remaining > 0:
                key_label = self.api_keys[key_index][0]
                print(
                    f"  [GeminiTTS] Rate-limit pacing ({key_label}): "
                    f"waiting {remaining:.1f}s before next request..."
                )
                time.sleep(remaining)

    def _is_rate_limit_error(self, err: Exception) -> bool:
        msg = str(err).upper()
        return "429" in msg or "RESOURCE_EXHAUSTED" in msg or ("RATE" in msg and "LIMIT" in msg)

    def _extract_audio_from_response(self, response) -> Tuple[bytes, str]:
        """Extracts audio bytes and mime_type from either Interactions API or GenAI response."""
        # 1. Interactions API (`resp.output_audio`)
        output_audio = getattr(response, "output_audio", None)
        if output_audio is not None:
            raw_data = (
                output_audio.get("data")
                if isinstance(output_audio, dict)
                else getattr(output_audio, "data", None)
            )
            mime_type = (
                output_audio.get("mime_type")
                if isinstance(output_audio, dict)
                else getattr(output_audio, "mime_type", None)
            ) or ""
            if raw_data:
                if isinstance(raw_data, str):
                    audio_bytes = base64.b64decode(raw_data)
                else:
                    audio_bytes = bytes(raw_data)
                if not mime_type and audio_bytes[:4] == b"RIFF":
                    mime_type = "audio/wav"
                return audio_bytes, mime_type.lower()

        # 2. Standard generate_content response (`candidates[0].content.parts`)
        for candidate in getattr(response, "candidates", []) or []:
            content = getattr(candidate, "content", None)
            for part in getattr(content, "parts", []) or []:
                inline_data = getattr(part, "inline_data", None)
                if inline_data and getattr(inline_data, "data", None):
                    mime_type = (getattr(inline_data, "mime_type", None) or "").lower()
                    return inline_data.data, mime_type
        raise RuntimeError("Gemini TTS response did not contain audio data.")

    def _build_interactions_generation_config(
        self,
        style: str,
        voice_name: Optional[str] = None,
        speaker_voices: Optional[Dict[str, str]] = None,
    ) -> Dict[str, object]:
        """Builds Interactions API generation_config with separated `speech_metadata.style`."""
        if speaker_voices:
            speech_config: Dict[str, object] = {
                "multi_speaker_voice_config": {
                    "speaker_voice_configs": [
                        {
                            "speaker": spk_name,
                            "voice_config": {
                                "prebuilt_voice_config": {"voice_name": v_name}
                            },
                        }
                        for spk_name, v_name in speaker_voices.items()
                    ]
                }
            }
        else:
            speech_config = {
                "voice_config": {
                    "prebuilt_voice_config": {
                        "voice_name": voice_name or self.voice_name
                    }
                }
            }

        return {
            "speech_config": speech_config,
            "speech_metadata": {"style": style},
        }

    def _build_generate_config(
        self,
        style: str,
        voice_name: Optional[str] = None,
        speaker_voices: Optional[Dict[str, str]] = None,
        temperature: Optional[float] = None,
        language_code: str = DEFAULT_LANGUAGE_CODE,
    ) -> types.GenerateContentConfig:
        """
        Builds GenerateContentConfig for Gemini TTS.
        Supports both single-speaker (`voice_name`) and 2-speaker (`speaker_voices`),
        with optional `temperature` (e.g. 0.35 for teacher narration) and `language_code`.
        """
        if speaker_voices:
            speaker_configs = [
                types.SpeakerVoiceConfig(
                    speaker=spk_name,
                    voice_config=types.VoiceConfig(
                        prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=v_name)
                    ),
                )
                for spk_name, v_name in speaker_voices.items()
            ]
            speech_cfg = types.SpeechConfig(
                language_code=language_code,
                multi_speaker_voice_config=types.MultiSpeakerVoiceConfig(
                    speaker_voice_configs=speaker_configs
                ),
            )
        else:
            speech_cfg = types.SpeechConfig(
                language_code=language_code,
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(
                        voice_name=voice_name or self.voice_name
                    )
                ),
            )

        cfg_kwargs: Dict[str, object] = {
            "response_modalities": ["AUDIO"],
            "speech_config": speech_cfg,
        }
        if temperature is not None:
            cfg_kwargs["temperature"] = float(temperature)
        return types.GenerateContentConfig(**cfg_kwargs)

    def _synthesize_chunk(
        self,
        text: str,
        style: Optional[str] = None,
        voice_name: Optional[str] = None,
        speaker_voices: Optional[Dict[str, str]] = None,
        temperature: Optional[float] = None,
        language_code: str = DEFAULT_LANGUAGE_CODE,
    ) -> Tuple[bytes, str]:
        """
        Calls Gemini TTS for a single chunk using round-robin across all API keys
        (3 keys x 3 RPM = ~9 RPM) and tiered fallback:
          1. Primary model (`gemini-3.8-flash-tts`) round-robin across all keys
          2. Fallback model (`gemini-3.8-flash-lite-tts`) round-robin across all keys

        `text` is sent strictly as the verbatim narration script.
        """
        effective_style = (style or self.style).strip()
        if str(language_code).lower().startswith("en") and "never whisper" not in effective_style.lower():
            effective_style = f"{TEACHER_TTS_GUARD} {effective_style}".strip()
        config = self._build_generate_config(
            effective_style,
            voice_name=voice_name,
            speaker_voices=speaker_voices,
            temperature=temperature,
            language_code=language_code,
        )

        models_to_try = [self.model]
        if self.fallback_model and self.fallback_model != self.model:
            models_to_try.append(self.fallback_model)

        last_error: Optional[Exception] = None
        max_retries = 4
        num_keys = len(self._clients)

        def _invoke_tts(client_obj: genai.Client, model_id: str):
            # Use standard generate_content with speech_config so prebuilt voice_name
            # is strictly honored (interactions.create ignores speech_config voice_name).
            return client_obj.models.generate_content(
                model=model_id,
                contents=text,
                config=config,
            )

        for tier_idx in range(self._tier_index, len(models_to_try)):
            active_model = models_to_try[tier_idx]
            has_next_tier = tier_idx < len(models_to_try) - 1

            for _ in range(num_keys):
                key_idx = self._rr_cursor % num_keys
                self._rr_cursor = (self._rr_cursor + 1) % num_keys
                if (active_model, key_idx) in self._exhausted_pairs:
                    continue

                key_label = self.api_keys[key_idx][0]
                client = self._clients[key_idx]

                for attempt in range(max_retries):
                    self._wait_for_rate_limit(key_idx)
                    self._last_request_times[key_idx] = time.monotonic()

                    try:
                        response = _invoke_tts(client, active_model)
                        self._tier_index = tier_idx
                        self._active_key_index = key_idx
                        self.client = client
                        return self._extract_audio_from_response(response)
                    except Exception as e:
                        last_error = e
                        if self._is_rate_limit_error(e):
                            self._exhausted_pairs.add((active_model, key_idx))
                            print(
                                f"  [GeminiTTS] Rate-limited (429) on {active_model} ({key_label}). "
                                f"Trying next available key/tier..."
                            )
                            break
                        else:
                            if attempt == max_retries - 1:
                                raise e
                            wait_time = min(5 * (2 ** attempt), 30)
                            print(f"  [TTS Error] {e}. Retrying in {wait_time}s ({attempt + 1}/{max_retries})...")
                            time.sleep(wait_time)

            if not has_next_tier:
                for retry_round in range(max_retries):
                    wait_time = min(60 * (retry_round + 1), 180)
                    print(
                        f"  [TTS Rate Limit] All keys hit 429 on {active_model}. "
                        f"Pausing {wait_time}s before retrying..."
                    )
                    time.sleep(wait_time)
                    for k in range(num_keys):
                        self._exhausted_pairs.discard((active_model, k))
                    for k in range(num_keys):
                        client = self._clients[k]
                        self._last_request_times[k] = time.monotonic()
                        try:
                            response = _invoke_tts(client, active_model)
                            self._tier_index = tier_idx
                            self._active_key_index = k
                            self.client = client
                            return self._extract_audio_from_response(response)
                        except Exception as e:
                            last_error = e
                            if not self._is_rate_limit_error(e):
                                raise e
                if last_error:
                    raise last_error

        if last_error:
            raise last_error
        raise RuntimeError("Gemini TTS synthesis failed unexpectedly.")

    def generate_audio(
        self,
        segment_id: int,
        text: str,
        style: Optional[str] = None,
        role: Optional[str] = None,
        voice_name: Optional[str] = None,
        temperature: Optional[float] = None,
        language_code: Optional[str] = None,
    ) -> str:
        """
        Generates TTS audio for one segment using Gemini TTS.
        Returns the path to the saved 24 kHz 16-bit mono WAV file.
        """
        output_path = os.path.join(self.output_dir, f"{segment_id:04d}.wav")
        text = self._clean_text(text)
        norm_role = self.normalize_role(role)
        effective_voice, effective_style = self.resolve_role(
            norm_role, override_voice=voice_name, override_style=style
        )
        effective_temp = (
            DEFAULT_TEACHER_TEMPERATURE
            if (temperature is None and norm_role == "teacher")
            else temperature
        )
        effective_lang = language_code or self.language_code

        if not text.strip():
            print(f"  [GeminiTTS] Warning: Empty text for segment {segment_id}. Padding with silence.")
            pcm_data = b"\x00" * (int(GEMINI_TTS_RATE * 0.1) * GEMINI_TTS_CHANNELS * GEMINI_TTS_SAMPWIDTH)
            self._save_pcm_as_wav(pcm_data, output_path)
            return output_path

        cache_hash = self._compute_cache_hash(
            text,
            effective_style,
            self.model,
            voice_name=effective_voice,
            temperature=effective_temp,
            language_code=effective_lang,
        )
        cached_wav = self._get_cached_wav(cache_hash)
        if cached_wav:
            shutil.copy2(cached_wav, output_path)
            return output_path

        chunks = self._chunk_text(text)

        if len(chunks) == 1:
            audio_bytes, mime_type = self._synthesize_chunk(
                chunks[0],
                style=effective_style,
                voice_name=effective_voice,
                temperature=effective_temp,
                language_code=effective_lang,
            )
            if "wav" in mime_type:
                with open(output_path, "wb") as f:
                    f.write(audio_bytes)
            else:
                self._save_pcm_as_wav(audio_bytes, output_path)
            self._store_cached_wav(cache_hash, output_path)
            return output_path

        combined_pcm = bytearray()
        for idx, chunk in enumerate(chunks):
            print(f"  [GeminiTTS] Synthesizing chunk {idx + 1}/{len(chunks)} for segment {segment_id}...")
            audio_bytes, mime_type = self._synthesize_chunk(
                chunk,
                style=effective_style,
                voice_name=effective_voice,
                temperature=effective_temp,
                language_code=effective_lang,
            )
            combined_pcm.extend(self._to_pcm_bytes(audio_bytes, mime_type))

        self._save_pcm_as_wav(bytes(combined_pcm), output_path)
        self._store_cached_wav(cache_hash, output_path)
        return output_path

    def _to_pcm_bytes(self, audio_bytes: bytes, mime_type: str) -> bytes:
        """Converts WAV or raw PCM response bytes into raw 24 kHz 16-bit mono PCM."""
        if "wav" in mime_type:
            with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
                return wf.readframes(wf.getnframes())
        return audio_bytes

    def _split_pcm_by_silence(
        self,
        pcm_data: bytes,
        expected_parts: int,
        silence_thresh: float = 300.0,
        min_silence_ms: int = 300,
        expected_word_counts: Optional[List[int]] = None,
    ) -> Optional[List[bytes]]:
        """
        Splits raw 24 kHz 16-bit mono PCM into `expected_parts` slices at silent
        pauses. When `expected_word_counts` is provided, uses dynamic programming
        to pick pauses matching expected segment durations so internal sentence
        pauses never mis-split or merge segments. Returns None if no valid split
        exists so caller can safely fall back.
        """
        if expected_parts <= 1:
            return [pcm_data]

        samples = array.array("h")
        samples.frombytes(pcm_data[: len(pcm_data) - (len(pcm_data) % 2)])
        total_samples = len(samples)
        if total_samples < int(0.5 * GEMINI_TTS_RATE):
            return None

        win = int(0.02 * GEMINI_TTS_RATE)  # 20ms = 480 samples
        min_silence_samples = int((min_silence_ms / 1000.0) * GEMINI_TTS_RATE)
        edge_margin = int(0.2 * GEMINI_TTS_RATE)

        silences: List[Tuple[int, int, int]] = []
        in_silence = False
        sil_start = 0

        for start in range(0, total_samples - win + 1, win):
            chunk = samples[start : start + win]
            rms = math.sqrt(sum(s * s for s in chunk) / win)
            if rms < silence_thresh:
                if not in_silence:
                    in_silence = True
                    sil_start = start
            else:
                if in_silence:
                    sil_end = start
                    dur = sil_end - sil_start
                    if (
                        dur >= min_silence_samples
                        and sil_start > edge_margin
                        and sil_end < (total_samples - edge_margin)
                    ):
                        silences.append((sil_start, sil_end, dur))
                    in_silence = False

        if len(silences) < expected_parts - 1:
            return None

        min_slice_samples = int(0.15 * GEMINI_TTS_RATE)
        min_slice_bytes = min_slice_samples * GEMINI_TTS_SAMPWIDTH

        if expected_word_counts and len(expected_word_counts) == expected_parts:
            weights = [max(1, int(w)) for w in expected_word_counts]
            total_w = float(sum(weights))
            exp_samples = [total_samples * (w / total_w) for w in weights]
            exp_cum: List[float] = []
            acc = 0.0
            for w in weights[:-1]:
                acc += total_samples * (w / total_w)
                exp_cum.append(acc)

            mids = [(((s + e) // 2), d / GEMINI_TTS_RATE) for s, e, d in silences]
            num_bounds = expected_parts - 1
            num_sil = len(mids)

            # dp[k][j] = (best_score, prev_j)
            dp: List[List[Optional[Tuple[float, int]]]] = [
                [None] * num_sil for _ in range(num_bounds)
            ]

            for j in range(num_sil):
                pos, dur_sec = mids[j]
                seg_len = pos
                if seg_len < min_slice_samples:
                    continue
                if seg_len < 0.45 * exp_samples[0] or seg_len > 1.85 * exp_samples[0]:
                    continue
                if num_bounds == 1:
                    tail_len = total_samples - pos
                    if tail_len < min_slice_samples:
                        continue
                    if tail_len < 0.45 * exp_samples[-1] or tail_len > 1.85 * exp_samples[-1]:
                        continue
                pos_err = abs(pos - exp_cum[0]) / GEMINI_TTS_RATE
                dp[0][j] = (dur_sec - 0.15 * pos_err, -1)

            for k in range(1, num_bounds):
                is_last = (k == num_bounds - 1)
                for j in range(k, num_sil):
                    pos, dur_sec = mids[j]
                    if is_last:
                        tail_len = total_samples - pos
                        if tail_len < min_slice_samples:
                            continue
                        if tail_len < 0.45 * exp_samples[-1] or tail_len > 1.85 * exp_samples[-1]:
                            continue
                    pos_err = abs(pos - exp_cum[k]) / GEMINI_TTS_RATE
                    best_prev: Optional[Tuple[float, int]] = None
                    for pj in range(k - 1, j):
                        prev_state = dp[k - 1][pj]
                        if prev_state is None:
                            continue
                        seg_len = pos - mids[pj][0]
                        if seg_len < min_slice_samples:
                            continue
                        if seg_len < 0.45 * exp_samples[k] or seg_len > 1.85 * exp_samples[k]:
                            continue
                        cand = prev_state[0] + dur_sec - 0.15 * pos_err
                        if best_prev is None or cand > best_prev[0]:
                            best_prev = (cand, pj)
                    dp[k][j] = best_prev

            best_end_j = -1
            best_end_score = float("-inf")
            for j in range(num_bounds - 1, num_sil):
                st = dp[num_bounds - 1][j]
                if st is not None and st[0] > best_end_score:
                    best_end_score = st[0]
                    best_end_j = j

            if best_end_j == -1:
                return None

            chosen_indices = [0] * num_bounds
            cur_j = best_end_j
            for k in range(num_bounds - 1, -1, -1):
                chosen_indices[k] = cur_j
                cur_j = dp[k][cur_j][1]  # type: ignore[index]

            split_points = [mids[idx][0] * GEMINI_TTS_SAMPWIDTH for idx in chosen_indices]
        else:
            longest = sorted(silences, key=lambda x: x[2], reverse=True)[: expected_parts - 1]
            longest.sort(key=lambda x: x[0])
            split_points = [((s + e) // 2) * GEMINI_TTS_SAMPWIDTH for s, e, _ in longest]

        slices: List[bytes] = []
        prev = 0

        for sp in split_points:
            part = pcm_data[prev:sp]
            if len(part) < min_slice_bytes:
                return None
            slices.append(part)
            prev = sp

        last_part = pcm_data[prev:]
        if len(last_part) < min_slice_bytes:
            return None
        slices.append(last_part)
        return slices

    @staticmethod
    def _verify_batch_slices(
        batch_texts: List[str],
        slices: List[bytes],
        language_code: Optional[str] = None,
    ) -> bool:
        """Acoustically verifies split PCM slices match expected English segment texts via faster-whisper."""
        if not language_code or not str(language_code).lower().startswith("en"):
            return True
        try:
            from shadowing_pipeline.core.audio_provider import AudioProvider, get_whisper_model
            import tempfile
        except Exception:
            return True

        model = get_whisper_model()
        if model is None:
            return True

        with tempfile.TemporaryDirectory() as td:
            for idx_s, (expected_text, slice_pcm) in enumerate(zip(batch_texts, slices)):
                tmp_wav = os.path.join(td, f"verify_{idx_s}.wav")
                with wave.open(tmp_wav, "wb") as wf:
                    wf.setnchannels(GEMINI_TTS_CHANNELS)
                    wf.setsampwidth(GEMINI_TTS_SAMPWIDTH)
                    wf.setframerate(GEMINI_TTS_RATE)
                    wf.writeframes(slice_pcm)
                try:
                    segs, _ = model.transcribe(tmp_wav, word_timestamps=True, language="en")
                    words = [
                        {"word": w.word.strip()}
                        for seg in segs
                        for w in seg.words
                        if w.word.strip()
                    ]
                except Exception:
                    return True
                if not AudioProvider._verify_slice_matches_text(expected_text, words):
                    print(
                        f"  [GeminiTTS] Acoustic verification failed on slice {idx_s + 1} "
                        f"('{expected_text[:40]}...'); falling back to per-segment synthesis."
                    )
                    return False
        return True

    def generate_batch_audio(
        self,
        items: List[
            Union[
                Tuple[int, str],
                Tuple[int, str, Optional[str]],
                Tuple[int, str, Optional[str], Optional[str]],
            ]
        ],
        max_segments_per_batch: int = 12,
        max_words_per_batch: int = 500,
    ) -> Dict[int, str]:
        """
        Smart batching & routing for single-voice and multi-voice (3-speaker) scripts:
          - `teacher` (or single-voice) segments are batched together by (voice, style).
          - Consecutive `male` + `female` dialogue turns (2-speaker limit) are routed
            through Gemini 2-speaker multi-speaker mode in 1 API call and split by
            silence into per-line `{segment_id:04d}.wav` files.
        """
        results: Dict[int, str] = {}
        # Each pending entry: (seg_id, cleaned_text, norm_role, voice_name, style)
        pending: List[Tuple[int, str, Optional[str], str, str]] = []

        for item in items:
            seg_id = item[0]
            raw_text = item[1]
            raw_style = item[2] if len(item) > 2 else None
            raw_role = item[3] if len(item) > 3 else None

            norm_role = self.normalize_role(raw_role)
            seg_voice, seg_style = self.resolve_role(norm_role, override_style=raw_style)
            out_path = os.path.join(self.output_dir, f"{seg_id:04d}.wav")
            if os.path.exists(out_path) and os.path.getsize(out_path) > 44:
                results[seg_id] = out_path
                continue

            cleaned = self._clean_text(raw_text)
            if not cleaned:
                results[seg_id] = self.generate_audio(
                    seg_id, raw_text, style=seg_style, role=norm_role, voice_name=seg_voice
                )
                continue

            seg_cache_hash = self._compute_cache_hash(
                cleaned,
                seg_style,
                self.model,
                voice_name=seg_voice,
                language_code=self.language_code,
            )
            cached_wav = self._get_cached_wav(seg_cache_hash)
            if cached_wav:
                shutil.copy2(cached_wav, out_path)
                results[seg_id] = out_path
                continue

            pending.append((seg_id, cleaned, norm_role, seg_voice, seg_style))

        if not pending:
            return results

        # Group pending items into batches:
        # - Dialogue batch ("dialogue"): consecutive `male`/`female` turns (up to 2 speakers)
        # - Single-speaker batch ("single"): consecutive items sharing (voice, style)
        batches: List[Tuple[str, List[Tuple[int, str, Optional[str], str, str]]]] = []
        cur_mode: Optional[str] = None
        cur_batch: List[Tuple[int, str, Optional[str], str, str]] = []
        cur_words = 0

        is_english = bool(self.language_code and str(self.language_code).lower().startswith("en"))
        effective_max_segments = max_segments_per_batch if is_english else min(max_segments_per_batch, 8)

        for entry in pending:
            seg_id, text, norm_role, seg_voice, seg_style = entry
            w = len(text.split())
            item_mode = "dialogue" if norm_role in ("male", "female") else "single"

            flush = False
            if cur_batch:
                if item_mode != cur_mode:
                    flush = True
                elif len(cur_batch) >= effective_max_segments or (cur_words + w) > max_words_per_batch:
                    flush = True
                elif item_mode == "single":
                    # `generate_content` TTS does not take per-segment style in config,
                    # so only split batches when the voice changes (keeps max segments/batch).
                    prev_voice = cur_batch[-1][3]
                    if seg_voice != prev_voice:
                        flush = True

            if flush:
                batches.append((cur_mode, cur_batch))  # type: ignore[arg-type]
                cur_batch = []
                cur_words = 0

            cur_mode = item_mode
            cur_batch.append(entry)
            cur_words += w

        if cur_batch and cur_mode:
            batches.append((cur_mode, cur_batch))

        print(
            f"  [GeminiTTS] Batch mode: {len(pending)} segments grouped into "
            f"{len(batches)} API call(s) across {len(self._clients)} key(s)."
        )

        for b_idx, (mode, batch) in enumerate(batches, start=1):
            if len(batch) == 1:
                seg_id, text, norm_role, seg_voice, seg_style = batch[0]
                results[seg_id] = self.generate_audio(
                    seg_id, text, style=seg_style, role=norm_role, voice_name=seg_voice
                )
                continue

            distinct_roles = {e[2] for e in batch if e[2] in ("male", "female")}
            if mode == "dialogue" and len(distinct_roles) >= 2:
                # 2-speaker Gemini multi-speaker dialogue synthesis
                speaker_voices = {
                    r: self.resolve_role(r)[0] for r in sorted(distinct_roles)
                }
                speaker_map = {
                    r: {"voice": speaker_voices[r], "style": self.resolve_role(r)[1]}
                    for r in sorted(distinct_roles)
                }
                turn_styles = "\n".join(
                    f"- {e[2]} (turn {idx + 1}): {e[4]}" for idx, e in enumerate(batch)
                )
                combined_style = (
                    "Multi-speaker conversational dialogue. Follow each speaker's style:\n"
                    + turn_styles
                )
                joined_text = "\n\n<pause>\n<pause>\n\n".join(
                    f"{e[2]}: {e[1]}" for e in batch
                )
                batch_cache_hash = self._compute_cache_hash(
                    joined_text,
                    combined_style,
                    self.model,
                    voice_name=",".join(speaker_voices.values()),
                    speaker_map=speaker_map,
                    language_code=self.language_code,
                )
                cached_batch_wav = self._get_cached_wav(batch_cache_hash)
                if cached_batch_wav:
                    with wave.open(cached_batch_wav, "rb") as wf:
                        pcm_data = wf.readframes(wf.getnframes())
                else:
                    print(
                        f"  [GeminiTTS] Synthesizing 2-speaker dialogue batch {b_idx}/{len(batches)} "
                        f"({len(batch)} turns: {batch[0][0]}..{batch[-1][0]})..."
                    )
                    audio_bytes, mime_type = self._synthesize_chunk(
                        joined_text,
                        style=combined_style,
                        speaker_voices=speaker_voices,
                        language_code=self.language_code,
                    )
                    pcm_data = self._to_pcm_bytes(audio_bytes, mime_type)
                    self._save_pcm_as_wav(
                        pcm_data, os.path.join(self._cache_dir, f"{batch_cache_hash}.wav")
                    )
            else:
                # Single-speaker batch (e.g. `teacher` or thriller narrator)
                batch_voice = batch[0][3]
                batch_style = batch[0][4]
                joined_text = "\n\n<pause>\n<pause>\n\n".join(e[1] for e in batch)
                batch_cache_hash = self._compute_cache_hash(
                    joined_text,
                    batch_style,
                    self.model,
                    voice_name=batch_voice,
                    language_code=self.language_code,
                )
                cached_batch_wav = self._get_cached_wav(batch_cache_hash)
                if cached_batch_wav:
                    with wave.open(cached_batch_wav, "rb") as wf:
                        pcm_data = wf.readframes(wf.getnframes())
                else:
                    print(
                        f"  [GeminiTTS] Synthesizing single-voice batch {b_idx}/{len(batches)} "
                        f"[{batch_voice}] ({len(batch)} segments: {batch[0][0]}..{batch[-1][0]})..."
                    )
                    audio_bytes, mime_type = self._synthesize_chunk(
                        joined_text,
                        style=batch_style,
                        voice_name=batch_voice,
                        language_code=self.language_code,
                    )
                    pcm_data = self._to_pcm_bytes(audio_bytes, mime_type)
                    self._save_pcm_as_wav(
                        pcm_data, os.path.join(self._cache_dir, f"{batch_cache_hash}.wav")
                    )

            is_english = bool(self.language_code and str(self.language_code).lower().startswith("en"))
            is_hindi = bool(self.language_code and str(self.language_code).lower().startswith("hi"))
            whisper_lang = "hi" if is_hindi else "en"
            slices: Optional[List[Optional[bytes]]] = None
            whisper_model = None
            audio_provider_cls = None

            if is_english or is_hindi:
                try:
                    import tempfile
                    from shadowing_pipeline.core.audio_provider import AudioProvider, get_whisper_model

                    audio_provider_cls = AudioProvider
                    whisper_model = get_whisper_model(self.language_code)
                    if whisper_model is not None:
                        with tempfile.TemporaryDirectory() as td:
                            slices = audio_provider_cls._split_pcm_by_whisper(
                                pcm_data,
                                [e[1] for e in batch],
                                td,
                                b_idx,
                                self,
                                language_code=self.language_code,
                            )
                except Exception:
                    slices = None

            if slices is None:
                batch_word_counts = [max(1, len(e[1].split())) for e in batch]
                for thresh, min_ms in ((300.0, 300), (400.0, 200), (500.0, 140)):
                    sil_slices = self._split_pcm_by_silence(
                        pcm_data,
                        expected_parts=len(batch),
                        silence_thresh=thresh,
                        min_silence_ms=min_ms,
                        expected_word_counts=batch_word_counts,
                    )
                    if sil_slices is not None and len(sil_slices) == len(batch):
                        slices = list(sil_slices)
                        break

            if slices is None:
                print(
                    f"  [GeminiTTS] Batch {b_idx} split failed; "
                    f"falling back to per-segment synthesis for this batch..."
                )
                for seg_id, text, norm_role, seg_voice, seg_style in batch:
                    results[seg_id] = self.generate_audio(
                        seg_id, text, style=seg_style, role=norm_role, voice_name=seg_voice
                    )
                continue

            retry_items = []
            for idx_s, ((seg_id, seg_text, norm_role, seg_voice, seg_style), slice_pcm) in enumerate(
                zip(batch, slices)
            ):
                if slice_pcm is None:
                    retry_items.append((seg_id, seg_text, norm_role, seg_voice, seg_style))
                    continue

                out_path = os.path.join(self.output_dir, f"{seg_id:04d}.wav")
                self._save_pcm_as_wav(slice_pcm, out_path)

                verified = True
                if (is_english or is_hindi) and whisper_model is not None and audio_provider_cls is not None:
                    try:
                        t_kwargs: Dict[str, Any] = {
                            "word_timestamps": True,
                            "language": whisper_lang,
                        }
                        if whisper_lang != "en":
                            t_kwargs["initial_prompt"] = seg_text[:200]
                        segs, _ = whisper_model.transcribe(out_path, **t_kwargs)
                        words = [
                            {"word": w.word.strip()}
                            for seg in segs
                            for w in seg.words
                            if w.word.strip()
                        ]
                        verified = audio_provider_cls._verify_slice_matches_text(
                            seg_text, words, language_code=self.language_code
                        )
                    except Exception:
                        verified = True

                if verified:
                    seg_hash = self._compute_cache_hash(
                        seg_text,
                        seg_style,
                        self.model,
                        voice_name=seg_voice,
                        language_code=self.language_code,
                    )
                    self._store_cached_wav(seg_hash, out_path)
                    results[seg_id] = out_path
                else:
                    print(
                        f"  [GeminiTTS] Slice {idx_s + 1} verification failed ('{seg_text[:40]}...'); "
                        f"retrying only this segment."
                    )
                    retry_items.append((seg_id, seg_text, norm_role, seg_voice, seg_style))

            if retry_items:
                print(
                    f"  [GeminiTTS] Partial commit: {len(batch) - len(retry_items)}/{len(batch)} saved; "
                    f"retrying {len(retry_items)} segment(s)..."
                )
                for seg_id, text, norm_role, seg_voice, seg_style in retry_items:
                    results[seg_id] = self.generate_audio(
                        seg_id, text, style=seg_style, role=norm_role, voice_name=seg_voice
                    )

        return results
