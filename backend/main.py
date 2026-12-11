from fastapi import FastAPI, BackgroundTasks, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import uvicorn
import os
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
import time
import shutil
import threading
import ffmpeg
import yaml
import re
import glob
from dotenv import load_dotenv

load_dotenv()

from core.downloader import YouTubeDownloader
from core.audio_extractor import AudioExtractor
from core.transcriber import Transcriber
from core.translator import StoryTranslator
from core.tts import GeminiTTS
from core.kokoro.provider import KokoroTTS
from core.sync import AudioSynchronizer
from core.metadata import MetadataGenerator
from core.api_keys import ApiKeyManager
from core.image_generator import CloudflareImageGenerator
from core.quality_evaluator import ScriptQualityEvaluator
import json
import urllib.request
app = FastAPI(title="Movie Recap Automation API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Allows all origins for local dev (e.g. localhost:5173)
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from fastapi.staticfiles import StaticFiles
import os

os.makedirs("output", exist_ok=True)
app.mount("/output", StaticFiles(directory="output"), name="output")

os.makedirs("temp", exist_ok=True)
app.mount("/temp", StaticFiles(directory="temp"), name="temp")

from typing import Optional, List, Dict, Any

class WatermarkCorner(BaseModel):
    enabled: bool = False
    offsetX: int = 10
    offsetY: int = 10
    size: int = 180

class WatermarkSettings(BaseModel):
    topLeft: Optional[WatermarkCorner] = None
    topRight: Optional[WatermarkCorner] = None
    bottomLeft: Optional[WatermarkCorner] = None
    bottomRight: Optional[WatermarkCorner] = None

class TimeRange(BaseModel):
    start: float
    end: float

class VideoRequest(BaseModel):
    url: Optional[str] = ""
    script_text: Optional[str] = None
    story_title: Optional[str] = None
    target_language: str = "hindi"
    channel_type: str = "movie_recap"  # "movie_recap", "thriller_story", "full_movie", or "cartoon_story"
    watermark: Optional[WatermarkSettings] = None
    textWatermark: Optional[WatermarkSettings] = None
    skip_intervals: Optional[List[TimeRange]] = None
    webhook_url: Optional[str] = None
    burn_subtitles: bool = True
    hide_bottom_subs: bool = False
    pause_for_review: bool = True
    force_regenerate_script: bool = False

class SnapshotRequest(BaseModel):
    url: str
    channel_type: str = "movie_recap"
    watermark: WatermarkSettings
    textWatermark: Optional[WatermarkSettings] = None

# In-memory status store for MVP
job_status = {}
job_evaluations = {}
pending_jobs = {}

def send_webhook_with_n8n_autostart(webhook_url: str, payload: dict, max_retries: int = 3):
    """
    Checks if n8n is running on port 5678. If not running, launches n8n automatically
    in a detached background session and waits for it to become ready before sending.
    """
    import socket
    import subprocess
    import time
    import urllib.request
    import urllib.error

    def is_n8n_listening():
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(1.5)
                return s.connect_ex(("127.0.0.1", 5678)) == 0
        except Exception:
            return False

    # Only attempt auto-start if the destination is a local n8n instance
    if ("5678" in webhook_url or "localhost" in webhook_url or "127.0.0.1" in webhook_url) and not is_n8n_listening():
        print("\n  [Webhook] 🚀 n8n is not running on port 5678. Automatically launching n8n in background...")
        cmd = "source ~/.nvm/nvm.sh 2>/dev/null && nvm use 20 && export N8N_ENFORCE_SETTINGS_FILE_PERMISSIONS=false && n8n start"
        try:
            subprocess.Popen(
                ["bash", "-c", cmd],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True
            )
            for attempt in range(15):
                time.sleep(2)
                if is_n8n_listening():
                    print(f"  [Webhook] ✅ n8n is ready and listening on port 5678! (waited {attempt*2 + 2}s)")
                    time.sleep(3)  # Brief buffer for n8n webhook routes to register
                    break
        except Exception as launch_err:
            print(f"  [Webhook] ⚠️ Could not auto-launch n8n: {launch_err}")

    print(f"  [Webhook] Sending completion POST to {webhook_url}...")
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(webhook_url, data=data, headers={"Content-Type": "application/json"}, method="POST")

    for attempt in range(max_retries):
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                print("  [Webhook] ✅ Success! Dispatched to n8n.")
                return True
        except urllib.error.HTTPError as he:
            print(f"  [Webhook] HTTP Error {he.code}: {he.reason}")
            if he.code == 404:
                print("  [Webhook Hint] 404 Not Found: Ensure your workflow in n8n is toggled to ACTIVE and uses the Production URL (/webhook/..., not /webhook-test/...).")
            time.sleep(2)
        except Exception as e:
            print(f"  [Webhook] Attempt {attempt + 1} failed: {e}")
            time.sleep(2)
    return False

TRAINING_DATASET_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "training_dataset")
os.makedirs(TRAINING_DATASET_DIR, exist_ok=True)

def archive_training_script(video_id: str, channel_type: str, target_lang: str, script_path: str, transcript_path: str = None):
    """
    Permanently archives the source transcript and LLM-generated script in 'training_dataset/'
    for future LLM fine-tuning and training. This directory is NEVER deleted by temp/output cleanup.
    """
    import datetime
    try:
        archive_dir = os.path.join(TRAINING_DATASET_DIR, video_id)
        os.makedirs(archive_dir, exist_ok=True)
        
        # 1. Copy the raw translated script JSON
        if os.path.exists(script_path):
            dst_script = os.path.join(archive_dir, f"{video_id}_{channel_type}_{target_lang}_script.json")
            shutil.copy2(script_path, dst_script)
            
            with open(script_path, "r", encoding="utf-8") as f:
                segments = json.load(f)
                
            # 2. Build paired fine-tuning dataset (JSON and JSONL format for HuggingFace / Unsloth)
            paired_data = {
                "video_id": video_id,
                "channel_type": channel_type,
                "target_language": target_lang,
                "created_at": datetime.datetime.now().isoformat(),
                "total_segments": len(segments),
                "pairs": []
            }
            
            jsonl_entries = []
            for s in segments:
                orig = s.get("original_text", "").strip()
                trans = s.get(target_lang, "").strip()
                if orig and trans:
                    paired_data["pairs"].append({
                        "id": s.get("id"),
                        "start": s.get("start"),
                        "end": s.get("end"),
                        "source_script": orig,
                        "llm_script": trans
                    })
                    # Standard instruction format for fine-tuning LLMs
                    jsonl_entries.append({
                        "instruction": f"Translate and elevate this {channel_type.replace('_', ' ')} segment into high-energy spoken {target_lang.capitalize()} narration.",
                        "input": orig,
                        "output": trans
                    })
                    
            paired_path = os.path.join(archive_dir, f"{video_id}_{channel_type}_{target_lang}_pairs.json")
            with open(paired_path, "w", encoding="utf-8") as f:
                json.dump(paired_data, f, indent=2, ensure_ascii=False)
                
            jsonl_path = os.path.join(archive_dir, f"{video_id}_{channel_type}_{target_lang}_finetune.jsonl")
            with open(jsonl_path, "w", encoding="utf-8") as f:
                for entry in jsonl_entries:
                    f.write(json.dumps(entry, ensure_ascii=False) + "\n")
                    
            # 3. Build a clean human-readable script text file (.txt)
            txt_path = os.path.join(archive_dir, f"{video_id}_{channel_type}_{target_lang}_full_script.txt")
            with open(txt_path, "w", encoding="utf-8") as f:
                f.write(f"=== {channel_type.upper()} ({target_lang.upper()}) SCRIPT - {video_id} ===\n\n")
                f.write("FULL CONTINUOUS NARRATION:\n")
                f.write(" ".join([s.get(target_lang, "").strip() for s in segments if s.get(target_lang)]))
                f.write("\n\n" + "="*50 + "\n\n")
                f.write("SEGMENT-BY-SEGMENT PAIRS (SOURCE vs LLM GENERATED):\n\n")
                for s in segments:
                    f.write(f"[{s.get('id')}] ({s.get('start', 0):.2f}s - {s.get('end', 0):.2f}s)\n")
                    f.write(f"SOURCE : {s.get('original_text', '').strip()}\n")
                    f.write(f"LLM    : {s.get(target_lang, '').strip()}\n\n")

            print(f"  [Dataset Archive] 📚 Permanently archived training script and finetune pairs to: {archive_dir}")

        # 4. Copy original transcript if available
        if transcript_path and os.path.exists(transcript_path):
            dst_orig = os.path.join(archive_dir, f"{video_id}_source_transcript.json")
            shutil.copy2(transcript_path, dst_orig)

    except Exception as e:
        print(f"  [Dataset Archive] ⚠️ Failed to archive training script: {e}")

def cleanup_job_temp(video_id: str):
    """Removes heavy scratch render files (video chunks, resampled audio, mixed temp files) while preserving audio & video cache."""
    try:
        if video_id:
            job_temp = os.path.join("temp", video_id)
            if os.path.exists(job_temp):
                for stale in ["video_only.mp4", "mixed_temp.mp4", "narrator_audio_track.wav"]:
                    p = os.path.join(job_temp, stale)
                    if os.path.exists(p):
                        try: os.remove(p)
                        except: pass
                for stale_dir in ["video_chunks", "resampled_wavs"]:
                    p = os.path.join(job_temp, stale_dir)
                    if os.path.exists(p):
                        shutil.rmtree(p, ignore_errors=True)
                print(f"  [Cleanup] 🧹 Cleared scratch render artifacts for: {job_temp}")
    except Exception as e:
        print(f"  [Cleanup] Warning while clearing temp files: {e}")

def schedule_delayed_output_cleanup(video_id: str, delay_seconds: int = 600):
    """Immediately cleans temp/<video_id> and removes output/<video_id> after delay_seconds so n8n upload finishes."""
    import threading

    temp_dir = os.path.join("temp", video_id)
    if os.path.isdir(temp_dir):
        shutil.rmtree(temp_dir, ignore_errors=True)
        print(f"  [Cleanup] 🗑️ Removed temp build folder: {temp_dir}")

    def _cleanup_output():
        out_dir = os.path.join("output", video_id)
        if os.path.isdir(out_dir):
            shutil.rmtree(out_dir, ignore_errors=True)
            print(f"  [Cleanup] 🗑️ Removed uploaded output folder after {delay_seconds}s: {out_dir}")

    timer = threading.Timer(delay_seconds, _cleanup_output)
    timer.daemon = True
    timer.start()

def process_pipeline(job_id: str, request: VideoRequest):
    url = request.url
    target_lang = getattr(request, 'target_language', 'hindi').lower()
    channel_type = getattr(request, 'channel_type', 'movie_recap').lower()
    
    key_manager = ApiKeyManager()
    groq_api_key = key_manager.get_next_key()

    try:
        with open("config.yaml", "r") as f:
            config = yaml.safe_load(f) or {}
    except Exception:
        config = {}
    
    is_local_file = os.path.exists(url) and os.path.isfile(url)
    
    # Try to extract video ID for caching
    if channel_type == "cartoon_story":
        title_slug = re.sub(r'[^a-zA-Z0-9_-]', '_', getattr(request, 'story_title', '') or '')[:20].strip('_')
        video_id = f"cartoon_{title_slug}_{job_id[:8]}" if title_slug else f"cartoon_{job_id[:8]}"
    elif is_local_file:
        video_id = os.path.splitext(os.path.basename(url))[0]
    else:
        video_id_match = re.search(r"(?:v=|\/)([0-9A-Za-z_-]{11}).*", url)
        video_id = video_id_match.group(1) if video_id_match else job_id
        
    job_dir = f"temp/{video_id}"
    os.makedirs(job_dir, exist_ok=True)
    
    output_folder = f"output/{video_id}"
    os.makedirs(output_folder, exist_ok=True)
    output_suffix = f"_{channel_type}" if channel_type in ["thriller_story", "cartoon_story"] else ""
    final_output = os.path.join(output_folder, f"{video_id}{output_suffix}_final.mp4")
    metadata_output = os.path.join(output_folder, f"{video_id}{output_suffix}_metadata.json")
    
    if os.path.exists(final_output):
        print(f"\n[JOB {job_id}] ⚡ FINAL VIDEO ALREADY EXISTS! Skipping generation and firing webhook directly.")
        job_status[job_id] = f"Completed: {final_output}"
        
        # If metadata is missing, generate it or create fallback so webhook can proceed
        if not os.path.exists(metadata_output):
            script_path = f"temp/{video_id}/{video_id}_audio_{target_lang}{output_suffix}_transcript.json"
            if not os.path.exists(script_path):
                script_path = f"temp/{video_id}/{video_id}_audio_transcript.json"
            if os.path.exists(script_path):
                try:
                    groq_api_key = os.getenv("GROQ_API_KEY")
                    metadata_generator = MetadataGenerator(api_key=groq_api_key)
                    metadata_generator.generate(script_path, metadata_output, target_lang=target_lang)
                    print(f"  [Metadata] Generated missing metadata: {metadata_output}")
                except Exception as meta_err:
                    print(f"  [Metadata] Could not generate metadata: {meta_err}")
            
            if not os.path.exists(metadata_output):
                with open(metadata_output, "w", encoding="utf-8") as f:
                    json.dump({
                        "title": f"Story - {video_id}",
                        "description": f"Video explanation for {video_id}.",
                        "keywords": ["story", "recap", "explanation"]
                    }, f, indent=2)
                print(f"  [Metadata] Created fallback metadata: {metadata_output}")

        # Check publishing configuration
        publishing_cfg = config.get("publishing", {})
        allow_youtube = publishing_cfg.get("enable_youtube_webhook", False)
        allow_facebook = publishing_cfg.get("enable_facebook_upload", False)

        if channel_type in ["cartoon_story"] or not allow_youtube:
            print(f"  [Publishing] 🛑 Auto-upload to YouTube & Facebook is PAUSED ({channel_type} mode).")
            print(f"  [Publishing] 📁 Preserving output video permanently at: {final_output}")
            return

        if request.webhook_url and allow_youtube:
            abs_video_path = os.path.abspath(final_output)
            abs_metadata_path = os.path.abspath(metadata_output)
            
            with open(abs_metadata_path, "r", encoding="utf-8") as f:
                meta = json.load(f)
            
            payload = {
                "job_id": job_id,
                "channel_type": channel_type,
                "video_id": video_id,
                "status": "success",
                "final_video_path": abs_video_path,
                "metadata_path": abs_metadata_path,
                "download_url": f"http://127.0.0.1:8000/output/{video_id}/{os.path.basename(final_output)}",
                "url": url,
                "title": meta.get("title", f"Video {video_id}"),
                "description": meta.get("description", ""),
                "tags": meta.get("keywords", [])
            }
            send_webhook_with_n8n_autostart(request.webhook_url, payload)

        # Auto-publish directly to Facebook Page (Woivy Recaps)
        if allow_facebook and os.getenv("FB_PAGE_ACCESS_TOKEN") and os.getenv("FB_PAGE_ID"):
            try:
                from core.facebook_uploader import FacebookUploader
                fb_uploader = FacebookUploader()
                fb_uploader.upload_video(
                    final_output,
                    title=meta.get("title", f"Video {video_id}"),
                    description=meta.get("description", ""),
                    tags=meta.get("keywords", []),
                    movie_title=meta.get("movie_title")
                )
            except Exception as fb_err:
                print(f"  [Facebook Auto-Publisher] ⚠️ Warning: {fb_err}")
        return
    
    try:
        with open("config.yaml", "r") as f:
            config = yaml.safe_load(f)
    except Exception as e:
        print("Warning: failed to load config.yaml, using defaults")
        config = {}
        
    try:
        if channel_type == "full_movie":
            # ─────────────────────────────────────────────────────────────
            # CHANNEL 3: FULL MOVIE TO YOUTUBE RECAP (LOCAL MOVIE FILE)
            # ─────────────────────────────────────────────────────────────
            from core.movie_recap_engine import MovieRecapEngine
            recap_engine = MovieRecapEngine(
                api_key=groq_api_key,
                model=config.get("groq", {}).get("translation_model", "qwen/qwen3.8-27b")
            )

            # Step 1: Video File
            if is_local_file:
                video_path = url
                job_status[job_id] = "Using local movie video file"
                print(f"\n[JOB {job_id}] Step 1: Using local movie video file: {video_path}")
            else:
                video_path = f"temp/videos/{video_id}.mp4"
                if not os.path.exists(video_path):
                    downloader = YouTubeDownloader(output_dir="temp/videos")
                    video_path = downloader.download(url)

            # Step 2: Extract Embedded Studio Subtitles
            transcript_path = os.path.join(job_dir, f"{video_id}_audio_transcript.json")
            if os.path.exists(transcript_path):
                print(f"\n[JOB {job_id}] Step 2: Found cached movie dialogue JSON. Skipping extraction.")
            else:
                job_status[job_id] = "Extracting studio dialogue tracks from movie..."
                print(f"\n[JOB {job_id}] Step 2: Extracting studio dialogue tracks from movie container...")
                transcript_path = recap_engine.extract_subtitles_to_json(video_path, job_dir, preferred_lang=target_lang)

            # Step 3: Distill Dialogue into Master YouTube Recap Script
            target_lang = request.target_language.lower()
            script_path = os.path.join(job_dir, f"{video_id}_audio_{target_lang}_transcript.json")
            if os.path.exists(script_path) and not request.force_regenerate_script:
                job_status[job_id] = f"Script generation skipped (using cache)"
                print(f"\n[JOB {job_id}] Step 3: {target_lang.capitalize()} recap script found in cache. Skipping.")
            else:
                job_status[job_id] = f"Generating {target_lang} master movie recap script..."
                print(f"\n[JOB {job_id}] Step 3: Generating {target_lang} master movie recap script...")
                script_path = recap_engine.generate_recap_script(
                    video_path, transcript_path, script_path, target_lang=target_lang, overwrite=True
                )
                print(f"[JOB {job_id}] Full movie recap script ready: {script_path}")
        elif channel_type == "cartoon_story":
            # ─────────────────────────────────────────────────────────────
            # CHANNEL 4: CARTOON STORY (100% AI IMAGES + SCRIPT TEXT)
            # ─────────────────────────────────────────────────────────────
            script_text = getattr(request, 'script_text', '') or ''
            if not script_text.strip():
                raise HTTPException(status_code=400, detail="script_text is required for cartoon_story mode")

            video_path = ""
            target_lang = request.target_language.lower()
            script_path = os.path.join(job_dir, f"{video_id}_audio_{target_lang}{output_suffix}_transcript.json")
            transcript_path = script_path

            if os.path.exists(script_path) and not request.force_regenerate_script:
                job_status[job_id] = f"Script generation skipped (using cache)"
                print(f"\n[JOB {job_id}] Step 3: {target_lang.capitalize()} cartoon script found in cache. Skipping.")
            else:
                # Support either plain text/markdown script OR pre-structured JSON scenes
                parsed_json_scenes = None
                trimmed_input = script_text.strip()
                if (trimmed_input.startswith("[") and trimmed_input.endswith("]")) or \
                   (trimmed_input.startswith("{") and trimmed_input.endswith("}")):
                    try:
                        loaded = json.loads(trimmed_input)
                        if isinstance(loaded, list):
                            parsed_json_scenes = loaded
                        elif isinstance(loaded, dict):
                            if "scenes" in loaded or "segments" in loaded:
                                parsed_json_scenes = loaded.get("scenes", []) or loaded.get("segments", [])
                            elif "text" in loaded:
                                parsed_json_scenes = [loaded]
                    except Exception as e:
                        print(f"  [Cartoon Director] Note: input looks like JSON but parse failed: {e}. Falling back to script decoder.")
                        parsed_json_scenes = None

                if parsed_json_scenes and len(parsed_json_scenes) > 0:
                    job_status[job_id] = f"Loaded {len(parsed_json_scenes)} pre-structured JSON scenes..."
                    print(f"\n[JOB {job_id}] Step 3: Using {len(parsed_json_scenes)} pre-structured JSON scenes provided by user (bypassing LLM decode)...")

                    normalized_scenes = []
                    cur_t = 0.0
                    for idx, s in enumerate(parsed_json_scenes, 1):
                        seg_text = s.get("text") or s.get(target_lang) or s.get("english") or ""
                        
                        raw_dur = s.get("duration")
                        try:
                            dur = float(raw_dur) if raw_dur is not None else 0.0
                        except (ValueError, TypeError):
                            dur = 0.0

                        if dur <= 0.0:
                            raw_st = s.get("start")
                            raw_et = s.get("end")
                            if raw_st is not None and raw_et is not None:
                                try:
                                    dur = float(raw_et) - float(raw_st)
                                except (ValueError, TypeError):
                                    dur = 0.0

                        if dur <= 0.0:
                            words = len(seg_text.split())
                            dur = max(2.0, round((words / 2.6) + 0.35 * seg_text.count(",") + 0.60 * seg_text.count("."), 2))

                        start_t = round(cur_t, 2)
                        end_t = round(cur_t + dur, 2)
                        cur_t = end_t

                        norm_s = {
                            "id": idx,
                            "start": start_t,
                            "end": end_t,
                            "duration": dur,
                            "text": seg_text,
                            target_lang: seg_text,
                            "english": s.get("english", seg_text),
                            "image_prompt": s.get("image_prompt", ""),
                            "use_ai_image": True,
                            "shot_type": s.get("shot_type", "wide"),
                            "motion": s.get("motion", "static"),
                            "overlay_text": s.get("overlay_text", ""),
                            "transition": s.get("transition", "cut")
                        }
                        if s.get("ai_image_path"):
                            norm_s["ai_image_path"] = s.get("ai_image_path")
                        normalized_scenes.append(norm_s)

                    with open(script_path, "w", encoding="utf-8") as f:
                        json.dump(normalized_scenes, f, indent=4, ensure_ascii=False)
                    print(f"[JOB {job_id}] Normalized {len(normalized_scenes)} JSON scenes saved to: {script_path}")
                else:
                    job_status[job_id] = f"Decoding script into stick-figure cartoon scenes ({target_lang})..."
                    print(f"\n[JOB {job_id}] Step 3: Decoding script into stick-figure cartoon scenes for {target_lang}...")
                    translator = StoryTranslator(
                        primary_provider=config.get("llm", {}).get("primary_provider", "groq"),
                        fallback_provider=config.get("llm", {}).get("fallback_provider", "none"),
                        translation_model=config.get("groq", {}).get("translation_model", "qwen/qwen3.8-27b"),
                        batch_size=config.get("translation", {}).get("batch_size", 20),
                        api_key=groq_api_key
                    )
                    translator.decode_script_to_stick_figure_cartoon(
                        script_text=script_text,
                        target_language=target_lang,
                        output_path=script_path
                    )
                    print(f"[JOB {job_id}] Stick-figure cartoon script ready: {script_path}")
        else:
            # ─────────────────────────────────────────────────────────────
            # CHANNELS 1 & 2: YOUTUBE MOVIE RECAP & THRILLER STORY
            # ─────────────────────────────────────────────────────────────
            # Step 1: Video Download
            if is_local_file:
                video_path = url
                job_status[job_id] = "Using local video file"
                print(f"\n[JOB {job_id}] Step 1: Using local video file: {video_path}")
            else:
                video_path = f"temp/videos/{video_id}.mp4"
                if os.path.exists(video_path) and os.path.getsize(video_path) >= 1024 * 1024:
                    job_status[job_id] = "Video download skipped (using cache)"
                    print(f"\n[JOB {job_id}] Step 1: Video found in cache. Skipping download.")
                else:
                    if os.path.exists(video_path):
                        try: os.remove(video_path)
                        except: pass
                    job_status[job_id] = "Downloading video..."
                    print(f"\n[JOB {job_id}] Step 1: Downloading Video from {url}")
                    downloader = YouTubeDownloader(output_dir="temp/videos")
                    video_path = downloader.download(url)
                print(f"[JOB {job_id}] Video stored at: {video_path}")
                
            # Step 2: Audio Extraction
            raw_audio_path = os.path.join(job_dir, f"{video_id}_audio.mp3")
            if os.path.exists(raw_audio_path):
                job_status[job_id] = "Audio extraction skipped (using cache)"
                print(f"\n[JOB {job_id}] Step 2: Extracted audio found in cache. Skipping.")
            else:
                job_status[job_id] = "Extracting audio..."
                print(f"\n[JOB {job_id}] Step 2: Extracting Audio...")
                extractor = AudioExtractor(output_dir=job_dir)
                raw_audio_path = extractor.extract_audio(video_path)
                print(f"[JOB {job_id}] Audio extracted to: {raw_audio_path}")
                
            # Step 3: Transcription
            transcript_path = os.path.join(job_dir, f"{video_id}_audio_transcript.json")
            if os.path.exists(transcript_path):
                job_status[job_id] = "Transcription skipped (using cache)"
                print(f"\n[JOB {job_id}] Step 3: Transcript found in cache. Skipping.")
            else:
                job_status[job_id] = "Fetching YouTube transcript..."
                print(f"\n[JOB {job_id}] Step 3: Fetching Official YouTube Transcript...")
                transcriber = Transcriber(
                    output_dir=job_dir, 
                    api_key=groq_api_key
                )
                transcript_path = transcriber.transcribe(raw_audio_path, youtube_url=url)
                print(f"[JOB {job_id}] YouTube Transcript ready. JSON stored at: {transcript_path}")
                
            # Step 3.5: Pre-Flight Script Quality Gate (Threshold >= 90%)
            job_status[job_id] = "Evaluating transcript quality & ASR integrity..."
            print(f"\n[JOB {job_id}] Step 3.5: Evaluating Transcript Quality Gate (Threshold >= 90%)...")
            evaluator = ScriptQualityEvaluator(api_key=groq_api_key, min_score=90)
            eval_result = evaluator.evaluate(transcript_path, channel_type=channel_type)
            job_evaluations[job_id] = eval_result
            score = eval_result.get("score", 0)
            verdict = eval_result.get("verdict", "REJECT")
            
            if score < 90 or verdict == "REJECT":
                reason = eval_result.get("reason", "Acoustic distortion and ASR corruption detected.")
                flaws = "; ".join(eval_result.get("detected_flaws", [])[:2])
                rejection_msg = f"Rejected (Score: {score}% - Below 90% Threshold): {reason}"
                job_status[job_id] = rejection_msg
                print(f"\n[JOB {job_id}] ❌ PIPELINE ABORTED: {rejection_msg}")
                if flaws:
                    print(f"[JOB {job_id}] Flagged Flaws: {flaws}")
                # Clean up scratch files immediately to conserve space
                cleanup_job_temp(video_id)
                return

            print(f"[JOB {job_id}] ✅ Transcript Quality Approved (Score: {score}%). Proceeding to translation.")
            job_status[job_id] = f"Transcript approved (Score: {score}%). Proceeding to translation..."

            # Step 4: Translation / Script Rewrite
            target_lang = request.target_language.lower()
            script_path = os.path.join(job_dir, f"{video_id}_audio_{target_lang}{output_suffix}_transcript.json")
            if os.path.exists(script_path):
                job_status[job_id] = f"Script generation skipped (using cache)"
                print(f"\n[JOB {job_id}] Step 4: {target_lang.capitalize()} script found in cache. Skipping.")
            else:
                job_status[job_id] = f"Generating {target_lang} script ({channel_type})..."
                print(f"\n[JOB {job_id}] Step 4: Generating {target_lang} script for {channel_type}...")
                translator = StoryTranslator(
                    primary_provider=config.get("llm", {}).get("primary_provider", "groq"),
                    fallback_provider=config.get("llm", {}).get("fallback_provider", "none"),
                    translation_model=config.get("groq", {}).get("translation_model", "llama-3.1-70b-versatile"),
                    batch_size=config.get("translation", {}).get("batch_size", 20),
                    api_key=groq_api_key
                )
                script_path = translator.translate_transcript(transcript_path, target_language=target_lang, output_dir=job_dir, channel_type=channel_type)
                print(f"[JOB {job_id}] Script generation complete. JSON stored at: {script_path}")
            print(f"[JOB {job_id}] Script generation complete. JSON stored at: {script_path}")
            
        # Archive script permanently for LLM training dataset before any cleanup can occur
        archive_training_script(video_id, channel_type, target_lang, script_path, transcript_path)
            
        # Prepare pipeline state to support pause/resume
        req_dict = request.model_dump() if hasattr(request, "model_dump") else request.dict()
        state = {
            "job_id": job_id,
            "video_id": video_id,
            "channel_type": channel_type,
            "target_lang": target_lang,
            "script_path": os.path.abspath(script_path),
            "job_dir": os.path.abspath(job_dir),
            "video_path": os.path.abspath(video_path) if video_path else "",
            "final_output": os.path.abspath(final_output),
            "metadata_output": os.path.abspath(metadata_output),
            "output_folder": os.path.abspath(output_folder),
            "url": url,
            "groq_api_key": groq_api_key,
            "request": req_dict
        }
        pending_jobs[job_id] = state

        # Save to disk for crash recovery
        state_file = os.path.join(job_dir, "job_state.json")
        try:
            with open(state_file, "w", encoding="utf-8") as sf:
                json.dump(state, sf, indent=2)
        except Exception as e:
            print(f"  [Resume] Warning writing job_state.json: {e}")

        # Generate initial YouTube metadata before pausing for manual review
        # so the user can copy & polish both youtube_metadata + segments together.
        if not os.path.exists(metadata_output):
            try:
                job_status[job_id] = "Generating initial YouTube metadata..."
                print(f"\n[JOB {job_id}] Step 4B: Generating initial YouTube metadata before review...")
                metadata_generator = MetadataGenerator(api_key=groq_api_key)
                metadata_generator.generate(script_path, metadata_output, target_lang=target_lang)
                print(f"[JOB {job_id}] Initial YouTube metadata saved to: {metadata_output}")
            except Exception as meta_err:
                print(f"  [Metadata] Warning generating pre-review metadata: {meta_err}")
                fallback_meta = {
                    "movie_title": "",
                    "title": f"Video {video_id} | {channel_type.replace('_', ' ').title()}",
                    "description": "",
                    "keywords": ["story", "recap", "explanation"],
                    "hashtags": ["#MovieRecap", "#Story"]
                }
                os.makedirs(os.path.dirname(metadata_output), exist_ok=True)
                with open(metadata_output, "w", encoding="utf-8") as mf:
                    json.dump(fallback_meta, mf, indent=4, ensure_ascii=False)

        # Pause for manual script review and verification (default True for both movie_recap and thriller_story)
        if getattr(request, "pause_for_review", True):
            job_status[job_id] = "waiting_review"
            print(f"\n[JOB {job_id}] ⏸️ SCRIPT & METADATA GENERATED! Pipeline paused for manual review & fixes.")
            print(f"  [Review] Script path: {script_path}")
            print(f"  [Review] Metadata path: {metadata_output}")
            print(f"  [Review] Copy/edit combined JSON in the UI, save, then click 'Resume' to generate audio and video.\n")
            return

        # Otherwise continue immediately
        execute_resume_pipeline(job_id, state)

    except ffmpeg.Error as e:
        err_msg = e.stderr.decode('utf8') if e.stderr else str(e)
        job_status[job_id] = f"FFmpeg Error: {err_msg}"
        print(f"\n[JOB {job_id}] FFmpeg Error:\n{err_msg}")
    except Exception as e:
        job_status[job_id] = f"Error: {str(e)}"
        print(f"\n[JOB {job_id}] Exception: {str(e)}")


def execute_resume_pipeline(job_id: str, state: dict):
    """
    Resumes pipeline from Step 5 (TTS Voice Generation) using the latest,
    potentially manually corrected script from disk, then renders final video,
    burns in styled subtitles, generates SEO metadata, and publishes.
    """
    try:
        video_id = state["video_id"]
        channel_type = state["channel_type"]
        target_lang = state["target_lang"]
        script_path = state["script_path"]
        job_dir = state["job_dir"]
        video_path = state["video_path"]
        final_output = state["final_output"]
        metadata_output = state["metadata_output"]
        output_folder = state["output_folder"]
        url = state["url"]
        groq_api_key = state.get("groq_api_key") or os.getenv("GROQ_API_KEY", "")

        req_data = state.get("request", {})
        request = VideoRequest(**req_data) if isinstance(req_data, dict) else req_data

        try:
            with open("config.yaml", "r") as f:
                config = yaml.safe_load(f)
        except Exception:
            config = {}

        # Step 5: TTS Generation from latest script on disk
        tts_provider = (
            os.getenv("TTS_PROVIDER")
            or config.get("tts", {}).get("provider")
            or "gemini"
        ).strip().lower()
        job_status[job_id] = f"Generating {target_lang.capitalize()} voice via {tts_provider.capitalize()}..."
        print(f"\n[JOB {job_id}] Step 5: Generating {target_lang.capitalize()} Voice via {tts_provider.capitalize()}...")

        if tts_provider == "kokoro":
            default_voice = "hf_alpha" if target_lang == "hindi" else "af_heart"
            speaker = config.get("kokoro", {}).get("voice", default_voice)
            lang_code_char = 'h' if target_lang == "hindi" else 'a'
            tts = KokoroTTS(output_dir=f"{job_dir}/segments", voice_name=speaker, lang_code=lang_code_char)
        else:
            gemini_cfg = config.get("gemini_tts", {})
            speaker = gemini_cfg.get("voice")
            model = gemini_cfg.get("model")
            fallback_model = gemini_cfg.get("fallback_model")
            style = gemini_cfg.get("style")
            request_delay = gemini_cfg.get("request_delay_seconds")
            max_words = gemini_cfg.get("max_words_per_chunk", 550)
            tts_lang_code = "hi-IN" if target_lang == "hindi" else "en-US"
            tts = GeminiTTS(
                output_dir=f"{job_dir}/segments",
                voice_name=speaker,
                model=model,
                fallback_model=fallback_model,
                style=style,
                voice_profiles=gemini_cfg.get("voice_profiles"),
                request_delay_seconds=request_delay,
                max_words_per_chunk=max_words,
                language_code=tts_lang_code,
                cache_dir=os.path.join(os.path.dirname(__file__), "temp", ".tts_cache"),
            )

        sync = AudioSynchronizer(
            max_speed_change=config.get("sync", {}).get("max_speed_change", 0.15),
            rewrite_threshold=config.get("sync", {}).get("rewrite_threshold", 1.15)
        )

        # Always read fresh script from disk so any manual fixes are honored!
        with open(script_path, "r", encoding="utf-8") as f:
            segments = json.load(f)

        # Step 5B: Generate AI Visual Images via Cloudflare FLUX.1 if thriller story or cartoon story
        if channel_type in ["thriller_story", "cartoon_story"]:
            print(f"\n[JOB {job_id}] Step 5B: Generating Cloudflare FLUX.1 AI Images for {channel_type}...")
            img_gen = CloudflareImageGenerator()
            ai_dir = os.path.join(job_dir, "ai_images")
            os.makedirs(ai_dir, exist_ok=True)
            for seg in segments:
                img_path = os.path.join(ai_dir, f"seg_{seg['id']:04d}.jpg")
                if (seg.get("use_ai_image") or channel_type == "cartoon_story") and seg.get("image_prompt"):
                    img_gen.generate_image(seg["image_prompt"], img_path, target_width=1920, target_height=1080)
                    seg["use_ai_image"] = True
                    # Portable relative path (runs on any machine)
                    seg["ai_image_path"] = os.path.relpath(img_path, os.getcwd())

            with open(script_path, "w", encoding="utf-8") as f:
                json.dump(segments, f, indent=4, ensure_ascii=False)

        aligned_audio_segments = []
        cur_audio_cursor = 0.0

        from core.tts import INTENSITY_PROFILE
        # Pre-generate batched Gemini TTS audio (~500 words / up to 12 segments per call)
        # to stay within free-tier RPD while using 3-key round-robin (~9 RPM).
        if isinstance(tts, GeminiTTS) and config.get("gemini_tts", {}).get("batch_segments", True):
            batch_items = []
            for seg in segments:
                raw_t = (seg.get("spoken_text") or seg.get(target_lang) or seg.get("text") or "").strip()
                if not raw_t or raw_t.lower() in ["translation/rewrite failed", "error", "failed", "[skip_promo]", "skip_promo"]:
                    continue
                sanitized_t = StoryTranslator.sanitize_segment_text(raw_t, target_language=target_lang)
                seg_int = max(1, min(5, int(seg.get("intensity", 1) or 1)))
                prof = INTENSITY_PROFILE.get(seg_int, {})
                base_style = (seg.get("tts_style") or seg.get("mood") or "").strip()
                prof_style = prof.get("tts_style", "") if channel_type in ("full_movie", "thriller_story") else ""
                seg_style = f"{prof_style}. {base_style}".strip(". ") if (prof_style or base_style) else None
                seg_role = (seg.get("speaker") or seg.get("role") or "").strip() or None
                batch_items.append((seg["id"], sanitized_t, seg_style, seg_role))
            if batch_items:
                gemini_cfg = config.get("gemini_tts", {})
                tts.generate_batch_audio(
                    batch_items,
                    max_segments_per_batch=gemini_cfg.get("max_segments_per_batch", 12),
                    max_words_per_batch=gemini_cfg.get("max_words_per_batch", 500),
                )

        for i, seg in enumerate(segments):
            text = (seg.get("spoken_text") or seg.get(target_lang) or seg.get("text") or "").strip()
            if not text or text.lower() in ["translation/rewrite failed", "error", "failed", "[skip_promo]", "skip_promo"]:
                print(f"  [TTS] Skipping segment {seg['id']} (Empty text or promo placeholder: '{text}')")
                continue

            text = StoryTranslator.sanitize_segment_text(text, target_language=target_lang)
            audio_path = os.path.join(f"{job_dir}/segments", f"{seg['id']:04d}.wav")
            
            if not os.path.exists(audio_path):
                print(f"  [TTS] Generating Audio for Segment {seg['id']} ({i+1}/{len(segments)})...")
                if isinstance(tts, GeminiTTS):
                    seg_style = (seg.get("tts_style") or seg.get("mood") or "").strip() or None
                    seg_role = (seg.get("speaker") or seg.get("role") or "").strip() or None
                    tts.generate_audio(seg["id"], text, style=seg_style, role=seg_role)
                else:
                    tts.generate_audio(seg["id"], text)

            # Option 1: Zero-drift real audio timing directly from the generated TTS WAV file!
            real_dur = 0.0
            if os.path.exists(audio_path):
                try:
                    import wave
                    with wave.open(audio_path, "r") as wf:
                        real_dur = round(wf.getnframes() / float(wf.getframerate()), 2)
                except Exception as e:
                    print(f"  [TTS Warning] Could not measure audio duration for {audio_path}: {e}")
            
            if real_dur <= 0.0:
                try:
                    s_end = float(seg.get("end")) if seg.get("end") is not None else 0.0
                    s_start = float(seg.get("start")) if seg.get("start") is not None else 0.0
                    real_dur = round(s_end - s_start, 2)
                except Exception:
                    real_dur = 0.0

            if real_dur <= 0.0:
                words = len(text.split())
                real_dur = max(2.0, round((words / 2.6) + 0.35 * text.count(",") + 0.60 * text.count("."), 2))

            seg["start"] = round(cur_audio_cursor, 2)
            seg["end"] = round(cur_audio_cursor + real_dur, 2)
            seg["duration"] = real_dur

            # Dynamic breath pauses for full_movie / thriller_story using INTENSITY_PROFILE
            seg_int = max(1, min(5, int(seg.get("intensity", 1) or 1)))
            prof = INTENSITY_PROFILE.get(seg_int, INTENSITY_PROFILE[1])
            breath_pause = 0.0
            if channel_type in ("full_movie", "thriller_story"):
                next_seg = segments[i + 1] if (i + 1 < len(segments)) else None
                cur_act = seg.get("story_act") or ""
                next_act = (next_seg.get("story_act") or "") if next_seg else ""
                is_act_shift = bool(cur_act and next_act and next_act != cur_act)
                if seg.get("is_twist") or is_act_shift:
                    breath_pause = max(0.65, float(prof.get("post_pause_sec", 0.65)))
                else:
                    breath_pause = float(prof.get("post_pause_sec", 0.30))
            cur_audio_cursor = round(seg["end"] + breath_pause, 2)

            aligned_audio_segments.append({
                "id": seg["id"],
                "start": seg["start"],
                "end": seg["end"],
                "text": text,
                "audio_path": audio_path,
                "start_time": seg.get("start_time"),
                "end_time": seg.get("end_time"),
                "alt_clips": seg.get("alt_clips"),
                "scene_type": seg.get("scene_type", ""),
                "original_audio": seg.get("original_audio", "mute"),
                "story_act": seg.get("story_act", ""),
                "music": seg.get("music", "none"),
                "music_volume": seg.get("music_volume", 0.18),
                "sfx": seg.get("sfx", "none"),
                "is_twist": seg.get("is_twist", False),
                "intensity": seg_int,
                "max_shot_sec": float(prof.get("max_shot_sec", 4.5)),
                "zoom_end": float(prof.get("zoom_end", 1.06)),
                "movie_timestamp": seg.get("movie_timestamp"),
                "is_scene_change": seg.get("is_scene_change", False),
                "scene_location": seg.get("scene_location", ""),
                "use_ai_image": seg.get("use_ai_image", False),
                "ai_image_path": seg.get("ai_image_path", None)
            })

        # Persist the 100% accurate, real-measured audio timestamps to disk for UI and sync
        with open(script_path, "w", encoding="utf-8") as f:
            json.dump(segments, f, indent=4, ensure_ascii=False)

        # For cartoon_story: Pause after generating voiceover and images for Visual Storyboard Review!
        if channel_type == "cartoon_story":
            job_status[job_id] = "waiting_visual_review"
            state["waiting_visual_review"] = True
            with open(os.path.join(job_dir, "job_state.json"), "w", encoding="utf-8") as sf:
                json.dump(state, sf, indent=2)
            print(f"\n[JOB {job_id}] 🎨 SCENE IMAGES & AUDIO READY! Pausing for visual storyboard review.")
            print(f"  [Visual Review] Open UI to inspect images, edit prompts, and regenerate scenes before final render.\n")
            return

        output_folder = os.path.join("output", video_id)
        os.makedirs(output_folder, exist_ok=True)

        job_status[job_id] = f"Rendering final video ({channel_type})..."
        print(f"\n[JOB {job_id}] Step 6: Rendering Final Video for {channel_type} (Captions: {getattr(request, 'burn_subtitles', True)})...")

        # Clear stale render artifacts
        for stale in ["video_only.mp4", "mixed_temp.mp4"]:
            p = os.path.join(job_dir, stale)
            if os.path.exists(p):
                os.remove(p)
                print(f"  [Cache] Removed stale: {stale}")

        sync.build_timeline(
            aligned_audio_segments, video_path, final_output,
            job_dir=job_dir,
            watermark_settings=request.watermark,
            text_watermark_settings=request.textWatermark,
            skip_intervals=request.skip_intervals,
            channel_type=channel_type,
            burn_subtitles=getattr(request, 'burn_subtitles', True),
            hide_bottom_subs=getattr(request, 'hide_bottom_subs', False),
        )

        for sub_ext in ["srt", "ass"]:
            sub_f = os.path.join(job_dir, f"subtitles.{sub_ext}")
            if os.path.exists(sub_f):
                shutil.copy2(sub_f, os.path.join(output_folder, f"{video_id}.{sub_ext}"))

        if not os.path.exists(metadata_output):
            job_status[job_id] = "Generating SEO Metadata..."
            print(f"\n[JOB {job_id}] Step 7: Generating SEO Metadata...")
            metadata_generator = MetadataGenerator(api_key=groq_api_key)
            metadata_generator.generate(script_path, metadata_output, target_lang=target_lang)
        else:
            print(f"\n[JOB {job_id}] Step 7: Using existing/reviewed SEO Metadata at {metadata_output}")

        job_status[job_id] = f"Completed: {final_output}"
        print(f"\n[JOB {job_id}] ✅ DONE! Final video and metadata saved to {output_folder}")

        # Check publishing configuration
        publishing_cfg = config.get("publishing", {})
        allow_youtube = publishing_cfg.get("enable_youtube_webhook", False)
        allow_facebook = publishing_cfg.get("enable_facebook_upload", False)

        effective_webhook_url = request.webhook_url
        if target_lang == "hindi" and effective_webhook_url and effective_webhook_url.rstrip("/").endswith("/webhook/video-complete"):
            effective_webhook_url = "http://localhost:5678/webhook/hindi-recap-complete"
        if not effective_webhook_url and allow_youtube and channel_type in ["movie_recap", "full_movie"]:
            effective_webhook_url = (
                "http://localhost:5678/webhook/hindi-recap-complete"
                if target_lang == "hindi"
                else "http://localhost:5678/webhook/video-complete"
            )

        if channel_type in ["cartoon_story"] or not allow_youtube:
            print(f"  [Publishing] 🛑 Auto-upload to YouTube & Facebook is PAUSED ({channel_type} mode).")
            print(f"  [Publishing] 📁 Preserving output video permanently at: {final_output}")
        elif effective_webhook_url and allow_youtube:
            abs_video_path = os.path.abspath(final_output)
            abs_metadata_path = os.path.abspath(metadata_output)
            with open(abs_metadata_path, "r", encoding="utf-8") as f:
                meta = json.load(f)
            payload = {
                "job_id": job_id,
                "channel_type": channel_type,
                "target_language": target_lang,
                "video_id": video_id,
                "status": "success",
                "final_video_path": abs_video_path,
                "metadata_path": abs_metadata_path,
                "download_url": f"http://127.0.0.1:8000/output/{video_id}/{os.path.basename(final_output)}",
                "url": url,
                "title": meta.get("title", f"Video {video_id}"),
                "description": meta.get("description", ""),
                "tags": meta.get("keywords", [])
            }
            send_webhook_with_n8n_autostart(effective_webhook_url, payload)
            schedule_delayed_output_cleanup(video_id, delay_seconds=600)

        if allow_facebook and os.getenv("FB_PAGE_ACCESS_TOKEN") and os.getenv("FB_PAGE_ID") and channel_type not in ["full_movie", "cartoon_story"]:
            try:
                from core.facebook_uploader import FacebookUploader
                fb_uploader = FacebookUploader()
                fb_uploader.upload_video(
                    final_output,
                    title=meta.get("title", f"Video {video_id}"),
                    description=meta.get("description", ""),
                    tags=meta.get("keywords", []),
                    movie_title=meta.get("movie_title")
                )
            except Exception as fb_err:
                print(f"  [Facebook Auto-Publisher] ⚠️ Warning: {fb_err}")

        cleanup_job_temp(video_id)
        
    except ffmpeg.Error as e:
        err_msg = e.stderr.decode('utf8') if e.stderr else str(e)
        job_status[job_id] = f"FFmpeg Error: {err_msg}"
        print(f"\n[JOB {job_id}] FFmpeg Error:\n{err_msg}")
    except Exception as e:
        job_status[job_id] = f"Error: {str(e)}"
        print(f"\n[JOB {job_id}] Exception: {str(e)}")

def execute_final_video_render(job_id: str, state: dict):
    """
    Renders Step 6 (video timeline with 1920x1080 static cuts + subtitles)
    after visual review has been approved by the user.
    """
    try:
        video_id = state["video_id"]
        channel_type = state["channel_type"]
        target_lang = state["target_lang"]
        script_path = state["script_path"]
        job_dir = state["job_dir"]
        video_path = state.get("video_path", "")
        final_output = state["final_output"]
        metadata_output = state["metadata_output"]
        output_folder = state["output_folder"]
        url = state.get("url", "")
        groq_api_key = state.get("groq_api_key") or os.getenv("GROQ_API_KEY", "")

        req_data = state.get("request", {})
        request = VideoRequest(**req_data) if isinstance(req_data, dict) else req_data

        with open(script_path, "r", encoding="utf-8") as f:
            segments = json.load(f)

        aligned_audio_segments = []
        for i, seg in enumerate(segments):
            text = seg.get(target_lang, "").strip() or seg.get("text", "").strip()
            text = StoryTranslator.sanitize_segment_text(text, target_language=target_lang)
            audio_path = os.path.join(f"{job_dir}/segments", f"{seg['id']:04d}.wav")
            img_path = os.path.join(f"{job_dir}/ai_images", f"seg_{seg['id']:04d}.jpg")

            aligned_audio_segments.append({
                "id": seg["id"],
                "start": seg["start"],
                "end": seg["end"],
                "text": text,
                "audio_path": audio_path,
                "use_ai_image": True,
                "ai_image_path": img_path if os.path.exists(img_path) else None
            })

        output_folder = os.path.join("output", video_id)
        os.makedirs(output_folder, exist_ok=True)

        job_status[job_id] = f"Rendering final 1080p video with subtitles..."
        print(f"\n[JOB {job_id}] Step 6: Rendering Final Video for {channel_type} (Captions: {getattr(request, 'burn_subtitles', True)})...")

        for stale in ["video_only.mp4", "mixed_temp.mp4"]:
            p = os.path.join(job_dir, stale)
            if os.path.exists(p):
                os.remove(p)

        sync = AudioSynchronizer(
            max_speed_change=0.15,
            rewrite_threshold=1.15
        )

        sync.build_timeline(
            aligned_audio_segments, video_path, final_output,
            job_dir=job_dir,
            watermark_settings=request.watermark,
            text_watermark_settings=request.textWatermark,
            skip_intervals=request.skip_intervals,
            channel_type=channel_type,
            burn_subtitles=getattr(request, 'burn_subtitles', True),
            hide_bottom_subs=getattr(request, 'hide_bottom_subs', False),
        )

        for sub_ext in ["srt", "ass"]:
            sub_f = os.path.join(job_dir, f"subtitles.{sub_ext}")
            if os.path.exists(sub_f):
                shutil.copy2(sub_f, os.path.join(output_folder, f"{video_id}.{sub_ext}"))

        if not os.path.exists(metadata_output):
            job_status[job_id] = "Generating SEO Metadata..."
            metadata_generator = MetadataGenerator(api_key=groq_api_key)
            metadata_generator.generate(script_path, metadata_output, target_lang=target_lang)
        else:
            print(f"\n[JOB {job_id}] Using existing/reviewed SEO Metadata at {metadata_output}")

        job_status[job_id] = f"Completed: {final_output}"
        print(f"\n[JOB {job_id}] ✅ DONE! Final video and metadata saved to {output_folder}")
    except Exception as e:
        job_status[job_id] = f"Error: {str(e)}"
        print(f"\n[JOB {job_id}] Final Render Exception: {str(e)}")

@app.get("/api/storage-stats")
def get_storage_stats():
    def get_dir_size(path):
        if not os.path.exists(path):
            return "0 MB"
        total = 0
        for dirpath, dirnames, filenames in os.walk(path):
            for f in filenames:
                fp = os.path.join(dirpath, f)
                try:
                    total += os.path.getsize(fp)
                except:
                    pass
        if total > 1024 * 1024 * 1024:
            return f"{total / (1024 * 1024 * 1024):.2f} GB"
        return f"{total / (1024 * 1024):.1f} MB"
        
    return {
        "temp_size": get_dir_size("temp"),
        "output_size": get_dir_size("output")
    }

@app.post("/api/cleanup")
def cleanup_all():
    """Immediately clears all files in temp/ and output/ to reclaim 100% of space."""
    import shutil
    cleared = []
    if os.path.exists("temp"):
        for item in os.listdir("temp"):
            if item == "api_key_state.txt":
                continue
            p = os.path.join("temp", item)
            try:
                if os.path.isdir(p):
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    os.remove(p)
                cleared.append(f"temp/{item}")
            except Exception as e:
                print(f"Error deleting {p}: {e}")
                
    if os.path.exists("output"):
        for item in os.listdir("output"):
            p = os.path.join("output", item)
            try:
                if os.path.isdir(p):
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    os.remove(p)
                cleared.append(f"output/{item}")
            except Exception as e:
                print(f"Error deleting {p}: {e}")

    # Also clear shadowing audio cache
    shadowing_cache = Path(__file__).resolve().parent / "shadowing_pipeline" / "assets" / "audio_cache"
    if shadowing_cache.exists():
        for item in shadowing_cache.iterdir():
            try:
                if item.is_file():
                    item.unlink(missing_ok=True)
                    cleared.append(f"audio_cache/{item.name}")
            except Exception as e:
                print(f"Error deleting cache item {item}: {e}")
                
    return {"status": "success", "cleared": cleared}

@app.post("/api/cleanup/{video_id}")
def cleanup_single(video_id: str):
    import shutil
    cleanup_job_temp(video_id)
    out_dir = os.path.join("output", video_id)
    if os.path.exists(out_dir):
        shutil.rmtree(out_dir, ignore_errors=True)
    return {"status": "success", "message": f"Cleared {video_id} temp and output."}

def find_pending_job(job_id: str) -> Optional[dict]:
    p_job = pending_jobs.get(job_id)
    if not p_job:
        for candidate in glob.glob("temp/*/job_state.json"):
            try:
                with open(candidate, "r", encoding="utf-8") as cf:
                    cdata = json.load(cf)
                    if cdata.get("job_id") == job_id:
                        p_job = cdata
                        pending_jobs[job_id] = p_job
                        break
            except Exception:
                pass
    return p_job

@app.post("/api/process")
def process_video(request: VideoRequest, background_tasks: BackgroundTasks):
    import uuid
    job_id = str(uuid.uuid4())[:8]
    background_tasks.add_task(process_pipeline, job_id, request)
    return {"status": "started", "job_id": job_id}

@app.get("/api/status/{job_id}")
def get_status(job_id: str):
    st = job_status.get(job_id, "Not found")
    p_job = find_pending_job(job_id)
    if st == "Not found" and p_job:
        final_out = p_job.get("final_output", "")
        if final_out and os.path.exists(final_out):
            st = f"Completed: {final_out}"
        elif p_job.get("waiting_visual_review"):
            st = "waiting_visual_review"
        elif p_job.get("script_path") and os.path.exists(p_job.get("script_path")):
            ai_dir = os.path.join(p_job.get("job_dir", ""), "ai_images")
            if os.path.exists(ai_dir) and len(glob.glob(f"{ai_dir}/seg_*.jpg")) > 0:
                st = "waiting_visual_review"
            else:
                st = "waiting_review"

    return {
        "job_id": job_id, 
        "status": st,
        "evaluation": job_evaluations.get(job_id, None),
        "waiting_review": st == "waiting_review",
        "waiting_visual_review": st == "waiting_visual_review",
        "script_path": p_job.get("script_path") if p_job else None,
        "video_id": p_job.get("video_id") if p_job else None,
        "channel_type": p_job.get("channel_type") if p_job else None
    }

@app.post("/api/resume/{job_id}")
def resume_pipeline_endpoint(job_id: str, background_tasks: BackgroundTasks):
    p_job = find_pending_job(job_id)
    if not p_job:
        raise HTTPException(status_code=404, detail=f"No pending job found with id {job_id}")

    job_status[job_id] = "Resuming pipeline (generating audio)..."
    background_tasks.add_task(execute_resume_pipeline, job_id, p_job)
    return {"status": "resumed", "job_id": job_id}

@app.post("/api/cancel/{job_id}")
def cancel_job_endpoint(job_id: str):
    if job_id in job_status:
        job_status[job_id] = "Cancelled by user"
    if job_id in pending_jobs:
        del pending_jobs[job_id]
    return {"status": "cancelled", "job_id": job_id}

class RegenerateImageRequest(BaseModel):
    prompt: str

@app.post("/api/regenerate-scene-image/{job_id}/{segment_id}")
def regenerate_scene_image(job_id: str, segment_id: int, req: RegenerateImageRequest):
    p_job = find_pending_job(job_id)
    if not p_job:
        raise HTTPException(status_code=404, detail=f"No pending job found with id {job_id}")

    script_path = p_job["script_path"]
    video_id = p_job.get("video_id", job_id)
    job_dir = p_job["job_dir"]
    ai_dir = os.path.join(job_dir, "ai_images")
    os.makedirs(ai_dir, exist_ok=True)
    img_path = os.path.join(ai_dir, f"seg_{segment_id:04d}.jpg")

    img_gen = CloudflareImageGenerator()
    print(f"\n[JOB {job_id}] 🔄 Regenerating Scene #{segment_id} Image with prompt: {req.prompt[:120]}...")
    if os.path.exists(img_path):
        try:
            os.remove(img_path)
        except Exception:
            pass
    out = img_gen.generate_image(req.prompt, img_path, target_width=1920, target_height=1080, force=True)
    if not out or not os.path.exists(out):
        raise HTTPException(status_code=500, detail="Failed to regenerate image with Cloudflare AI")

    # Update prompt in transcript json
    with open(script_path, "r", encoding="utf-8") as f:
        segments = json.load(f)
    for s in segments:
        if s.get("id") == segment_id:
            s["image_prompt"] = req.prompt
            s["use_ai_image"] = True
            s["ai_image_path"] = os.path.abspath(img_path)
            break
    with open(script_path, "w", encoding="utf-8") as f:
        json.dump(segments, f, indent=4, ensure_ascii=False)

    t_stamp = int(time.time())
    return {
        "status": "success",
        "segment_id": segment_id,
        "image_url": f"http://localhost:8000/temp/{video_id}/ai_images/seg_{segment_id:04d}.jpg?t={t_stamp}"
    }

@app.get("/api/visual-review/{job_id}")
def get_visual_review(job_id: str):
    p_job = find_pending_job(job_id)
    if not p_job or not os.path.exists(p_job.get("script_path", "")):
        raise HTTPException(status_code=404, detail="Job or script not found")
    
    script_path = p_job["script_path"]
    video_id = p_job.get("video_id", job_id)
    with open(script_path, "r", encoding="utf-8") as f:
        segments = json.load(f)
    
    enhanced_segments = []
    t_stamp = int(time.time())
    for seg in segments:
        seg_id = seg["id"]
        img_rel_path = f"temp/{video_id}/ai_images/seg_{seg_id:04d}.jpg"
        img_url = f"http://localhost:8000/{img_rel_path}?t={t_stamp}" if os.path.exists(img_rel_path) else None
        enhanced_segments.append({
            "id": seg_id,
            "start": seg.get("start", 0),
            "end": seg.get("end", 0),
            "text": seg.get("text", "") or seg.get(p_job.get("target_lang", "english"), ""),
            "image_prompt": seg.get("image_prompt", ""),
            "image_url": img_url
        })
    
    return {
        "job_id": job_id,
        "video_id": video_id,
        "story_title": p_job.get("request", {}).get("story_title", ""),
        "channel_type": p_job.get("channel_type", ""),
        "segments": enhanced_segments
    }

@app.post("/api/render-final-video/{job_id}")
def render_final_video_endpoint(job_id: str, background_tasks: BackgroundTasks):
    p_job = find_pending_job(job_id)
    if not p_job:
        raise HTTPException(status_code=404, detail=f"No pending job found with id {job_id}")

    job_status[job_id] = "Rendering final 1080p video with subtitles..."
    background_tasks.add_task(execute_final_video_render, job_id, p_job)
    return {"status": "rendering", "job_id": job_id}

@app.get("/api/script/{job_id}")
def get_script_endpoint(job_id: str):
    p_job = find_pending_job(job_id)
    if not p_job or not os.path.exists(p_job.get("script_path", "")):
        raise HTTPException(status_code=404, detail="Script file not found for this job")

    with open(p_job["script_path"], "r", encoding="utf-8") as f:
        segments = json.load(f)

    metadata_path = p_job.get("metadata_output", "")
    youtube_metadata = {}
    if metadata_path and os.path.exists(metadata_path):
        try:
            with open(metadata_path, "r", encoding="utf-8") as mf:
                youtube_metadata = json.load(mf)
        except Exception:
            youtube_metadata = {}
    elif metadata_path:
        try:
            groq_api_key = p_job.get("groq_api_key") or os.getenv("GROQ_API_KEY", "")
            target_lang = p_job.get("target_lang", "english")
            metadata_generator = MetadataGenerator(api_key=groq_api_key)
            metadata_generator.generate(p_job["script_path"], metadata_path, target_lang=target_lang)
            with open(metadata_path, "r", encoding="utf-8") as mf:
                youtube_metadata = json.load(mf)
        except Exception:
            youtube_metadata = {
                "movie_title": "",
                "title": "",
                "description": "",
                "keywords": [],
                "hashtags": []
            }

    return {
        "job_id": job_id,
        "video_id": p_job.get("video_id"),
        "script_path": p_job.get("script_path"),
        "metadata_path": metadata_path,
        "target_lang": p_job.get("target_lang", "english"),
        "total_segments": len(segments),
        "youtube_metadata": youtube_metadata,
        "segments": segments
    }

class ScriptUpdateRequest(BaseModel):
    segments: List[dict]
    youtube_metadata: Optional[dict] = None

@app.post("/api/script/{job_id}")
def update_script_endpoint(job_id: str, payload: ScriptUpdateRequest):
    p_job = find_pending_job(job_id)
    if not p_job or not os.path.exists(p_job.get("script_path", "")):
        raise HTTPException(status_code=404, detail="Script file not found for this job")

    with open(p_job["script_path"], "w", encoding="utf-8") as f:
        json.dump(payload.segments, f, indent=4, ensure_ascii=False)

    metadata_path = p_job.get("metadata_output")
    if payload.youtube_metadata is not None and metadata_path:
        os.makedirs(os.path.dirname(metadata_path), exist_ok=True)
        with open(metadata_path, "w", encoding="utf-8") as mf:
            json.dump(payload.youtube_metadata, mf, indent=4, ensure_ascii=False)

    return {
        "status": "success",
        "message": f"Saved {len(payload.segments)} segments and YouTube metadata."
    }

@app.get("/api/training-datasets")
def list_training_datasets():
    """Lists all archived LLM training datasets and paired scripts."""
    datasets = []
    if os.path.exists(TRAINING_DATASET_DIR):
        for video_id in sorted(os.listdir(TRAINING_DATASET_DIR)):
            vpath = os.path.join(TRAINING_DATASET_DIR, video_id)
            if os.path.isdir(vpath):
                files = os.listdir(vpath)
                pairs_file = next((f for f in files if f.endswith("_pairs.json")), None)
                total_pairs = 0
                if pairs_file:
                    try:
                        with open(os.path.join(vpath, pairs_file), "r", encoding="utf-8") as pf:
                            total_pairs = json.load(pf).get("total_segments", 0)
                    except:
                        pass
                datasets.append({
                    "video_id": video_id,
                    "files": files,
                    "total_pairs": total_pairs
                })
    return {"datasets": datasets, "total_datasets": len(datasets), "directory": TRAINING_DATASET_DIR}

@app.get("/api/local-movies")
def list_local_movies():
    """Lists video and movie files found in local directories for easy Channel 3 selection."""
    movies = []
    scan_dirs = ["donwloadedmovies", "downloadedmovies", "temp/videos", "backend/donwloadedmovies"]
    valid_extensions = (".mkv", ".mp4", ".mov", ".avi", ".webm")
    seen_paths = set()
    
    for d in scan_dirs:
        if os.path.exists(d) and os.path.isdir(d):
            for fname in sorted(os.listdir(d)):
                if fname.lower().endswith(valid_extensions):
                    fpath = os.path.join(d, fname)
                    abs_path = os.path.abspath(fpath)
                    if abs_path not in seen_paths:
                        seen_paths.add(abs_path)
                        try:
                            size_mb = round(os.path.getsize(abs_path) / (1024 * 1024), 1)
                            movies.append({
                                "name": fname,
                                "path": abs_path,
                                "size_mb": size_mb,
                                "folder": d
                            })
                        except Exception:
                            pass
    return {"movies": movies, "total": len(movies)}

@app.get("/api/full-movie/pick-file")
def pick_full_movie_file():
    """Opens native macOS file picker defaulted to backend/donwloadedmovies."""
    import subprocess
    default_dir = "/Users/kedarbhokare/Desktop/code/ytstoryhindiautomation/backend/donwloadedmovies"
    if not os.path.exists(default_dir):
        default_dir = os.path.abspath("donwloadedmovies")
    if not os.path.exists(default_dir):
        default_dir = os.path.abspath(".")

    script = (
        f'POSIX path of (choose file with prompt "Select Movie File" '
        f'default location (POSIX file "{default_dir}"))'
    )
    try:
        res = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if res.returncode != 0:
            return {"status": "cancelled", "path": ""}
        chosen = (res.stdout or "").strip()
        return {"status": "selected", "path": chosen}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"File picker error: {str(e)}")

class ExtractTranscriptRequest(BaseModel):
    url: str
    preferred_lang: str = "eng"

@app.post("/api/full-movie/extract-transcript")
def extract_full_movie_transcript(req: ExtractTranscriptRequest):
    """Extracts embedded subtitle transcription from a local movie file for copy-pasting."""
    movie_path = (req.url or "").strip()
    if not movie_path or not (os.path.exists(movie_path) and os.path.isfile(movie_path)):
        raise HTTPException(status_code=400, detail=f"Local movie file not found: {movie_path}")

    from core.movie_recap_engine import MovieRecapEngine
    video_id = os.path.splitext(os.path.basename(movie_path))[0]
    job_dir = os.path.join("temp", video_id)
    os.makedirs(job_dir, exist_ok=True)

    recap_engine = MovieRecapEngine()
    try:
        transcript_path = recap_engine.extract_subtitles_to_json(
            movie_path, job_dir, preferred_lang=req.preferred_lang
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to extract transcription: {str(e)}")

    with open(transcript_path, "r", encoding="utf-8") as f:
        entries = json.load(f)

    def _fmt_ts(sec: float) -> str:
        total = max(0, int(round(sec)))
        h = total // 3600
        m = (total % 3600) // 60
        s = total % 60
        return f"{h:02d}:{m:02d}:{s:02d}"

    lines = []
    for item in entries:
        text = (item.get("text") or "").strip().replace("\n", " ")
        if not text:
            continue
        start = float(item.get("start", 0.0))
        end = float(item.get("end", start))
        lines.append(f"[{_fmt_ts(start)} - {_fmt_ts(end)}] {text}")

    return {
        "status": "success",
        "video_id": video_id,
        "transcript_path": os.path.abspath(transcript_path),
        "total_lines": len(lines),
        "transcript_text": "\n".join(lines),
    }

class FullMovieJsonRequest(BaseModel):
    url: str
    target_language: str = "english"
    script_json: dict
    webhook_url: Optional[str] = None
    watermark: Optional[WatermarkSettings] = None
    textWatermark: Optional[WatermarkSettings] = None
    burn_subtitles: bool = True
    hide_bottom_subs: bool = False

@app.post("/api/full-movie/generate-from-json")
def generate_full_movie_from_json(req: FullMovieJsonRequest, background_tasks: BackgroundTasks):
    """Runs Channel 3 TTS + copyright-safe clip cutting directly from pasted external LLM JSON."""
    import uuid
    movie_path = (req.url or "").strip()
    if not movie_path or not (os.path.exists(movie_path) and os.path.isfile(movie_path)):
        raise HTTPException(status_code=400, detail=f"Local movie file not found: {movie_path}")

    segments = req.script_json.get("segments") if isinstance(req.script_json, dict) else None
    if not isinstance(segments, list) or len(segments) == 0:
        raise HTTPException(status_code=400, detail="script_json.segments must be a non-empty list")

    job_id = str(uuid.uuid4())[:8]
    video_id = os.path.splitext(os.path.basename(movie_path))[0]
    target_lang = (req.target_language or "english").lower()
    job_dir = os.path.join("temp", video_id)
    os.makedirs(job_dir, exist_ok=True)
    # Clear stale TTS/audio/render caches so a new pasted JSON never reuses old segment WAVs
    for stale_dir in ("segments", "resampled_wavs"):
        sd_path = os.path.join(job_dir, stale_dir)
        if os.path.isdir(sd_path):
            shutil.rmtree(sd_path, ignore_errors=True)
    for stale_file in (
        "narrator_audio_track.wav",
        "narrator_mixed_audio.wav",
        "video_only.mp4",
        "mixed_temp.mp4",
        "subtitles.ass",
        "subtitles.srt",
    ):
        sf_path = os.path.join(job_dir, stale_file)
        if os.path.exists(sf_path):
            try:
                os.remove(sf_path)
            except OSError:
                pass
    os.makedirs(os.path.join(job_dir, "segments"), exist_ok=True)

    output_folder = os.path.join("output", video_id)
    os.makedirs(output_folder, exist_ok=True)
    final_output = os.path.join(output_folder, f"{video_id}_final.mp4")
    metadata_output = os.path.join(output_folder, f"{video_id}_metadata.json")
    script_path = os.path.join(job_dir, f"{video_id}_audio_{target_lang}_transcript.json")

    with open(script_path, "w", encoding="utf-8") as sf:
        json.dump(segments, sf, indent=4, ensure_ascii=False)

    video_meta = req.script_json.get("video_meta") or {}
    title_opts = video_meta.get("video_title_options") or []
    movie_title = video_meta.get("movie_title", "")
    genre = video_meta.get("genre", "")
    hook_line = video_meta.get("hook_line", "")
    meta_payload = {
        "movie_title": movie_title,
        "title": title_opts[0] if title_opts else (f"{movie_title} Recap" if movie_title else f"Movie Recap - {video_id}"),
        "description": f"{hook_line}\n\n🎬 Movie: {movie_title}\n🎭 Genre: {genre}".strip(),
        "keywords": [k for k in [movie_title, f"{movie_title} recap", genre, "movie recap", "movie explained"] if k],
        "video_meta": video_meta,
    }
    with open(metadata_output, "w", encoding="utf-8") as mf:
        json.dump(meta_payload, mf, indent=4, ensure_ascii=False)

    key_manager = ApiKeyManager()
    groq_api_key = key_manager.get_next_key()
    default_webhook = (
        "http://localhost:5678/webhook/hindi-recap-complete"
        if target_lang == "hindi"
        else "http://localhost:5678/webhook/video-complete"
    )
    chosen_webhook = req.webhook_url or default_webhook
    if target_lang == "hindi" and chosen_webhook.rstrip("/").endswith("/webhook/video-complete"):
        chosen_webhook = "http://localhost:5678/webhook/hindi-recap-complete"
    video_req = VideoRequest(
        url=movie_path,
        target_language=target_lang,
        channel_type="full_movie",
        webhook_url=chosen_webhook,
        watermark=req.watermark,
        textWatermark=req.textWatermark,
        burn_subtitles=req.burn_subtitles,
        hide_bottom_subs=req.hide_bottom_subs,
        pause_for_review=False,
    )
    req_dict = video_req.model_dump() if hasattr(video_req, "model_dump") else video_req.dict()
    state = {
        "job_id": job_id,
        "video_id": video_id,
        "channel_type": "full_movie",
        "target_lang": target_lang,
        "script_path": os.path.abspath(script_path),
        "job_dir": os.path.abspath(job_dir),
        "video_path": os.path.abspath(movie_path),
        "final_output": os.path.abspath(final_output),
        "metadata_output": os.path.abspath(metadata_output),
        "output_folder": os.path.abspath(output_folder),
        "url": movie_path,
        "groq_api_key": groq_api_key,
        "request": req_dict,
    }
    pending_jobs[job_id] = state
    with open(os.path.join(job_dir, "job_state.json"), "w", encoding="utf-8") as jsf:
        json.dump(state, jsf, indent=2)

    # Preflight check for music & sfx stems referenced in segments
    audio_warnings = []
    exts = (".wav", ".mp3", ".m4a", ".ogg")
    backend_dir = os.path.dirname(os.path.abspath(__file__))
    music_dirs = [d for d in (os.path.join(backend_dir, "assets", "music"), os.path.join(backend_dir, "backend", "assets", "music")) if os.path.isdir(d)]
    sfx_dirs = [d for d in (os.path.join(backend_dir, "assets", "sfx"), os.path.join(backend_dir, "backend", "assets", "sfx")) if os.path.isdir(d)]
    referenced_music = sorted({s.get("music") for s in segments if s.get("music") and s.get("music") != "none"})
    referenced_sfx = sorted({s.get("sfx") for s in segments if s.get("sfx") and s.get("sfx") != "none"})
    missing_music = [
        m for m in referenced_music
        if not any(os.path.exists(os.path.join(d, f"{m}{e}")) for d in music_dirs for e in exts)
    ]
    missing_sfx = [
        x for x in referenced_sfx
        if not any(
            os.path.exists(os.path.join(d, f"{alt}{e}"))
            for d in sfx_dirs
            for alt in ([x, "woosh"] if x == "whoosh" else [x])
            for e in exts
        )
    ]
    if missing_music:
        audio_warnings.append(f"Missing music stems in backend/assets/music/ (will use fallback if available): {', '.join(missing_music)}")
    if missing_sfx:
        audio_warnings.append(f"Missing SFX stems in backend/assets/sfx/: {', '.join(missing_sfx)}")
    for aw in audio_warnings:
        print(f"  [Preflight Warning] {aw}")

    job_status[job_id] = "Generating audio & cutting clips from pasted JSON..."
    background_tasks.add_task(execute_resume_pipeline, job_id, state)
    return {"status": "started", "job_id": job_id, "audio_warnings": audio_warnings}

def apply_watermarks_to_ffmpeg(stream, watermark_path, settings: WatermarkSettings, main_w="main_w", main_h="main_h"):
    """Helper to apply the watermark to an ffmpeg video stream at multiple corners."""
    import ffmpeg
    if not settings:
        return stream
        
    corners = {
        "topLeft": settings.topLeft,
        "topRight": settings.topRight,
        "bottomLeft": settings.bottomLeft,
        "bottomRight": settings.bottomRight
    }
    
    enabled_corners = [(pos, corner) for pos, corner in corners.items() if corner and corner.enabled]
    if not enabled_corners:
        return stream
        
    wm_input = ffmpeg.input(watermark_path, loop=1)
    # If multiple corners are enabled, we must split the input to avoid graph deduping errors
    splits = wm_input.split() if len(enabled_corners) > 1 else [wm_input]
    
    for i, (position, corner) in enumerate(enabled_corners):
        wm = splits[i].filter('scale', w=corner.size, h='-1')
        
        # Determine coordinates
        if position == "topLeft":
            x = corner.offsetX
            y = corner.offsetY
        elif position == "topRight":
            x = f"{main_w}-overlay_w-{corner.offsetX}"
            y = corner.offsetY
        elif position == "bottomLeft":
            x = corner.offsetX
            y = f"{main_h}-overlay_h-{corner.offsetY}"
        elif position == "bottomRight":
            x = f"{main_w}-overlay_w-{corner.offsetX}"
            y = f"{main_h}-overlay_h-{corner.offsetY}"
            
        stream = ffmpeg.overlay(stream, wm, x=x, y=y, shortest=1)
        
    return stream

@app.post("/api/snapshot")
def generate_snapshot(request: SnapshotRequest):
    import base64
    import tempfile
    
    is_local_file = os.path.exists(request.url) and os.path.isfile(request.url)
    
    if is_local_file:
        video_path = request.url
    else:
        video_id_match = re.search(r"(?:v=|\/)([0-9A-Za-z_-]{11}).*", request.url)
        if not video_id_match:
            return {"error": "Invalid YouTube URL or Local File"}
        video_id = video_id_match.group(1)
        
        video_path = f"temp/videos/{video_id}.mp4"
        # Check if video is already fully downloaded
        if not os.path.exists(video_path) or os.path.getsize(video_path) < 1024 * 1024:
            # Check if an active download is currently in progress (.part file)
            part_files = [f for f in os.listdir("temp/videos") if f.startswith(f"{video_id}.") and f.endswith(".part")] if os.path.exists("temp/videos") else []
            if part_files:
                return {"error": "Video download is currently in progress. Please wait a moment before generating a preview snapshot."}

            os.makedirs("temp/videos", exist_ok=True)
            downloader = YouTubeDownloader(output_dir="temp/videos")
            try:
                video_path = downloader.download(request.url)
            except Exception as e:
                return {"error": f"Failed to download video: {str(e)}"}
            
    channel_type = getattr(request, 'channel_type', 'movie_recap').lower()
    if channel_type == "thriller_story":
        watermark_path = "/Users/kedarbhokare/Desktop/code/ytstoryhindiautomation/backend/intro/watermark thriller.png"
        text_watermark_path = "/Users/kedarbhokare/Desktop/code/ytstoryhindiautomation/backend/intro/textWatermark_thriller.png"
    else:
        watermark_path = "/Users/kedarbhokare/Desktop/code/ytstoryhindiautomation/backend/intro/watermark.png"
        text_watermark_path = "/Users/kedarbhokare/Desktop/code/ytstoryhindiautomation/backend/intro/textWatermark.png"
    
    try:
        # Determine duration to safely seek without hitting EOF
        try:
            probe = ffmpeg.probe(video_path)
            duration = float(probe.get('format', {}).get('duration', 0))
        except:
            duration = 0

        if duration > 70:
            seek_time = "00:01:00"
        elif duration > 5:
            seek_time = str(max(1, int(duration / 2)))
        else:
            seek_time = "0"

        # Extract 1 frame at safe seek position
        vid = ffmpeg.input(video_path, ss=seek_time).video
        
        # Scale to match the final video rendering dimensions (1280x720) 
        # so the X/Y coordinates in the snapshot exactly match the final video!
        vid = vid.filter("scale", 1280, 720).filter("setsar", 1)
        
        # Apply watermarks
        out_stream = apply_watermarks_to_ffmpeg(vid, watermark_path, request.watermark)
        out_stream = apply_watermarks_to_ffmpeg(out_stream, text_watermark_path, request.textWatermark)
        
        # Output to temp file
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
            tmp_path = tmp.name
            
        out_stream = out_stream.output(tmp_path, vframes=1, format='image2', vcodec='mjpeg', loglevel='error')
        ffmpeg.run(out_stream, overwrite_output=True)
        
        with open(tmp_path, "rb") as img_file:
            encoded_string = base64.b64encode(img_file.read()).decode('utf-8')
            
        os.remove(tmp_path)
        return {"image": f"data:image/jpeg;base64,{encoded_string}"}
        
    except ffmpeg.Error as e:
        err = e.stderr.decode('utf8') if e.stderr else str(e)
        return {"error": f"FFmpeg error: {err}"}
    except Exception as e:
        return {"error": str(e)}

class TestImageRequest(BaseModel):
    prompt: Optional[str] = None

@app.post("/api/test-generate-image")
def test_generate_image(request: Optional[TestImageRequest] = None):
    import random
    import urllib.request
    import json
    
    api_key = os.getenv("CLOUDFARE_API_KEY")
    account_id = os.getenv("CLOUDFLARE_ACCOUNT_ID")
    
    if not api_key:
        return {"error": "CLOUDFARE_API_KEY is not set in backend/.env"}
        
    # Auto-discover Account ID if not set
    if not account_id:
        try:
            req_acc = urllib.request.Request(
                "https://api.cloudflare.com/client/v4/accounts",
                headers={"Authorization": f"Bearer {api_key}"}
            )
            with urllib.request.urlopen(req_acc, timeout=10) as resp:
                acc_data = json.loads(resp.read().decode('utf-8'))
                if acc_data.get("result"):
                    account_id = acc_data["result"][0]["id"]
        except Exception as e:
            return {"error": f"Failed to retrieve Cloudflare Account ID: {str(e)}"}
            
    if not account_id:
        return {"error": "Could not determine Cloudflare Account ID."}
        
    random_prompts = [
        "A cinematic moody 35mm film still of a dark abandoned police station at night, rain, neon reflection, 4k",
        "A suspenseful thriller scene, mysterious detective examining evidence under a desk lamp, noir style, 8k",
        "A hyper-realistic aerial view of a misty ancient mountain temple shrouded in fog, photorealistic, cinematic",
        "A retro 80s movie poster style scene, dramatic lighting, synthwave aesthetic, high detail, masterpiece",
        "An eerie empty interrogation room with single spotlight on a metal chair, cinematic atmosphere, 4k"
    ]
    
    selected_prompt = (request.prompt if request and request.prompt else random.choice(random_prompts)).strip()
    
    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/@cf/black-forest-labs/flux-1-schnell"
    payload = json.dumps({"prompt": selected_prompt}).encode("utf-8")
    
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        },
        method="POST"
    )
    
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            data = json.loads(resp.read().decode('utf-8'))
            if not data.get("success"):
                return {"error": f"Cloudflare API error: {data.get('errors')}"}
            
            image_b64 = data["result"]["image"]
            return {
                "status": "success",
                "prompt": selected_prompt,
                "image": f"data:image/jpeg;base64,{image_b64}"
            }
    except Exception as e:
        return {"error": f"Failed to call Cloudflare API: {str(e)}"}


# ─────────────────────────────────────────────────────────────────────────────
# VIRAL CLIP GENERATOR (ViralLoop Channel Pipeline)
# ─────────────────────────────────────────────────────────────────────────────

from core.downloader import extract_video_id

viral_jobs = {}

class ViralVideoInfoRequest(BaseModel):
    url: str

class ViralProcessRequest(BaseModel):
    url: str
    target_clips: int = 5

@app.post("/api/viral-clips/video-info")
def get_viral_video_info(request: ViralVideoInfoRequest):
    url = (request.url or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="Please enter a YouTube video URL.")

    if "results?" in url or "search_query=" in url:
        raise HTTPException(
            status_code=400,
            detail="You entered a YouTube search results link. Please open any specific video from the search results, then copy and paste its watch link (e.g. https://www.youtube.com/watch?v=...)."
        )

    vid_id = extract_video_id(url)
    if not vid_id or len(vid_id) != 11:
        raise HTTPException(status_code=400, detail="Invalid YouTube URL. Please provide a valid watch, share, or shorts link (e.g. https://www.youtube.com/watch?v=...).")

    try:
        downloader = YouTubeDownloader(output_dir="temp/videos")
        meta = downloader.extract_metadata(url)
        
        # Check transcript cache
        job_dir = os.path.join("temp", f"viral_{meta['video_id']}")
        transcript_file = os.path.join(job_dir, f"{meta['video_id']}_transcript.json")
        meta["has_transcript_cached"] = os.path.exists(transcript_file)

        # Detect Hindi / non-Tier-1 content
        v_title = meta.get("title", "")
        v_uploader = meta.get("uploader", "") or meta.get("channel", "")
        v_tags = " ".join(meta.get("tags", []) or [])
        v_combined = f"{v_title} {v_uploader} {v_tags}".lower()

        is_hindi = bool(re.search(r'[\u0900-\u097F]', f"{v_title} {v_uploader}"))
        hindi_signals = [
            "carryminati", "fukra insaan", "triggered insaan", "round2hell",
            "bb ki vines", "ashish chanchlani", "mortal", "scout", "techno gamerz",
            "total gaming", "sourav joshi", "mythpat", "hindi", "pranking your favourite youtubers"
        ]
        if any(h in v_combined for h in hindi_signals):
            is_hindi = True

        if is_hindi:
            meta["language_warning"] = "⚠️ Hindi / Non-Tier-1 Content Detected: This video appears to be from a South Asian/Hindi creator. Your channel profile is set to English Tier-1 content (US, UK, CA, AU). Clips from this video may not match your Tier-1 English strategy."
        else:
            meta["language_warning"] = None
        
        return {
            "status": "success",
            "metadata": meta
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch video information: {str(e)}")

def execute_viral_pipeline(job_id: str, url: str, video_id: str):
    try:
        job_dir = os.path.join("temp", f"viral_{video_id}")
        os.makedirs(job_dir, exist_ok=True)
        
        # Step 1: Video Download
        viral_jobs[job_id]["step"] = "downloading"
        viral_jobs[job_id]["message"] = "Checking video cache and downloading YouTube video..."
        video_path = f"temp/videos/{video_id}.mp4"
        
        if os.path.exists(video_path) and os.path.getsize(video_path) >= 1024 * 1024:
            viral_jobs[job_id]["message"] = "Video found in cache. Skipping download."
            print(f"[{job_id}] Video found in cache: {video_path}")
        else:
            downloader = YouTubeDownloader(output_dir="temp/videos")
            video_path = downloader.download(url)
            print(f"[{job_id}] Video downloaded to: {video_path}")
            
        viral_jobs[job_id]["video_path"] = video_path
        
        # Step 2: Extract Audio
        viral_jobs[job_id]["step"] = "extracting_audio"
        viral_jobs[job_id]["message"] = "Extracting high-clarity audio for analysis..."
        raw_audio_path = os.path.join(job_dir, f"{video_id}_audio.mp3")
        
        if os.path.exists(raw_audio_path) and os.path.getsize(raw_audio_path) > 1024:
            viral_jobs[job_id]["message"] = "Extracted audio found in cache. Skipping extraction."
        else:
            extractor = AudioExtractor(output_dir=job_dir)
            raw_audio_path = extractor.extract_audio(video_path)
            
        viral_jobs[job_id]["audio_path"] = raw_audio_path
        
        # Step 3: Fetch & Merge Transcript
        viral_jobs[job_id]["step"] = "transcribing"
        viral_jobs[job_id]["message"] = "Fetching timestamped captions & grouping into complete thoughts..."
        transcript_path = os.path.join(job_dir, f"{video_id}_transcript.json")
        
        key_mgr = ApiKeyManager()
        groq_api_key = key_mgr.get_next_key() or os.environ.get("GROQ_API_KEY")
        transcriber = Transcriber(output_dir=job_dir, api_key=groq_api_key)
        
        segments = transcriber.fetch_or_transcribe(url=url, audio_path=raw_audio_path)
        if not segments:
            raise Exception("Unable to retrieve speech transcript. Neither YouTube subtitles nor AI audio transcription could detect dialogue.")
            
        merged_segments = transcriber._smart_rule_based_merge(segments)
        with open(transcript_path, "w", encoding="utf-8") as f:
            json.dump(merged_segments, f, indent=2, ensure_ascii=False)
            
        viral_jobs[job_id]["transcript_path"] = transcript_path
        viral_jobs[job_id]["total_segments"] = len(merged_segments)
        viral_jobs[job_id]["step"] = "ready_for_clipping"
        viral_jobs[job_id]["message"] = f"Video and transcript ready! Extracted {len(merged_segments)} sentence segments."
        viral_jobs[job_id]["status"] = "completed"
        
    except Exception as e:
        print(f"[{job_id}] Pipeline error: {e}")
        viral_jobs[job_id]["status"] = "error"
        viral_jobs[job_id]["message"] = str(e)

@app.post("/api/viral-clips/process")
def process_viral_clips(request: ViralProcessRequest, background_tasks: BackgroundTasks):
    url = (request.url or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="Please enter a YouTube video URL.")
        
    vid_id = extract_video_id(url)
    if not vid_id:
        raise HTTPException(status_code=400, detail="Invalid YouTube URL.")
        
    import uuid
    job_id = f"viral_{vid_id}_{str(uuid.uuid4())[:6]}"
    
    viral_jobs[job_id] = {
        "job_id": job_id,
        "video_id": vid_id,
        "url": url,
        "status": "in_progress",
        "step": "started",
        "message": "Initializing viral clip extraction workflow...",
        "created_at": time.time()
    }
    
    background_tasks.add_task(execute_viral_pipeline, job_id, url, vid_id)
    return {"status": "started", "job_id": job_id, "video_id": vid_id}

@app.get("/api/viral-clips/status/{job_id}")
def get_viral_clip_status(job_id: str):
    if job_id not in viral_jobs:
        raise HTTPException(status_code=404, detail=f"No viral clip job found with ID {job_id}")
    return viral_jobs[job_id]


# ─────────────────────────────────────────────────────────────────────────────
# VIRAL MOMENT DETECTION & AI SMART CROP RENDERING ENDPOINTS
# ─────────────────────────────────────────────────────────────────────────────

from core.viral_moment_detector import ViralMomentDetector
from core.smart_crop import SmartCropEngine, SmartCropConfig
from core.editorial_reviewer import EditorialReviewer

def _get_base_dirs():
    """Returns absolute paths for temp and output directories regardless of cwd."""
    backend_dir = os.path.dirname(os.path.abspath(__file__))
    temp_dir = os.path.join(backend_dir, "temp")
    out_dir = os.path.join(backend_dir, "output")
    os.makedirs(temp_dir, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)
    return temp_dir, out_dir

def _find_source_video(temp_dir: str, video_id: str) -> Optional[str]:
    for base in [os.path.join(temp_dir, "videos"), "temp/videos", "backend/temp/videos"]:
        for ext in ["mp4", "webm", "mkv"]:
            p = os.path.join(base, f"{video_id}.{ext}")
            if os.path.exists(p) and os.path.getsize(p) >= 1024 * 1024:
                return os.path.abspath(p)
    return None

class ViralDetectRequest(BaseModel):
    video_id: str
    target_clips: int = 4

class ViralRenderRequest(BaseModel):
    video_id: str
    clip_id: str
    start_time: float
    end_time: float
    layout: Optional[str] = "dynamic_smart_crop"

class ViralReviewRequest(BaseModel):
    video_id: str
    clip_id: str

class ViralReviewAllRequest(BaseModel):
    video_id: str

class ViralManualVerdictRequest(BaseModel):
    video_id: str
    clip_id: str
    verdict: str  # "APPROVED" or "REJECTED"

@app.post("/api/viral-clips/detect-moments")
def detect_viral_moments_endpoint(request: ViralDetectRequest):
    video_id = request.video_id.strip()
    temp_dir, _ = _get_base_dirs()
    transcript_path = os.path.join(temp_dir, f"viral_{video_id}", f"{video_id}_transcript.json")
    
    if not os.path.exists(transcript_path):
        # Also check relative fallback
        rel_path = os.path.join("temp", f"viral_{video_id}", f"{video_id}_transcript.json")
        if os.path.exists(rel_path):
            transcript_path = rel_path
        else:
            raise HTTPException(status_code=404, detail=f"Transcript not found for video {video_id}. Please download & transcribe first.")

    moments_file = os.path.join(os.path.dirname(transcript_path), "viral_moments.json")
    detector = ViralMomentDetector()
    try:
        clips = detector.detect_moments(transcript_path, target_clips=request.target_clips)
        with open(moments_file, "w", encoding="utf-8") as f:
            json.dump(clips, f, indent=2)
        return {"status": "success", "video_id": video_id, "clips": clips}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to detect viral moments: {str(e)}")

@app.get("/api/viral-clips/moments/{video_id}")
def get_viral_moments_endpoint(video_id: str):
    temp_dir, out_dir = _get_base_dirs()
    moments_file = os.path.join(temp_dir, f"viral_{video_id}", "viral_moments.json")
    if not os.path.exists(moments_file):
        rel_moments = os.path.join("temp", f"viral_{video_id}", "viral_moments.json")
        if os.path.exists(rel_moments):
            moments_file = rel_moments
        else:
            return {"video_id": video_id, "clips": []}

    try:
        with open(moments_file, "r", encoding="utf-8") as f:
            clips = json.load(f)

        # Load editorial reviews if available
        reviews_file = os.path.join(temp_dir, f"viral_{video_id}", "editorial_reviews.json")
        editorial_reviews = {}
        if os.path.exists(reviews_file):
            try:
                with open(reviews_file, "r", encoding="utf-8") as rf:
                    editorial_reviews = json.load(rf)
            except Exception:
                editorial_reviews = {}

        clip_dir = os.path.join(out_dir, "viral_clips", video_id)
        for c in clips:
            cid = c.get("clip_id")
            mp4_path = os.path.join(clip_dir, f"{cid}.mp4")
            c["rendered"] = os.path.exists(mp4_path) and os.path.getsize(mp4_path) > 1024
            c["video_url"] = f"/output/viral_clips/{video_id}/{cid}.mp4" if c["rendered"] else None
            c["editorial_review"] = editorial_reviews.get(cid, None)

        return {"video_id": video_id, "clips": clips}
    except Exception as e:
        return {"video_id": video_id, "clips": [], "error": str(e)}

@app.post("/api/viral-clips/render-clip")
def render_viral_clip_endpoint(request: ViralRenderRequest):
    video_id = request.video_id.strip()
    temp_dir, out_dir = _get_base_dirs()
    
    src_video = _find_source_video(temp_dir, video_id)
    if not src_video:
        raise HTTPException(status_code=404, detail=f"Source video for {video_id} not found in temp/videos.")

    clip_out_dir = os.path.join(out_dir, "viral_clips", video_id)
    os.makedirs(clip_out_dir, exist_ok=True)
    output_path = os.path.join(clip_out_dir, f"{request.clip_id}.mp4")

    engine = SmartCropEngine()
    duration = max(1.0, request.end_time - request.start_time)
    
    try:
        report = engine.process_clip(
            source_path=src_video,
            output_path=output_path,
            clip_id=request.clip_id,
            start_time=request.start_time,
            duration=duration,
            preferred_layout=request.layout or "dynamic_smart_crop"
        )

        if report.render_status != "completed":
            raise HTTPException(status_code=500, detail=f"Rendering failed: {report.error}")

        return {
            "status": "completed",
            "video_id": video_id,
            "clip_id": request.clip_id,
            "video_url": f"/output/viral_clips/{video_id}/{request.clip_id}.mp4",
            "report": report.to_dict()
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Render error: {str(e)}")

@app.post("/api/viral-clips/review-clip")
def review_viral_clip_endpoint(request: ViralReviewRequest):
    video_id = request.video_id.strip()
    clip_id = request.clip_id.strip()
    temp_dir, _ = _get_base_dirs()

    # 1. Load moments to get target clip metadata
    moments_file = os.path.join(temp_dir, f"viral_{video_id}", "viral_moments.json")
    if not os.path.exists(moments_file):
        raise HTTPException(status_code=404, detail=f"No moments found for video {video_id}. Run moment detection first.")

    with open(moments_file, "r", encoding="utf-8") as f:
        clips = json.load(f)

    target_clip = next((c for c in clips if c.get("clip_id") == clip_id), None)
    if not target_clip:
        raise HTTPException(status_code=404, detail=f"Clip {clip_id} not found in moments.")

    # 2. Extract transcript excerpt for context
    transcript_path = os.path.join(temp_dir, f"viral_{video_id}", f"{video_id}_transcript.json")
    transcript_text = ""
    if os.path.exists(transcript_path):
        try:
            with open(transcript_path, "r", encoding="utf-8") as tf:
                segs = json.load(tf)
                st = target_clip.get("start_time", 0.0) - 15.0
                en = target_clip.get("end_time", 0.0) + 15.0
                context_segs = [s.get("text", "") for s in segs if not (s.get("end", 0) < st or s.get("start", 0) > en)]
                transcript_text = " ".join(context_segs)
        except Exception as e:
            print(f"[Review] Could not load transcript context: {e}")

    if not transcript_text:
        transcript_text = target_clip.get("reason", "") + " " + target_clip.get("hook", "")

    # 3. Visual Keyframe verification
    src_video = _find_source_video(temp_dir, video_id)
    keyframe_dir = os.path.join(temp_dir, f"viral_{video_id}", "keyframes", clip_id)
    os.makedirs(keyframe_dir, exist_ok=True)

    # 4. Run Review
    reviewer = EditorialReviewer()
    review = reviewer.review_clip(
        clip=target_clip,
        transcript_context=transcript_text,
        source_video_path=src_video,
        keyframe_dir=keyframe_dir
    )

    # 5. Save in editorial_reviews.json
    reviews_file = os.path.join(temp_dir, f"viral_{video_id}", "editorial_reviews.json")
    existing_reviews = {}
    if os.path.exists(reviews_file):
        try:
            with open(reviews_file, "r", encoding="utf-8") as rf:
                existing_reviews = json.load(rf)
        except Exception:
            existing_reviews = {}

    # Preserve existing user_verdict if present
    if clip_id in existing_reviews and existing_reviews[clip_id].get("user_verdict"):
        review["user_verdict"] = existing_reviews[clip_id]["user_verdict"]

    existing_reviews[clip_id] = review
    with open(reviews_file, "w", encoding="utf-8") as rf:
        json.dump(existing_reviews, rf, indent=2)

    return {
        "status": "success",
        "video_id": video_id,
        "clip_id": clip_id,
        "review": review
    }

@app.post("/api/viral-clips/review-all")
def review_all_viral_clips_endpoint(request: ViralReviewAllRequest):
    video_id = request.video_id.strip()
    temp_dir, _ = _get_base_dirs()

    moments_file = os.path.join(temp_dir, f"viral_{video_id}", "viral_moments.json")
    if not os.path.exists(moments_file):
        raise HTTPException(status_code=404, detail=f"No moments found for video {video_id}.")

    with open(moments_file, "r", encoding="utf-8") as f:
        clips = json.load(f)

    transcript_path = os.path.join(temp_dir, f"viral_{video_id}", f"{video_id}_transcript.json")
    segs = []
    if os.path.exists(transcript_path):
        try:
            with open(transcript_path, "r", encoding="utf-8") as tf:
                segs = json.load(tf)
        except Exception:
            pass

    src_video = _find_source_video(temp_dir, video_id)
    reviewer = EditorialReviewer()

    reviews_file = os.path.join(temp_dir, f"viral_{video_id}", "editorial_reviews.json")
    existing_reviews = {}
    if os.path.exists(reviews_file):
        try:
            with open(reviews_file, "r", encoding="utf-8") as rf:
                existing_reviews = json.load(rf)
        except Exception:
            existing_reviews = {}

    for c in clips:
        cid = c.get("clip_id")
        st = c.get("start_time", 0.0) - 15.0
        en = c.get("end_time", 0.0) + 15.0
        context_segs = [s.get("text", "") for s in segs if not (s.get("end", 0) < st or s.get("start", 0) > en)]
        transcript_text = " ".join(context_segs) or (c.get("reason", "") + " " + c.get("hook", ""))

        keyframe_dir = os.path.join(temp_dir, f"viral_{video_id}", "keyframes", cid)
        rev = reviewer.review_clip(c, transcript_text, source_video_path=src_video, keyframe_dir=keyframe_dir)
        if cid in existing_reviews and existing_reviews[cid].get("user_verdict"):
            rev["user_verdict"] = existing_reviews[cid]["user_verdict"]
        existing_reviews[cid] = rev

    with open(reviews_file, "w", encoding="utf-8") as rf:
        json.dump(existing_reviews, rf, indent=2)

    return {
        "status": "success",
        "video_id": video_id,
        "reviews": existing_reviews
    }

@app.post("/api/viral-clips/manual-verdict")
def set_manual_editorial_verdict(request: ViralManualVerdictRequest):
    video_id = request.video_id.strip()
    clip_id = request.clip_id.strip()
    verdict = request.verdict.strip().upper()
    if verdict not in ["APPROVED", "REJECTED", "RESET"]:
        raise HTTPException(status_code=400, detail="Verdict must be APPROVED, REJECTED, or RESET")

    temp_dir, _ = _get_base_dirs()
    reviews_file = os.path.join(temp_dir, f"viral_{video_id}", "editorial_reviews.json")
    existing_reviews = {}
    if os.path.exists(reviews_file):
        try:
            with open(reviews_file, "r", encoding="utf-8") as rf:
                existing_reviews = json.load(rf)
        except Exception:
            existing_reviews = {}

    if clip_id not in existing_reviews:
        existing_reviews[clip_id] = {
            "clip_id": clip_id,
            "status": verdict if verdict != "RESET" else "NEEDS_REVIEW",
            "overall_score": 80 if verdict == "APPROVED" else 40,
            "user_verdict": None if verdict == "RESET" else verdict
        }
    else:
        existing_reviews[clip_id]["user_verdict"] = None if verdict == "RESET" else verdict

    with open(reviews_file, "w", encoding="utf-8") as rf:
        json.dump(existing_reviews, rf, indent=2)

    return {
        "status": "success",
        "video_id": video_id,
        "clip_id": clip_id,
        "review": existing_reviews[clip_id]
    }


# ─────────────────────────────────────────────────────────────
# CAMPAIGN INTELLIGENCE: MODELS & SERVICES
# ─────────────────────────────────────────────────────────────
from core.campaign_intelligence import (
    CampaignAnalyzer,
    CampaignRepository,
    ChannelProfile,
    CampaignRecord
)
from core.campaign_intelligence.footage_resolver import CampaignFootageResolver
from core.campaign_intelligence.guidelines_parser import GuidelinesParser
from publishing.youtube_publisher import YouTubePublisher

campaign_repo = CampaignRepository()
campaign_analyzer = CampaignAnalyzer()
campaign_footage_resolver = CampaignFootageResolver()
guidelines_parser = GuidelinesParser()
youtube_publisher = YouTubePublisher()

class CampaignAnalyzeRequest(BaseModel):
    brief: str
    title: Optional[str] = None
    source_platform: Optional[str] = "Content Rewards"
    campaign_url: Optional[str] = None

class CampaignSaveRequest(BaseModel):
    campaign: Dict[str, Any]

class CampaignVerdictRequest(BaseModel):
    verdict: str  # APPROVED, REJECTED, RESET
    reason: Optional[str] = None

class CampaignMetadataUpdateRequest(BaseModel):
    posting_metadata: Dict[str, Any]


@app.get("/api/campaigns/channel-profile")
def get_channel_profile_endpoint():
    profile = campaign_repo.get_channel_profile()
    return {"status": "success", "profile": profile.model_dump()}

@app.put("/api/campaigns/channel-profile")
def update_channel_profile_endpoint(profile_data: Dict[str, Any]):
    try:
        profile = ChannelProfile(**profile_data)
        saved = campaign_repo.save_channel_profile(profile)
        return {"status": "success", "profile": saved.model_dump()}
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid profile data: {str(e)}")

@app.post("/api/campaigns/analyze")
def analyze_campaign_endpoint(request: CampaignAnalyzeRequest):
    brief = request.brief.strip()
    if not brief:
        raise HTTPException(status_code=400, detail="Campaign brief cannot be empty.")

    profile = campaign_repo.get_channel_profile()
    try:
        existing = campaign_repo.find_duplicate(
            raw_brief=brief,
            title=request.title,
            campaign_url=request.campaign_url
        )
        is_dup = existing is not None

        record = campaign_analyzer.analyze_campaign(
            raw_brief=brief,
            title=request.title,
            source_platform=request.source_platform or "Content Rewards",
            campaign_url=request.campaign_url,
            channel_profile=profile
        )

        return {
            "status": "success",
            "campaign": record.model_dump(),
            "is_duplicate": is_dup,
            "existing_campaign": existing.model_dump() if existing else None
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Campaign analysis failed: {str(e)}")

@app.post("/api/campaigns/save")
def save_campaign_endpoint(request: CampaignSaveRequest):
    try:
        record = CampaignRecord(**request.campaign)
        saved = campaign_repo.save(record)
        return {"status": "success", "campaign": saved.model_dump()}
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to save campaign: {str(e)}")

@app.get("/api/campaigns")
def list_campaigns_endpoint(
    status: Optional[str] = "ALL",
    platform: Optional[str] = None,
    search: Optional[str] = None
):
    campaigns = campaign_repo.list(status=status, platform=platform, search=search)
    return {
        "status": "success",
        "total": len(campaigns),
        "campaigns": [c.model_dump() for c in campaigns]
    }

@app.get("/api/campaigns/{campaign_id}")
def get_campaign_endpoint(campaign_id: str):
    record = campaign_repo.get(campaign_id)
    if not record:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    return {"status": "success", "campaign": record.model_dump()}

@app.post("/api/campaigns/{campaign_id}/verdict")
def set_campaign_verdict_endpoint(campaign_id: str, request: CampaignVerdictRequest):
    updated = campaign_repo.update_verdict(campaign_id, request.verdict, request.reason)
    if not updated:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    return {"status": "success", "campaign": updated.model_dump()}

@app.put("/api/campaigns/{campaign_id}/metadata")
def update_campaign_metadata_endpoint(campaign_id: str, request: CampaignMetadataUpdateRequest):
    updated = campaign_repo.update_metadata(campaign_id, request.posting_metadata)
    if not updated:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    return {"status": "success", "campaign": updated.model_dump()}

@app.post("/api/campaigns/{campaign_id}/reanalyze")
def reanalyze_campaign_endpoint(campaign_id: str):
    record = campaign_repo.get(campaign_id)
    if not record:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    profile = campaign_repo.get_channel_profile()
    reanalyzed = campaign_analyzer.analyze_campaign(
        raw_brief=record.raw_brief,
        title=record.title,
        source_platform=record.source_platform,
        campaign_url=record.campaign_url,
        channel_profile=profile
    )
    reanalyzed.campaign_id = record.campaign_id
    if record.manual_override:
        reanalyzed.manual_override = True
        reanalyzed.manual_verdict = record.manual_verdict
        reanalyzed.manual_override_reason = record.manual_override_reason
        reanalyzed.status = record.manual_verdict

    saved = campaign_repo.save(reanalyzed)
    return {"status": "success", "campaign": saved.model_dump()}

@app.post("/api/campaigns/{campaign_id}/archive")
def archive_campaign_endpoint(campaign_id: str):
    success = campaign_repo.archive(campaign_id)
    if not success:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    return {"status": "success", "message": "Campaign archived."}

@app.get("/api/campaigns/{campaign_id}/footage")
def get_campaign_footage_endpoint(campaign_id: str):
    record = campaign_repo.get(campaign_id)
    if not record:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    try:
        footage_data = campaign_footage_resolver.resolve_footage(record)
        return {"status": "success", "footage": footage_data}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to resolve campaign footage: {str(e)}")


class CampaignGuidelinesIngestRequest(BaseModel):
    guidelines_text: str
    guidelines_urls: Optional[List[str]] = None
    guidelines_url: Optional[str] = None


@app.post("/api/campaigns/{campaign_id}/guidelines")
def ingest_campaign_guidelines_endpoint(campaign_id: str, request: CampaignGuidelinesIngestRequest):
    record = campaign_repo.get(campaign_id)
    if not record:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    
    text = request.guidelines_text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Guidelines text cannot be empty.")
        
    try:
        urls = list(request.guidelines_urls or [])
        if request.guidelines_url and request.guidelines_url not in urls:
            urls.append(request.guidelines_url)

        parsed = guidelines_parser.parse_guidelines(text, urls)
        if "error" in parsed:
            raise HTTPException(status_code=400, detail=parsed["error"])

        # Update posting metadata
        mandatory_cap = parsed.get("mandatory_caption") or parsed.get("caption_template")
        if mandatory_cap:
            record.posting_metadata.caption_template = mandatory_cap
        if parsed.get("required_hashtags") or parsed.get("hashtags"):
            record.posting_metadata.hashtags = parsed.get("required_hashtags") or parsed.get("hashtags")
        if parsed.get("required_mentions"):
            record.posting_metadata.required_mentions = parsed["required_mentions"]
        if parsed.get("critical_rule"):
            record.posting_metadata.other_posting_instructions = [parsed["critical_rule"]]

        # Update content requirements & footage URLs from all reference links
        ref_urls = [r["url"] for r in parsed.get("reference_links", []) if isinstance(r, dict) and "url" in r]
        all_source_urls = list(dict.fromkeys(
            ref_urls +
            urls +
            record.content_requirements.allowed_source_urls
        ))
        record.content_requirements.allowed_source_urls = all_source_urls

        if parsed.get("allowed_platforms"):
            record.eligibility.platforms_targeted = parsed["allowed_platforms"]

        # Store full guidelines metadata breakdown
        record.guidelines_metadata = parsed
        record.updated_at = time.time()

        # Invalidate footage cache so resolver picks up new links immediately
        if campaign_id in campaign_footage_resolver.cache:
            del campaign_footage_resolver.cache[campaign_id]

        saved = campaign_repo.save(record)
        return {
            "status": "success",
            "parsed": parsed,
            "campaign": saved.model_dump()
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to parse guidelines: {str(e)}")


# -------------------------------------------------------------
# PUBLISHING & YOUTUBE SHORTS UPLOAD ENDPOINTS
# -------------------------------------------------------------
class YouTubeUploadRequest(BaseModel):
    video_id: str
    clip_id: str
    title: str
    description: Optional[str] = ""
    tags: Optional[List[str]] = []
    privacy_status: Optional[str] = "unlisted"

@app.get("/api/publishing/youtube/status")
def get_youtube_publishing_status():
    status = youtube_publisher.get_auth_status()
    return {"status": "success", "auth": status}

@app.post("/api/publishing/youtube/connect")
def connect_youtube_channel_endpoint():
    res = youtube_publisher.authenticate_local()
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("message"))
    return {"status": "success", "auth": res}

@app.post("/api/publishing/youtube/upload")
def upload_clip_to_youtube(request: YouTubeUploadRequest):
    candidate_paths = [
        os.path.join("temp", f"viral_{request.video_id}", f"rendered_{request.clip_id}.mp4"),
        os.path.join("temp", f"viral_{request.video_id}", f"{request.clip_id}.mp4"),
        os.path.join("output", request.video_id, f"rendered_{request.clip_id}.mp4"),
        os.path.join("output", request.video_id, f"{request.clip_id}.mp4")
    ]
    video_path = None
    for p in candidate_paths:
        if os.path.exists(p) and os.path.getsize(p) > 1024:
            video_path = p
            break
            
    if not video_path:
        raise HTTPException(
            status_code=404,
            detail=f"Rendered video for clip '{request.clip_id}' not found. Please render the clip first."
        )
        
    try:
        result = youtube_publisher.upload_video(
            video_path=video_path,
            title=request.title,
            description=request.description or "",
            tags=request.tags or [],
            privacy_status=request.privacy_status or "unlisted"
        )
        return {"status": "success", "result": result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))




# -------------------------------------------------------------
# CAMPAIGN DISCOVERY & PLAYWRIGHT SCRAPING ENDPOINTS
# -------------------------------------------------------------
class DiscoveryStartRequest(BaseModel):
    max_campaigns: int = 5
    refresh_existing: bool = False

class DiscoveryExtractUrlRequest(BaseModel):
    campaign_url: str


@app.get("/api/campaign-discovery/status")
def get_campaign_discovery_status_endpoint():
    """Returns the current concurrency and execution status of the discovery service."""
    from campaign_discovery import CampaignDiscoveryService
    return {
        "status": "success",
        "lock": CampaignDiscoveryService.get_run_status()
    }


@app.post("/api/campaign-discovery/start")
def start_campaign_discovery_endpoint(request: DiscoveryStartRequest):
    """Triggers automated Content Rewards campaign discovery and extraction."""
    from campaign_discovery import CampaignDiscoveryService
    if CampaignDiscoveryService.is_busy():
        raise HTTPException(
            status_code=409,
            detail="A campaign discovery run is already in progress. Concurrent runs are rejected to protect the browser profile."
        )
    try:
        with CampaignDiscoveryService(repository=campaign_repo) as service:
            result = service.discover_and_sync(
                max_campaigns=request.max_campaigns,
                refresh_existing=request.refresh_existing
            )
        return result
    except RuntimeError as re:
        raise HTTPException(status_code=409, detail=str(re))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Discovery sync failed: {str(e)}")


@app.post("/api/campaign-discovery/extract")
def extract_single_campaign_endpoint(request: DiscoveryExtractUrlRequest):
    """Extracts and persists a single Content Rewards campaign from its URL."""
    from campaign_discovery import CampaignDiscoveryService
    url = (request.campaign_url or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="Please provide a valid campaign URL.")
    try:
        with CampaignDiscoveryService(repository=campaign_repo) as service:
            result = service.extract_and_save_single_url(url)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Campaign extraction failed: {str(e)}")


@app.get("/api/campaign-discovery/auth-status")
def get_campaign_discovery_auth_status():
    """Checks whether the Content Rewards persistent browser session is authenticated."""
    from campaign_discovery import SessionManager
    try:
        session_mgr = SessionManager()
        status = session_mgr.check_auth_status()
        session_mgr.browser_manager.close()
        return {"status": "success", "session": status}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Auth check failed: {str(e)}")


@app.post("/api/campaign-discovery/manual-login")
def trigger_manual_login_session(timeout_seconds: int = 180):
    """Launches headed Chromium to allow manual user sign-in to Content Rewards."""
    from campaign_discovery import SessionManager
    try:
        session_mgr = SessionManager()
        result = session_mgr.launch_manual_login(timeout_seconds=timeout_seconds)
        return {"status": "success", "login_result": result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Manual login failed: {str(e)}")





# ====================================================
# ENGLISH SHADOWING PIPELINE
# ====================================================
SHADOWING_JOBS_FILE = Path(__file__).resolve().parent / "temp" / "shadowing_jobs.json"


def _load_shadowing_jobs() -> Dict[str, Dict[str, Any]]:
    if SHADOWING_JOBS_FILE.exists():
        try:
            with open(SHADOWING_JOBS_FILE, "r", encoding="utf-8") as f:
                jobs = json.load(f)
            # Any job left in queued/processing on disk lost its worker thread on server restart
            for jid, jdata in jobs.items():
                if isinstance(jdata, dict) and jdata.get("status") in ("queued", "processing"):
                    jdata["status"] = "failed"
                    jdata["status_text"] = "Interrupted by server restart"
                    jdata["error"] = "Backend server restarted while job was in progress. Please re-run generation."
            return jobs
        except Exception:
            pass
    return {}


def _save_shadowing_jobs():
    try:
        SHADOWING_JOBS_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(SHADOWING_JOBS_FILE, "w", encoding="utf-8") as f:
            json.dump(shadowing_jobs, f, indent=2)
    except Exception:
        pass


shadowing_jobs: Dict[str, Dict[str, Any]] = _load_shadowing_jobs()

class ShadowingGenerateRequest(BaseModel):
    script: Dict[str, Any]
    preview: bool = False
    approved_patches: Optional[List[Dict[str, Any]]] = None
    shorts_only: bool = False

class ShadowingVoiceSampleRequest(BaseModel):
    voice: str = "af_bella"
    speed: float = 0.85
    role: Optional[str] = "teacher"
    text: Optional[str] = None

class ShadowingAuditRequest(BaseModel):
    script: Dict[str, Any]

class ShadowingApplyPatchesRequest(BaseModel):
    script: Dict[str, Any]
    patches: List[Dict[str, Any]]

def _run_shadowing_job_worker(job_id: str, script_data: dict, preview: bool, approved_patches: list = None, shorts_only: bool = False):
    try:
        print(f"\n🚀 [Shadowing Job {job_id}] Started (shorts_only={shorts_only}, preview={preview})", flush=True)
        from shadowing_pipeline.core.pipeline import ShadowingVideoPipeline
        from shadowing_pipeline.core.auditor import ShadowingScriptAuditor

        if approved_patches:
            script_data = ShadowingScriptAuditor.apply_patches(script_data, approved_patches)
            shadowing_jobs[job_id]["status_text"] = f"Applied {len(approved_patches)} QA audit patches..."
            _save_shadowing_jobs()
        shadowing_jobs[job_id]["status"] = "processing"
        shadowing_jobs[job_id]["status_text"] = "Rendering Reels / Shorts (1080x1920)..." if shorts_only else "Parsing script & generating audio/timeline..."
        _save_shadowing_jobs()

        def progress_cb(rendered: int, total: int, pct: float):
            shadowing_jobs[job_id]["progress"] = pct
            if shorts_only:
                shadowing_jobs[job_id]["status_text"] = f"Generating Reels: {rendered}/{total} ({pct:.0f}%)"
            else:
                shadowing_jobs[job_id]["status_text"] = f"Rendering frames: {rendered}/{total} ({pct:.0f}%)"
            _save_shadowing_jobs()

        backend_dir = Path(__file__).resolve().parent
        if shorts_only:
            from shadowing_pipeline.core.reels_pipeline import ReelsPipeline

            reels_pipeline = ReelsPipeline()
            results = reels_pipeline.run(
                script_input=script_data,
                output_dir=str(backend_dir / "output" / "reels"),
                auto_upload=(not preview),
                privacy="private",
                progress_callback=progress_cb,
            )
            shadowing_jobs[job_id]["status"] = "completed"
            shadowing_jobs[job_id]["progress"] = 100.0
            shorts_urls = [f"/output/reels/{Path(p).name}" for p in results.get("reels", [])]
            res_dict = {
                "duration": round(sum(results.get("durations", [])), 2),
                "shorts": shorts_urls,
                "is_shorts_only": True,
            }
            if "youtube_url" in results:
                res_dict["youtube_url"] = results["youtube_url"]
            if "youtube_upload" in results:
                res_dict["youtube_upload"] = results["youtube_upload"]
            if "youtube_upload_error" in results:
                res_dict["youtube_upload_error"] = results["youtube_upload_error"]
            shadowing_jobs[job_id]["result"] = res_dict
            _save_shadowing_jobs()
            print(f"🎉 [Shadowing Job {job_id}] Completed Reels!", flush=True)
            return

        pipeline = ShadowingVideoPipeline()
        results = pipeline.run(
            script_input=script_data,
            output_dir=str(backend_dir / "output"),
            preview=preview,
            auto_upload=(not preview),
            privacy="private",
            progress_callback=progress_cb,
        )

        shadowing_jobs[job_id]["status"] = "completed"
        shadowing_jobs[job_id]["progress"] = 100.0

        res_dict = {
            "duration": results.get("duration", 0),
            "shorts": [],
            "is_shorts_only": False,
        }
        if results.get("video"):
            vid_filename = Path(results["video"]).name
            srt_filename = Path(results["srt"]).name
            tl_filename = Path(results["timeline"]).name
            res_dict.update({
                "video_url": f"/output/{vid_filename}",
                "srt_url": f"/output/{srt_filename}",
                "timeline_url": f"/output/{tl_filename}",
                "metadata_url": "/output/video_metadata.json",
                "description_url": "/output/description.txt",
                "tags_url": "/output/tags.txt",
                "chapters_url": "/output/chapters.txt",
            })
        if "youtube_url" in results:
            res_dict["youtube_url"] = results["youtube_url"]
        if "youtube_upload" in results:
            res_dict["youtube_upload"] = results["youtube_upload"]
        if "youtube_upload_error" in results:
            res_dict["youtube_upload_error"] = results["youtube_upload_error"]

        shadowing_jobs[job_id]["result"] = res_dict
        _save_shadowing_jobs()
        print(f"🎉 [Shadowing Job {job_id}] Completed Video!", flush=True)
    except Exception as e:
        print(f"❌ [Shadowing Job {job_id}] Failed: {e}", flush=True)
        shadowing_jobs[job_id]["status"] = "failed"
        shadowing_jobs[job_id]["error"] = str(e)
        _save_shadowing_jobs()


@app.post("/api/shadowing/generate")
def start_shadowing_generation(req: ShadowingGenerateRequest):
    import uuid
    import threading
    job_id = str(uuid.uuid4())[:8]
    shadowing_jobs[job_id] = {
        "job_id": job_id,
        "status": "queued",
        "progress": 0.0,
        "status_text": "Queued",
        "error": None,
        "result": None,
    }
    _save_shadowing_jobs()
    t = threading.Thread(
        target=_run_shadowing_job_worker,
        args=(job_id, req.script, req.preview, req.approved_patches, req.shorts_only),
        daemon=True,
    )
    t.start()
    return {"job_id": job_id, "message": "Shadowing video job started"}


@app.post("/api/shadowing/generate-reels")
def start_shadowing_reels_generation(req: ShadowingGenerateRequest):
    req.shorts_only = True
    return start_shadowing_generation(req)


@app.get("/api/tts/config")
def get_tts_config():
    """Returns active TTS provider ('gemini' or 'kokoro') and role defaults for UI."""
    from shadowing_pipeline.core.audio_provider import get_tts_provider
    provider = get_tts_provider()
    return {
        "provider": provider,
        "defaults": (
            {"speaker_a": "af_heart", "speaker_b": "am_michael", "teacher": "af_bella"}
            if provider == "kokoro"
            else {"speaker_a": "Sulafat", "speaker_b": "Iapetus", "teacher": "Despina"}
        ),
    }


@app.post("/api/shadowing/voice-sample")
def generate_voice_sample(req: ShadowingVoiceSampleRequest):
    try:
        from shadowing_pipeline.core.audio_provider import (
            AudioProvider,
            get_tts_provider,
            map_to_gemini_voice,
            map_to_kokoro_voice,
        )
        from pathlib import Path
        backend_dir = Path(__file__).resolve().parent
        samples_dir = backend_dir / "output" / "samples"
        samples_dir.mkdir(parents=True, exist_ok=True)

        tts_provider = get_tts_provider()
        if tts_provider == "kokoro":
            voice_id, _ = map_to_kokoro_voice(req.voice)
        else:
            voice_id, _ = map_to_gemini_voice(req.voice)

        safe_voice = voice_id.replace(" ", "_")
        speed = round(float(req.speed), 2)

        # Default sample phrases tailored per role
        text = req.text
        if not text:
            role = (req.role or "teacher").lower()
            if "speaker_b" in role or "alex" in role:
                text = "Yes, absolutely! Let us practice our English pronunciation step by step."
            elif "speaker_a" in role or "emma" in role:
                text = "Hi there! I am really excited to practice English shadowing with you."
            else:
                text = "Hello and welcome! Repeat after me: I am ready to speak English fluently."

        sample_filename = f"sample_{tts_provider}_{safe_voice}_{speed:.2f}.wav"
        target_path = samples_dir / sample_filename

        provider = AudioProvider()
        if tts_provider == "kokoro":
            ok = provider._kokoro_tts(text=text, voice=voice_id, dst_wav=str(target_path), speed=speed)
        else:
            ok = provider._gemini_tts(text=text, voice=voice_id, dst_wav=str(target_path), speed=speed)
        if not ok:
            raise RuntimeError(f"{tts_provider} TTS failed to generate voice sample.")
        dur = provider._get_audio_duration(str(target_path))

        return {
            "audio_url": f"/output/samples/{sample_filename}",
            "duration": dur,
            "voice": voice_id,
            "provider": tts_provider,
            "speed": speed,
            "text": text,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Voice sample generation failed: {str(e)}")


@app.post("/api/shadowing/audit")
def audit_shadowing_script(req: ShadowingAuditRequest):
    try:
        from shadowing_pipeline.core.auditor import ShadowingScriptAuditor
        auditor = ShadowingScriptAuditor()
        result = auditor.audit_script(req.script)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Audit failed: {str(e)}")


@app.post("/api/shadowing/apply-patches")
def apply_shadowing_patches(req: ShadowingApplyPatchesRequest):
    try:
        from shadowing_pipeline.core.auditor import ShadowingScriptAuditor
        modified = ShadowingScriptAuditor.apply_patches(req.script, req.patches)
        return {"success": True, "modified_script": modified}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to apply patches: {str(e)}")


@app.post("/api/shadowing/export-metadata")
def export_shadowing_metadata(req: ShadowingGenerateRequest):
    try:
        from shadowing_pipeline.core.pipeline import ShadowingVideoPipeline
        pipeline = ShadowingVideoPipeline()
        backend_dir = Path(__file__).resolve().parent
        res = pipeline.export_metadata_only(
            script_input=req.script,
            output_dir=str(backend_dir / "output"),
        )
        return {
            "success": True,
            "title": res["title"],
            "duration_seconds": res["duration_seconds"],
            "chapters": res["chapters"],
            "chapters_txt": res["chapters_txt"],
            "metadata_url": "/output/video_metadata.json",
            "description_url": "/output/description.txt",
            "tags_url": "/output/tags.txt",
            "chapters_url": "/output/chapters.txt",
            "video_metadata": res["video_metadata"],
            "warnings": res["warnings"],
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/shadowing/jobs/{job_id}")
def get_shadowing_job_status(job_id: str):
    if job_id not in shadowing_jobs:
        raise HTTPException(status_code=404, detail="Job not found")
    return shadowing_jobs[job_id]


# -------------------------------------------------------------
# SHADOWING YOUTUBE PUBLISHING ENDPOINTS
# -------------------------------------------------------------
class ShadowingUploadRequest(BaseModel):
    job_id: Optional[str] = None
    video_path: Optional[str] = None
    metadata_path: Optional[str] = None
    thumbnail_path: Optional[str] = None
    privacy: str = "private"
    publish_at: Optional[str] = None
    confirm: bool = False


@app.get("/api/shadowing/youtube/status")
def get_shadowing_youtube_status():
    from shadowing_pipeline.core.youtube_uploader import get_channel_status
    status = get_channel_status()
    return {"status": "success", "auth": status}


@app.post("/api/shadowing/youtube/connect")
def connect_shadowing_youtube_channel():
    from shadowing_pipeline.core.youtube_uploader import authenticate_channel
    res = authenticate_channel(port=8089)
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("message"))
    return {"status": "success", "auth": res}


@app.post("/api/shadowing/youtube/upload")
def upload_shadowing_video_to_youtube(req: ShadowingUploadRequest):
    from shadowing_pipeline.core.youtube_uploader import upload_to_youtube

    if not req.confirm:
        raise HTTPException(
            status_code=400,
            detail="Confirmation required: pass confirm=True to upload to YouTube."
        )

    backend_dir = Path(__file__).resolve().parent

    video_path = req.video_path
    metadata_path = req.metadata_path

    # If job_id provided, locate its rendered files
    if req.job_id:
        if req.job_id in shadowing_jobs and "result" in shadowing_jobs[req.job_id]:
            res = shadowing_jobs[req.job_id]["result"]
            if not video_path:
                v_url = res.get("video_url", "")
                if v_url:
                    video_path = str(backend_dir / v_url.lstrip("/"))
            if not metadata_path:
                m_url = res.get("metadata_url", "")
                if m_url:
                    metadata_path = str(backend_dir / m_url.lstrip("/"))

    # Fall back to default output paths if not specified
    if not video_path:
        video_path = str(backend_dir / "output" / "video.mp4")
    if not metadata_path:
        metadata_path = str(backend_dir / "output" / "video_metadata.json")

    if not os.path.exists(video_path):
        raise HTTPException(status_code=404, detail=f"Video file not found at: {video_path}")
    if not os.path.exists(metadata_path):
        raise HTTPException(status_code=404, detail=f"Metadata file not found at: {metadata_path}")

    try:
        result = upload_to_youtube(
            video_path=video_path,
            metadata_path=metadata_path,
            thumbnail_path=req.thumbnail_path,
            publish_at=req.publish_at,
            privacy=req.privacy,
            confirm=True
        )
        return {"status": "success", "result": result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# -------------------------------------------------------------
# LIVE STREAM CHAT CLIPPER ROUTER
# -------------------------------------------------------------
try:
    from stream_clipper.router import router as stream_clipper_router
    app.include_router(stream_clipper_router, prefix="/api/stream-clipper", tags=["Stream Clipper"])
except Exception as e:
    print(f"[Main] Warning: Could not register stream_clipper_router: {e}")


# -------------------------------------------------------------
# CARTOON ANIMATION STUDIO (Images -> Gemini TTS + FFmpeg Video)
# -------------------------------------------------------------
cartoon_jobs: dict = {}


class CartoonImagesRequest(BaseModel):
    project_name: Optional[str] = None
    script_text: str
    force: bool = False


class CartoonRegenerateImageRequest(BaseModel):
    scene_action: Optional[str] = None


class CartoonBuildVideoRequest(BaseModel):
    project_slug: str
    script_text: Optional[str] = None


@app.get("/api/cartoon/projects")
def list_cartoon_projects():
    from core.cartoon_animation import OUTPUT_ROOT
    projects = []
    if not OUTPUT_ROOT.exists():
        return {"projects": []}
    for p in sorted(OUTPUT_ROOT.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if not p.is_dir():
            continue
        script_file = p / "script.json"
        images_dir = p / "images"
        if not script_file.exists() and not images_dir.exists():
            continue
        title = p.name
        segment_count = 0
        if script_file.exists():
            try:
                data = json.loads(script_file.read_text(encoding="utf-8"))
                title = data.get("title") or (data.get("video_meta") or {}).get("title") or p.name
                segment_count = len(data.get("segments") or [])
            except Exception:
                pass
        image_files = sorted(images_dir.glob("*.png")) if images_dir.exists() else []
        video_file = p / f"{p.name}.mp4"
        projects.append({
            "project_slug": p.name,
            "title": title,
            "segment_count": segment_count,
            "image_count": len(image_files),
            "images_dir": str(images_dir),
            "has_video": video_file.exists(),
            "video_url": f"/output/{p.name}/{video_file.name}" if video_file.exists() else None,
        })
    return {"projects": projects}


@app.get("/api/cartoon/projects/{project_slug}")
def get_cartoon_project(project_slug: str):
    from core.cartoon_animation import OUTPUT_ROOT, build_segment_image_prompt
    project_dir = OUTPUT_ROOT / project_slug
    if not project_dir.exists():
        raise HTTPException(status_code=404, detail="Project not found")
    script_file = project_dir / "script.json"
    script_data = {}
    if script_file.exists():
        script_data = json.loads(script_file.read_text(encoding="utf-8"))
    images_dir = project_dir / "images"
    segments = script_data.get("segments") or []
    image_items = []
    for seg in segments:
        seg_id = int(seg["id"])
        img_name = f"{seg_id:03d}.png"
        img_path = images_dir / img_name
        image_items.append({
            "id": seg_id,
            "section": seg.get("section", ""),
            "frame_type": seg.get("frame_type", "B"),
            "shot": seg.get("shot", ""),
            "text": seg.get("text", ""),
            "scene_action": seg.get("scene_action", ""),
            "prompt": build_segment_image_prompt(script_data, seg),
            "exists": img_path.exists(),
            "image_url": f"/output/{project_slug}/images/{img_name}" if img_path.exists() else None,
        })
    video_file = project_dir / f"{project_slug}.mp4"
    return {
        "project_slug": project_slug,
        "script": script_data,
        "images": image_items,
        "has_video": video_file.exists(),
        "video_url": f"/output/{project_slug}/{video_file.name}" if video_file.exists() else None,
        "srt_url": f"/output/{project_slug}/{project_slug}.srt" if (project_dir / f"{project_slug}.srt").exists() else None,
        "chapters_url": f"/output/{project_slug}/{project_slug}_chapters.txt" if (project_dir / f"{project_slug}_chapters.txt").exists() else None,
    }


@app.post("/api/cartoon/generate-images")
def start_cartoon_image_generation(req: CartoonImagesRequest):
    from core.cartoon_animation import (
        OUTPUT_ROOT,
        generate_segment_image,
        parse_and_merge_cartoon_script,
        slugify_project,
    )
    from core.image_generator import CloudflareImageGenerator

    try:
        script_data = parse_and_merge_cartoon_script(req.script_text)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

    raw_name = (
        req.project_name
        or script_data.get("title")
        or (script_data.get("video_meta") or {}).get("title")
        or "cartoon_story"
    )
    project_slug = slugify_project(raw_name)
    project_dir = OUTPUT_ROOT / project_slug
    images_dir = project_dir / "images"
    project_dir.mkdir(parents=True, exist_ok=True)
    (project_dir / "script.json").write_text(json.dumps(script_data, indent=2), encoding="utf-8")

    segments = script_data.get("segments") or []
    job_id = f"img_{uuid.uuid4().hex[:10]}"
    cartoon_jobs[job_id] = {
        "job_id": job_id,
        "type": "images",
        "status": "running",
        "project_slug": project_slug,
        "progress": 0,
        "total": len(segments),
        "message": f"Starting image generation for {len(segments)} segments...",
        "result": None,
        "error": None,
    }

    def _worker():
        try:
            img_gen = CloudflareImageGenerator()
            generated = []
            for idx, seg in enumerate(segments, start=1):
                seg_id = int(seg["id"])
                cartoon_jobs[job_id]["message"] = f"Generating image {seg_id:03d}.png ({idx}/{len(segments)})..."
                res = generate_segment_image(script_data, seg, images_dir, img_gen=img_gen, force=req.force)
                generated.append(res)
                cartoon_jobs[job_id]["progress"] = idx
            cartoon_jobs[job_id]["status"] = "completed"
            cartoon_jobs[job_id]["message"] = f"Generated {len(generated)} images in output/{project_slug}/images/"
            cartoon_jobs[job_id]["result"] = {
                "project_slug": project_slug,
                "images_dir": str(images_dir),
                "count": len(generated),
            }
        except Exception as e:
            cartoon_jobs[job_id]["status"] = "failed"
            cartoon_jobs[job_id]["error"] = str(e)
            cartoon_jobs[job_id]["message"] = f"Failed: {e}"

    threading.Thread(target=_worker, daemon=True).start()
    return {"job_id": job_id, "project_slug": project_slug, "total_segments": len(segments)}


@app.post("/api/cartoon/regenerate-image/{project_slug}/{segment_id}")
def regenerate_cartoon_segment_image(project_slug: str, segment_id: int, req: Optional[CartoonRegenerateImageRequest] = None):
    from core.cartoon_animation import OUTPUT_ROOT, generate_segment_image

    project_dir = OUTPUT_ROOT / project_slug
    script_file = project_dir / "script.json"
    if not script_file.exists():
        raise HTTPException(status_code=404, detail="Project script.json not found")

    script_data = json.loads(script_file.read_text(encoding="utf-8"))
    target_seg = None
    for seg in script_data.get("segments") or []:
        if int(seg["id"]) == segment_id:
            if req and req.scene_action is not None:
                seg["scene_action"] = req.scene_action
            target_seg = seg
            break
    if not target_seg:
        raise HTTPException(status_code=404, detail=f"Segment {segment_id} not found")

    if req and req.scene_action is not None:
        script_file.write_text(json.dumps(script_data, indent=2), encoding="utf-8")

    res = generate_segment_image(script_data, target_seg, project_dir / "images", force=True)
    return {
        "status": "success",
        "segment_id": segment_id,
        "image_url": f"/output/{project_slug}/images/{res['filename']}?t={int(time.time())}",
        "prompt": res["prompt"],
        "source": res["source"],
    }


@app.post("/api/cartoon/build-video")
def start_cartoon_video_build(req: CartoonBuildVideoRequest):
    from core.cartoon_animation import (
        OUTPUT_ROOT,
        build_cartoon_video_from_images,
        parse_and_merge_cartoon_script,
    )

    project_slug = req.project_slug
    project_dir = OUTPUT_ROOT / project_slug
    if not project_dir.exists():
        raise HTTPException(status_code=404, detail=f"Project '{project_slug}' not found")

    if req.script_text and req.script_text.strip():
        try:
            script_data = parse_and_merge_cartoon_script(req.script_text)
            (project_dir / "script.json").write_text(json.dumps(script_data, indent=2), encoding="utf-8")
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))
    else:
        script_file = project_dir / "script.json"
        if not script_file.exists():
            raise HTTPException(status_code=400, detail="script.json not found and no script_text provided")
        script_data = json.loads(script_file.read_text(encoding="utf-8"))

    total_segments = len(script_data.get("segments") or [])
    job_id = f"vid_{uuid.uuid4().hex[:10]}"
    cartoon_jobs[job_id] = {
        "job_id": job_id,
        "type": "video",
        "status": "running",
        "project_slug": project_slug,
        "progress": 0,
        "total": total_segments * 2,
        "message": "Starting Gemini 3.8 Flash TTS & FFmpeg video assembly...",
        "result": None,
        "error": None,
    }

    def _progress_cb(msg: str, cur: int, tot: int):
        cartoon_jobs[job_id]["message"] = msg
        cartoon_jobs[job_id]["progress"] = cur
        cartoon_jobs[job_id]["total"] = tot

    def _worker():
        try:
            res = build_cartoon_video_from_images(script_data, project_slug, progress_cb=_progress_cb)
            cartoon_jobs[job_id]["status"] = "completed"
            cartoon_jobs[job_id]["progress"] = cartoon_jobs[job_id]["total"]
            cartoon_jobs[job_id]["message"] = f"Video saved to output/{project_slug}/{project_slug}.mp4"
            cartoon_jobs[job_id]["result"] = res
        except Exception as e:
            cartoon_jobs[job_id]["status"] = "failed"
            cartoon_jobs[job_id]["error"] = str(e)
            cartoon_jobs[job_id]["message"] = f"Failed: {e}"

    threading.Thread(target=_worker, daemon=True).start()
    return {"job_id": job_id, "project_slug": project_slug, "total_segments": total_segments}


@app.get("/api/cartoon/jobs/{job_id}")
def get_cartoon_job_status(job_id: str):
    if job_id not in cartoon_jobs:
        raise HTTPException(status_code=404, detail="Job not found")
    return cartoon_jobs[job_id]


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
