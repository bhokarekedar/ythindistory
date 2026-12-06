import React, { useState, useMemo, useEffect } from 'react';

const BACKEND_BASE = 'http://localhost:8000';

const GEMINI_VOICE_OPTIONS = [
  { id: 'Despina', name: 'Despina (US Female - Smooth & Pleasant / Teacher Default)', accent: 'US 🇺🇸' },
  { id: 'Sulafat', name: 'Sulafat (US Female - Warm & Expressive / Speaker A Default)', accent: 'US 🇺🇸' },
  { id: 'Iapetus', name: 'Iapetus (US Male - Clear & Friendly / Speaker B Default)', accent: 'US 🇺🇸' },
  { id: 'Charon', name: 'Charon (US Male - Steady & Conversational)', accent: 'US 🇺🇸' },
  { id: 'Puck', name: 'Puck (US Male - Friendly & Energetic)', accent: 'US 🇺🇸' },
  { id: 'Algenib', name: 'Algenib (US Male - Deep & Warm)', accent: 'US 🇺🇸' },
  { id: 'Aoede', name: 'Aoede (US Female - Breezy & Natural)', accent: 'US 🇺🇸' },
  { id: 'Erinome', name: 'Erinome (US Female - Warm & Clear)', accent: 'US 🇺🇸' },
  { id: 'Kore', name: 'Kore (US Female - Crisp & Balanced)', accent: 'US 🇺🇸' },
  { id: 'Zephyr', name: 'Zephyr (US Female - Bright & Upbeat)', accent: 'US 🇺🇸' },
  { id: 'Achird', name: 'Achird (US Female - High & Conversational)', accent: 'US 🇺🇸' }
];

const KOKORO_VOICE_OPTIONS = [
  { id: 'af_bella', name: 'Bella (US Female - Soft & Expressive / Teacher Default)', accent: 'US 🇺🇸' },
  { id: 'af_heart', name: 'Heart (US Female - Warm & Clear / Speaker A Default)', accent: 'US 🇺🇸' },
  { id: 'af_nicole', name: 'Nicole (US Female - Clear & Bright)', accent: 'US 🇺🇸' },
  { id: 'af_sarah', name: 'Sarah (US Female - Natural / Casual)', accent: 'US 🇺🇸' },
  { id: 'am_michael', name: 'Michael (US Male - Friendly & Confident / Speaker B Default)', accent: 'US 🇺🇸' },
  { id: 'am_adam', name: 'Adam (US Male - Deep & Authoritative)', accent: 'US 🇺🇸' },
  { id: 'bf_emma', name: 'Emma (UK Female - British Pronunciation)', accent: 'UK 🇬🇧' },
  { id: 'bm_george', name: 'George (UK Male - British Oxford Accent)', accent: 'UK 🇬🇧' }
];

const SPEED_OPTIONS = [0.80, 0.85, 0.90, 0.95, 1.0];

const sampleScript = {
  "title": "Job Interview English - Shadowing 01",
  "youtube": {
    "title": "Job Interview English Shadowing Practice | Speak Along",
    "title_alternatives": [
      "Answer Interview Questions in English | Shadowing Practice",
      "Speak Confidently in Job Interviews | English Shadowing",
      "Can You Answer These Interview Questions in English?"
    ],
    "description": "English shadowing practice for job interviews. Listen, repeat aloud, and build the confidence to speak clearly.\n\nThis lesson is for English learners at A2 to B2 level who want to sound natural in an interview. You will practice greetings and small talk, talking about your experience, answering common questions, discussing strengths and weaknesses, asking questions, handling difficult moments, negotiating, and writing a follow-up email.\n\nHow to use this video: listen to each sentence, repeat it out loud, copy the tone and rhythm, then watch again on another day.\n\n{{CHAPTERS}}\n\nSubscribe for a new English shadowing lesson every week. Comment this sentence to show you finished: \"I'm ready for my interview.\"\n\nThis video is for English learning practice.\n\n#EnglishShadowing #JobInterviewEnglish #SpeakEnglish",
    "tags": [
      "english shadowing practice",
      "job interview english",
      "english interview questions",
      "english sentences for job interview",
      "shadowing english",
      "speak english confidently",
      "english speaking practice",
      "learn english",
      "english conversation practice",
      "interview english phrases",
      "business english",
      "english for work",
      "english listening and speaking",
      "repeat after me english",
      "english fluency practice",
      "common interview answers english",
      "improve english speaking",
      "english pronunciation practice",
      "english beginners"
    ],
    "hashtags": ["#EnglishShadowing", "#JobInterviewEnglish", "#SpeakEnglish"],
    "thumbnail_text": "SPEAK IN INTERVIEWS",
    "pinned_comment": "If you finished the lesson, comment: \"I'm ready for my interview.\" And tell me, which topic should we practice next?",
    "playlist": "English Shadowing Practice: Work and Career",
    "category": "Education",
    "language": "en",
    "made_for_kids": false
  },
  "segments": [
    { "id": "hook_01", "type": "narration", "text": "Have you ever known the perfect answer, but forgotten it when the interviewer asked the question?" },
    { "id": "hook_02", "type": "narration", "text": "Today, you'll practice speaking clearly and calmly in a job interview, one sentence at a time." },
    { "id": "welcome_01", "type": "narration", "text": "Hello everyone, and welcome back to Shadow English Daily. Today we're practicing job interview English." },
    { "id": "howto_02", "type": "narration", "text": "Don't worry about mistakes. This is practice, not a test. Ready? Let's begin." },

    { "id": "p1_title", "type": "section_title", "chapter": true, "text": "Part 1: Greetings and Small Talk", "spoken": "Part one. Greetings and small talk." },
    { "id": "p1_intro_01", "type": "narration", "text": "The first minute of an interview matters. A warm, simple greeting helps both of you relax." },
    { "id": "p1_01", "type": "shadow", "text": "Hello, it's nice to meet you." },
    { "id": "p1_02", "type": "shadow", "text": "Thank you for inviting me today." },
    {
      "id": "p1_03",
      "type": "shadow_pair",
      "lines": [
        { "voice": "speaker_a", "text": "How was your trip here today?" },
        { "voice": "speaker_b", "text": "It was easy, thank you. I arrived a few minutes early." }
      ]
    },
    { "id": "p1_free01", "type": "free_answer", "text": "How do you usually greet someone you meet for the first time?" },

    { "id": "p2_title", "type": "section_title", "chapter": true, "text": "Part 2: Talking About Your Experience", "spoken": "Part two. Talking about your experience." },
    { "id": "p2_intro_01", "type": "narration", "text": "Excellent. Now let's practice talking about your work. Instead of saying, I did many things, you can say, I was responsible for managing the schedule." },
    { "id": "p2_01", "type": "shadow", "text": "I've worked in customer service for three years.", "spoken": "I've worked in customer service for three years." },
    { "id": "p2_02", "type": "shadow", "text": "In my last job, I managed a team of 5.", "spoken": "In my last job, I managed a team of five." },

    { "id": "outro_01", "type": "narration", "text": "Excellent work. Keep practicing, and most importantly, keep speaking English." }
  ],
  "settings": {
    "voices": {
      "speaker_a": { "voice_id": "Sulafat", "speed": 0.8 },
      "speaker_b": { "voice_id": "Iapetus", "speed": 0.8 },
      "teacher": { "voice_id": "Despina", "speed": 0.8 }
    },
    "voice_speaker_a": "Sulafat",
    "voice_speaker_b": "Iapetus",
    "voice_teacher": "Despina",
    "speed_speaker_a": 0.8,
    "speed_speaker_b": 0.8,
    "speed": 0.8
  }
};

export default function EnglishShadowingStudio() {
  const [scriptJson, setScriptJson] = useState(JSON.stringify(sampleScript, null, 2));
  const [ttsProvider, setTtsProvider] = useState('gemini');
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    fetch(`${BACKEND_BASE}/api/tts/config`)
      .then((res) => res.ok ? res.json() : null)
      .then((data) => {
        if (data && (data.provider === 'gemini' || data.provider === 'kokoro')) {
          setTtsProvider(data.provider);
        }
      })
      .catch(() => { });
  }, []);
  const [exportingMeta, setExportingMeta] = useState(false);
  const [progress, setProgress] = useState(0);
  const [statusText, setStatusText] = useState('');
  const [errorMsg, setErrorMsg] = useState('');
  const [result, setResult] = useState(null);
  const [formatSuccess, setFormatSuccess] = useState(false);
  const [showMetaPreview, setShowMetaPreview] = useState(false);

  // Output Video Format Mode: 'longform' (16:9) or 'reel' (9:16)
  const [videoTargetMode, setVideoTargetMode] = useState('longform');

  // AI Script QA Auditor States
  const [auditing, setAuditing] = useState(false);
  const [auditModalOpen, setAuditModalOpen] = useState(false);
  const [auditData, setAuditData] = useState(null);
  const [pendingRenderPreview, setPendingRenderPreview] = useState(null);
  const [auditNotice, setAuditNotice] = useState('');

  // Voice sample preview states
  const [playingSampleRole, setPlayingSampleRole] = useState(null);
  const [audioSampleRef, setAudioSampleRef] = useState(null);

  // YouTube Channel States
  const [ytChannel, setYtChannel] = useState(null);
  const [connectingChannel, setConnectingChannel] = useState(false);

  const fetchChannelStatus = async () => {
    try {
      const resp = await fetch(`${BACKEND_BASE}/api/shadowing/youtube/status`);
      if (resp.ok) {
        const data = await resp.json();
        setYtChannel(data.auth || null);
      }
    } catch (_) { }
  };

  useEffect(() => {
    fetchChannelStatus();
  }, []);

  const handleConnectChannel = async () => {
    setConnectingChannel(true);
    setErrorMsg('');
    try {
      const resp = await fetch(`${BACKEND_BASE}/api/shadowing/youtube/connect`, { method: 'POST' });
      const data = await resp.json();
      if (resp.ok && data.auth) {
        setYtChannel(data.auth);
      } else {
        setErrorMsg(data.detail || 'Channel connection failed');
      }
    } catch (e) {
      setErrorMsg('Error connecting channel: ' + e.message);
    } finally {
      setConnectingChannel(false);
      fetchChannelStatus();
    }
  };

  // Compute live validation stats from scriptJson
  const scriptStats = useMemo(() => {
    try {
      const parsed = JSON.parse(scriptJson.trim());
      const segments = Array.isArray(parsed.segments) ? parsed.segments : (Array.isArray(parsed) ? parsed : []);
      const shadowCount = segments.filter(s => s.type === 'shadow' || s.type === 'shadow_pair').length;

      // Estimated duration: ~7-9s per shadow repeat + 4s per narration
      let estSec = 0;
      segments.forEach(s => {
        if (s.type === 'narration') estSec += 5;
        else if (s.type === 'section_title') estSec += 4;
        else if (s.type === 'shadow') estSec += ((s.repeat || 2) * 8);
        else if (s.type === 'shadow_pair') estSec += ((s.lines ? s.lines.length : 2) * (s.repeat || 2) * 7);
        else if (s.type === 'free_answer') estSec += 12;
      });

      const yt = (parsed.youtube && typeof parsed.youtube === 'object') ? parsed.youtube : null;
      const ytTitle = yt && yt.title ? yt.title : '';
      const ytTags = yt && Array.isArray(yt.tags) ? yt.tags : [];
      const ytTagsLength = ytTags.join(',').length;

      // Extract chapters
      const chapters = [{ time: "00:00", title: "Intro" }];
      let chapSec = 0;
      segments.forEach(s => {
        if (s.type === 'section_title' && s.chapter) {
          const m = Math.floor(chapSec / 60);
          const sec = Math.floor(chapSec % 60);
          chapters.push({
            time: `${m < 10 ? '0' : ''}${m}:${sec < 10 ? '0' : ''}${sec}`,
            title: s.text
          });
        }
        if (s.type === 'narration') chapSec += 5;
        else if (s.type === 'section_title') chapSec += 4;
        else if (s.type === 'shadow') chapSec += ((s.repeat || 2) * 8);
        else if (s.type === 'shadow_pair') chapSec += ((s.lines ? s.lines.length : 2) * (s.repeat || 2) * 7);
        else if (s.type === 'free_answer') chapSec += 12;
      });

      const chaptersTxt = chapters.map(c => `${c.time} ${c.title}`).join('\n');
      const descPreview = yt && yt.description ? yt.description.replace('{{CHAPTERS}}', chaptersTxt) : '';

      return {
        valid: true,
        segmentsCount: segments.length,
        shadowCount,
        estimatedDurationMinutes: (estSec / 60).toFixed(1),
        yt,
        ytTitle,
        ytTitleLen: ytTitle.length,
        ytTagsCount: ytTags.length,
        ytTagsLen: ytTagsLength,
        chapters,
        chaptersTxt,
        descPreview,
        descLen: descPreview.length,
        titleWarn: ytTitle.length > 70,
        titleCapsWarn: ytTitle.length > 0 && ytTitle === ytTitle.toUpperCase() && /[A-Z]/.test(ytTitle),
        tagsWarn: ytTagsLength > 450,
        descWarn: descPreview.length > 5000,
      };
    } catch (e) {
      return { valid: false, error: e.message };
    }
  }, [scriptJson]);

  const tryRepairJson = (raw) => {
    // 1. Direct parse
    try {
      return { parsed: JSON.parse(raw), repaired: false };
    } catch (_) { }

    // 2. Intelligent regex fixes for common LLM copy/paste errors
    let fixed = raw
      // Normalize smart quotes
      .replace(/[\u201C\u201D]/g, '"')
      .replace(/[\u2018\u2019]/g, "'")
      // Python booleans / None
      .replace(/:\s*True\b/g, ': true')
      .replace(/:\s*False\b/g, ': false')
      .replace(/:\s*None\b/g, ': null')
      // Remove JS/JSON single-line comments
      .replace(/\/\/[^\n\r]*/g, '')
      // Fix missing comma between consecutive objects: } {
      .replace(/\}\s*[\r\n]+\s*\{/g, '},\n{')
      // Fix stray duplicate closing brace lines: e.g. '}\n  },' -> '},'
      .replace(/\}\s*,\s*[\r\n]+\s*\},/g, '},')
      .replace(/\}\s*[\r\n]+\s*\},/g, '},')
      // Fix trailing comma before } or ]
      .replace(/,\s*([\}\]])/g, '$1');

    try {
      return { parsed: JSON.parse(fixed), repaired: true };
    } catch (err) {
      // Find line number of failure
      let lineHint = '';
      const match = err.message.match(/position\s+(\d+)/i);
      if (match) {
        const charPos = parseInt(match[1], 10);
        const upToChar = fixed.substring(0, charPos);
        const line = upToChar.split('\n').length;
        lineHint = ` around line ${line}`;
      }
      throw new Error(`${err.message}${lineHint}`);
    }
  };

  const handleFormatJson = () => {
    try {
      const { parsed, repaired } = tryRepairJson(scriptJson.trim());
      setScriptJson(JSON.stringify(parsed, null, 2));
      setErrorMsg('');
      setFormatSuccess(repaired ? 'repaired' : 'formatted');
      setTimeout(() => setFormatSuccess(null), 2500);
    } catch (e) {
      setErrorMsg('Cannot format JSON: ' + e.message);
    }
  };

  const handleValidateJson = () => {
    try {
      const parsed = JSON.parse(scriptJson.trim());
      if (!parsed.youtube) {
        throw new Error("Missing required top-level key 'youtube'.");
      }
      setErrorMsg('');
      setShowMetaPreview(true);
      alert(`✅ Valid Script & YouTube Metadata!\n- Title: "${parsed.title}"\n- YouTube Title: "${parsed.youtube.title}"\n- Segments: ${parsed.segments ? parsed.segments.length : 0}\n- Chapters: ${scriptStats.chapters ? scriptStats.chapters.length : 0}`);
    } catch (e) {
      setErrorMsg('Validation Error: ' + e.message);
    }
  };

  const handleKeyDown = (e) => {
    // Tab key inserts 2 spaces
    if (e.key === 'Tab') {
      e.preventDefault();
      const start = e.target.selectionStart;
      const end = e.target.selectionEnd;
      const val = e.target.value;
      setScriptJson(val.substring(0, start) + '  ' + val.substring(end));
      setTimeout(() => {
        e.target.selectionStart = e.target.selectionEnd = start + 2;
      }, 0);
    }
    // Alt + Shift + F formats JSON
    if (e.altKey && e.shiftKey && (e.key === 'f' || e.key === 'F')) {
      e.preventDefault();
      handleFormatJson();
    }
  };

  const handleLoadSample = () => {
    setScriptJson(JSON.stringify(sampleScript, null, 2));
    setErrorMsg('');
  };

  const normalizeVoiceForProvider = (voiceId, role) => {
    const isKokoroId = (id) => typeof id === 'string' && /^(af_|am_|bf_|bm_)/.test(id);
    if (ttsProvider === 'kokoro') {
      if (isKokoroId(voiceId)) return voiceId;
      if (role === 'speaker_a') return 'af_heart';
      if (role === 'speaker_b') return 'am_michael';
      return 'af_bella';
    }
    if (!voiceId || isKokoroId(voiceId)) {
      if (role === 'speaker_a') return 'Sulafat';
      if (role === 'speaker_b') return 'Iapetus';
      return 'Despina';
    }
    return voiceId;
  };

  const getVoiceSettings = () => {
    try {
      const p = JSON.parse(scriptJson);
      const s = p.settings || {};
      const v = s.voices || {};
      return {
        speakerAVoice: normalizeVoiceForProvider(v.speaker_a?.voice_id || s.voice_speaker_a, 'speaker_a'),
        speakerASpeed: v.speaker_a?.speed !== undefined ? v.speaker_a.speed : (s.speed_speaker_a !== undefined ? s.speed_speaker_a : 0.8),
        speakerBVoice: normalizeVoiceForProvider(v.speaker_b?.voice_id || s.voice_speaker_b, 'speaker_b'),
        speakerBSpeed: v.speaker_b?.speed !== undefined ? v.speaker_b.speed : (s.speed_speaker_b !== undefined ? s.speed_speaker_b : 0.8),
        teacherVoice: normalizeVoiceForProvider(v.teacher?.voice_id || s.voice_teacher, 'teacher'),
        teacherSpeed: v.teacher?.speed !== undefined ? v.teacher.speed : (s.speed !== undefined ? s.speed : 0.8),
      };
    } catch (_) {
      return {
        speakerAVoice: normalizeVoiceForProvider(null, 'speaker_a'),
        speakerASpeed: 0.8,
        speakerBVoice: normalizeVoiceForProvider(null, 'speaker_b'),
        speakerBSpeed: 0.8,
        teacherVoice: normalizeVoiceForProvider(null, 'teacher'),
        teacherSpeed: 0.8,
      };
    }
  };

  const updateRoleVoiceSetting = (role, key, value) => {
    try {
      const parsed = JSON.parse(scriptJson);
      parsed.settings = parsed.settings || {};
      parsed.settings.voices = parsed.settings.voices || {
        speaker_a: { voice_id: normalizeVoiceForProvider(null, 'speaker_a'), speed: 0.8 },
        speaker_b: { voice_id: normalizeVoiceForProvider(null, 'speaker_b'), speed: 0.8 },
        teacher: { voice_id: normalizeVoiceForProvider(null, 'teacher'), speed: 0.8 }
      };
      if (!parsed.settings.voices[role]) {
        parsed.settings.voices[role] = {};
      }
      parsed.settings.voices[role][key] = value;

      // Keep flat legacy keys in sync
      if (role === 'teacher') {
        if (key === 'voice_id') parsed.settings.voice_teacher = value;
        if (key === 'speed') parsed.settings.speed = value;
      } else if (role === 'speaker_a') {
        if (key === 'voice_id') parsed.settings.voice_speaker_a = value;
        if (key === 'speed') parsed.settings.speed_speaker_a = value;
      } else if (role === 'speaker_b') {
        if (key === 'voice_id') parsed.settings.voice_speaker_b = value;
        if (key === 'speed') parsed.settings.speed_speaker_b = value;
      }

      setScriptJson(JSON.stringify(parsed, null, 2));
    } catch (_) { }
  };

  const setKokoroVoice = (teacherVoice) => {
    updateRoleVoiceSetting('teacher', 'voice_id', teacherVoice);
  };

  const setKokoroSpeed = (spd) => {
    updateRoleVoiceSetting('teacher', 'speed', spd);
  };

  const handlePlayVoiceSample = async (role, voice, speed) => {
    try {
      if (audioSampleRef) {
        audioSampleRef.pause();
        setAudioSampleRef(null);
      }
      setPlayingSampleRole(role);
      const resp = await fetch(`${BACKEND_BASE}/api/shadowing/voice-sample`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ role, voice, speed })
      });
      if (!resp.ok) {
        let err = 'Voice preview failed';
        try { err = (await resp.json()).detail || err; } catch (_) { }
        throw new Error(err);
      }
      const data = await resp.json();
      const audioUrl = `${BACKEND_BASE}${data.audio_url}?t=${Date.now()}`;
      const audio = new Audio(audioUrl);
      setAudioSampleRef(audio);
      audio.onended = () => {
        setPlayingSampleRole(null);
        setAudioSampleRef(null);
      };
      audio.onerror = () => {
        setPlayingSampleRole(null);
        setAudioSampleRef(null);
      };
      await audio.play();
    } catch (err) {
      console.error('Audio sample preview error:', err);
      setErrorMsg(`Voice Preview Error: ${err.message}`);
      setPlayingSampleRole(null);
    }
  };

  const handleExportMetadata = async () => {
    setErrorMsg('');
    let parsed;
    try {
      parsed = JSON.parse(scriptJson.trim());
    } catch (e) {
      setErrorMsg('JSON Parse Error: Please verify valid JSON syntax. ' + e.message);
      return;
    }

    if (!parsed.youtube) {
      setErrorMsg("Validation Error: Missing required top-level key 'youtube'.");
      return;
    }

    setExportingMeta(true);
    setStatusText('Exporting YouTube metadata and chapters...');
    try {
      const resp = await fetch(`${BACKEND_BASE}/api/shadowing/export-metadata`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ script: parsed })
      });

      if (!resp.ok) {
        let errDetail = 'Failed to export metadata';
        try {
          const errData = await resp.json();
          errDetail = errData.detail || errDetail;
        } catch (_) {
          errDetail = `HTTP ${resp.status}: ${resp.statusText}`;
        }
        throw new Error(errDetail);
      }

      const data = await resp.json();
      setResult({
        video_url: null,
        metadata_url: `${BACKEND_BASE}${data.metadata_url}`,
        description_url: `${BACKEND_BASE}${data.description_url}`,
        tags_url: `${BACKEND_BASE}${data.tags_url}`,
        chapters_url: `${BACKEND_BASE}${data.chapters_url}`,
        timeline_url: `${BACKEND_BASE}/output/${data.title ? data.title.replace(/[^a-zA-Z0-9_-]/g, '_') : 'timeline'}_timeline.json`,
        duration: data.duration_seconds,
        is_metadata_only: true,
      });
      setShowMetaPreview(true);
      setStatusText('YouTube metadata exported successfully!');
    } catch (err) {
      setErrorMsg('Export Error: ' + err.message);
    } finally {
      setExportingMeta(false);
    }
  };

  const handleRunAudit = async () => {
    setErrorMsg('');
    setAuditNotice('');
    let parsed;
    try {
      parsed = JSON.parse(scriptJson.trim());
    } catch (e) {
      setErrorMsg('JSON Parse Error: Please verify valid JSON syntax. ' + e.message);
      return;
    }
    if (Array.isArray(parsed)) {
      parsed = { title: "English Shadowing Practice", segments: parsed };
    }
    setAuditing(true);
    try {
      const resp = await fetch(`${BACKEND_BASE}/api/shadowing/audit`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ script: parsed })
      });
      if (!resp.ok) {
        let errDetail = 'Audit request failed';
        try {
          const errData = await resp.json();
          errDetail = errData.detail || errDetail;
        } catch (_) { }
        throw new Error(errDetail);
      }
      const data = await resp.json();
      setAuditData(data);
      setPendingRenderPreview(null);
      setAuditModalOpen(true);
    } catch (err) {
      setErrorMsg('Audit Error: ' + err.message);
    } finally {
      setAuditing(false);
    }
  };

  const executeGeneration = async (scriptObj, preview = false, shortsOnly = false) => {
    setLoading(true);
    setProgress(0);
    setStatusText(shortsOnly ? 'Submitting script to Reels / Shorts generator...' : 'Submitting script to shadowing renderer...');
    setResult(null);

    try {
      const resp = await fetch(`${BACKEND_BASE}/api/shadowing/generate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ script: scriptObj, preview, shorts_only: shortsOnly })
      });

      if (!resp.ok) {
        let errDetail = 'Server generation error';
        try {
          const errData = await resp.json();
          errDetail = errData.detail || errDetail;
        } catch (_) {
          errDetail = `HTTP ${resp.status}: ${resp.statusText}`;
        }
        throw new Error(errDetail);
      }

      const data = await resp.json();
      const jobId = data.job_id;

      // Start polling
      let consecutive404Count = 0;
      const pollTimer = setInterval(async () => {
        try {
          const sResp = await fetch(`${BACKEND_BASE}/api/shadowing/jobs/${jobId}`);
          if (sResp.status === 404) {
            consecutive404Count++;
            if (consecutive404Count >= 3) {
              clearInterval(pollTimer);
              setLoading(false);
              setErrorMsg('Backend server reloaded during rendering. Please click "Render" again to start.');
            }
            return;
          }
          consecutive404Count = 0;
          if (!sResp.ok) return;

          const job = await sResp.json();

          if (job.status === 'processing') {
            setProgress(job.progress || 0);
            setStatusText(job.status_text || (shortsOnly ? 'Generating vertical Reels & Shorts (1080x1920)...' : 'Rendering video frames...'));
          } else if (job.status === 'completed') {
            clearInterval(pollTimer);
            setProgress(100);
            setStatusText(shortsOnly ? 'Reels & Shorts rendered successfully!' : 'Rendering complete!');
            const shortsList = (job.result.shorts || []).map(s => s.startsWith('http') ? s : `${BACKEND_BASE}${s}`);
            setResult({
              video_url: job.result.video_url ? `${BACKEND_BASE}${job.result.video_url}` : null,
              srt_url: job.result.srt_url ? `${BACKEND_BASE}${job.result.srt_url}` : null,
              timeline_url: job.result.timeline_url ? `${BACKEND_BASE}${job.result.timeline_url}` : null,
              metadata_url: `${BACKEND_BASE}${job.result.metadata_url || '/output/video_metadata.json'}`,
              description_url: `${BACKEND_BASE}${job.result.description_url || '/output/description.txt'}`,
              tags_url: `${BACKEND_BASE}${job.result.tags_url || '/output/tags.txt'}`,
              chapters_url: `${BACKEND_BASE}${job.result.chapters_url || '/output/chapters.txt'}`,
              duration: job.result.duration,
              youtube_url: job.result.youtube_url,
              youtube_upload: job.result.youtube_upload,
              youtube_upload_error: job.result.youtube_upload_error,
              shorts: shortsList,
              is_shorts_only: job.result.is_shorts_only
            });
            setLoading(false);
          } else if (job.status === 'failed') {
            clearInterval(pollTimer);
            setErrorMsg('Rendering failed: ' + job.error);
            setLoading(false);
          }
        } catch (err) {
          console.error('Job polling error:', err);
        }
      }, 700);

    } catch (err) {
      setErrorMsg(`Connection Error: ${err.message}. (Ensure backend server is running on port 8000).`);
      setLoading(false);
    }
  };

  const handleStartReelsGeneration = async () => {
    setErrorMsg('');
    setAuditNotice('');
    let parsed;
    try {
      parsed = JSON.parse(scriptJson.trim());
    } catch (e) {
      setErrorMsg('JSON Parse Error: Please verify valid JSON syntax. ' + e.message);
      return;
    }

    if (Array.isArray(parsed)) {
      parsed = {
        title: "English Shadowing Practice",
        segments: parsed
      };
    } else if (typeof parsed === 'object' && parsed !== null) {
      if (parsed.type && !parsed.segments) {
        parsed = {
          title: "English Shadowing Practice",
          segments: [parsed]
        };
      }
    }

    const isSingleReel = Boolean(parsed && parsed.hook_text && Array.isArray(parsed.segments) && parsed.segments.length > 0);
    const isBatchReels = Boolean(parsed && Array.isArray(parsed.reels) && parsed.reels.length > 0);
    if (!isSingleReel && !isBatchReels) {
      setErrorMsg("⚠️ Cannot generate Reels: Script must be a Reel JSON (with 'hook_text' and 'segments') or a Reels batch (with a 'reels' array).");
      return;
    }

    await executeGeneration(parsed, false, true);
  };

  const handleStartGeneration = async (preview = false, bypassAudit = false) => {
    setErrorMsg('');
    setAuditNotice('');
    let parsed;
    try {
      parsed = JSON.parse(scriptJson.trim());
    } catch (e) {
      setErrorMsg('JSON Parse Error: Please verify valid JSON syntax. ' + e.message);
      return;
    }

    // Auto-normalize if user pasted just a single segment or an array of segments
    if (Array.isArray(parsed)) {
      parsed = {
        title: "English Shadowing Practice",
        segments: parsed
      };
    } else if (typeof parsed === 'object' && parsed !== null) {
      if (parsed.type && !parsed.segments) {
        parsed = {
          title: "English Shadowing Practice",
          segments: [parsed]
        };
      }
    }

    // Directly execute generation without interrupting with AI QA audit
    await executeGeneration(parsed, preview);
  };

  const handleApproveAndRender = () => {
    if (!auditData) return;
    const toRun = auditData.modified_script || auditData.original_script;
    const isPrev = pendingRenderPreview !== null ? pendingRenderPreview : false;
    setScriptJson(JSON.stringify(toRun, null, 2));
    setAuditNotice(`✅ Approved and applied ${auditData.patch_count} AI QA patch(es). Rendering started...`);
    setAuditModalOpen(false);
    setPendingRenderPreview(null);
    executeGeneration(toRun, isPrev);
  };

  const handleIgnoreAndRender = () => {
    if (!auditData) return;
    const toRun = auditData.original_script;
    const isPrev = pendingRenderPreview !== null ? pendingRenderPreview : false;
    setAuditModalOpen(false);
    setPendingRenderPreview(null);
    executeGeneration(toRun, isPrev);
  };

  const handleApplyPatchesToEditor = () => {
    if (!auditData) return;
    const toRun = auditData.modified_script;
    setScriptJson(JSON.stringify(toRun, null, 2));
    setAuditNotice(`✨ Applied ${auditData.patch_count} AI QA patch(es) to script editor.`);
    setAuditModalOpen(false);
    setPendingRenderPreview(null);
  };

  return (
    <div style={{ marginTop: '20px', display: 'flex', flexDirection: 'column', gap: '20px' }}>
      {/* Banner */}
      <div style={{
        background: 'linear-gradient(135deg, #431407 0%, #9a3412 50%, #c2410c 100%)',
        borderRadius: '14px',
        padding: '24px',
        border: '1px solid rgba(249, 115, 22, 0.3)',
        boxShadow: '0 8px 30px rgba(0,0,0,0.35)',
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'center',
        flexWrap: 'wrap',
        gap: '16px'
      }}>
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <span style={{ fontSize: '26px' }}>🎙️</span>
            <h2 style={{ margin: 0, fontSize: '24px', fontWeight: '800', color: '#fff' }}>
              English Shadowing Video Studio
            </h2>
            <span style={{
              background: '#22c55e',
              color: '#052e16',
              fontSize: '11px',
              fontWeight: 'bold',
              padding: '3px 9px',
              borderRadius: '12px'
            }}>
              ACTIVE
            </span>
          </div>
          <p style={{ margin: '6px 0 0 0', color: '#fed7aa', fontSize: '14px' }}>
            Transform JSON scripts into 1080p English shadowing practice videos with word-level pill highlighting, waveforms, and repetition pauses.
          </p>
        </div>

        <button
          type="button"
          onClick={handleLoadSample}
          style={{
            background: 'rgba(255, 255, 255, 0.15)',
            border: '1px solid rgba(255, 255, 255, 0.3)',
            color: '#fff',
            padding: '8px 16px',
            borderRadius: '8px',
            fontSize: '13px',
            fontWeight: '600',
            cursor: 'pointer',
            transition: 'all 0.2s'
          }}
        >
          Load Sample Script
        </button>
      </div>

      {/* YouTube Channel Integration Bar */}
      <div style={{
        background: '#18181b',
        borderRadius: '12px',
        border: ytChannel && ytChannel.is_target_channel
          ? '1px solid #16a34a'
          : ytChannel && ytChannel.connected
            ? '1px solid #f59e0b'
            : '1px solid #3f3f46',
        padding: '14px 20px',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        flexWrap: 'wrap',
        gap: '12px'
      }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '14px' }}>
          <div style={{
            width: '40px',
            height: '40px',
            borderRadius: '50%',
            overflow: 'hidden',
            background: '#27272a',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            border: '2px solid #ef4444'
          }}>
            {ytChannel && ytChannel.thumbnail ? (
              <img src={ytChannel.thumbnail} alt="Channel" style={{ width: '100%', height: '100%' }} />
            ) : (
              <span style={{ fontSize: '20px' }}>📺</span>
            )}
          </div>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              <span style={{ fontSize: '13px', fontWeight: '700', color: '#fff' }}>
                Target YouTube Channel:
              </span>
              <a
                href="https://www.youtube.com/@ShadowEnglishDaily-d4z"
                target="_blank"
                rel="noreferrer"
                style={{ color: '#38bdf8', textDecoration: 'none', fontSize: '13px', fontWeight: '600' }}
              >
                @ShadowEnglishDaily-d4z ↗
              </a>
            </div>

            <div style={{ fontSize: '12px', marginTop: '2px', color: '#a1a1aa' }}>
              {ytChannel && ytChannel.connected ? (
                ytChannel.is_target_channel ? (
                  <span style={{ color: '#4ade80', fontWeight: '600' }}>
                    🟢 Connected: {ytChannel.channel_title} ({ytChannel.custom_url})
                  </span>
                ) : (
                  <span style={{ color: '#fbbf24', fontWeight: '600' }}>
                    ⚠️ Currently authorized as: <strong>{ytChannel.channel_title}</strong> ({ytChannel.custom_url}) — Connect @ShadowEnglishDaily-d4z below!
                  </span>
                )
              ) : (
                <span style={{ color: '#f87171' }}>
                  🔴 No YouTube account connected for English Shadowing.
                </span>
              )}
            </div>
          </div>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
          <button
            type="button"
            disabled={connectingChannel}
            onClick={handleConnectChannel}
            style={{
              background: ytChannel && ytChannel.is_target_channel
                ? '#27272a'
                : 'linear-gradient(135deg, #ef4444 0%, #dc2626 100%)',
              color: '#fff',
              border: '1px solid rgba(255,255,255,0.15)',
              borderRadius: '8px',
              padding: '8px 16px',
              fontSize: '12px',
              fontWeight: '600',
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
              gap: '6px'
            }}
          >
            <span>{connectingChannel ? '⏳ Authorizing...' : ytChannel && ytChannel.is_target_channel ? '🔄 Reconnect Account' : '🔗 Connect @ShadowEnglishDaily-d4z'}</span>
          </button>
        </div>
      </div>

      {/* Main Grid */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(420px, 1fr))', gap: '20px' }}>
        {/* Editor Box */}
        <div style={{
          background: '#18181b',
          border: '1px solid #27272a',
          borderRadius: '14px',
          padding: '20px',
          display: 'flex',
          flexDirection: 'column',
          gap: '14px'
        }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '8px' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
              <label style={{ color: '#e4e4e7', fontWeight: '700', fontSize: '15px' }}>
                Script JSON
              </label>
              <button
                type="button"
                onClick={handleFormatJson}
                title="Format / Prettify JSON (or press Alt+Shift+F)"
                style={{
                  background: formatSuccess ? '#166534' : 'rgba(56, 189, 248, 0.12)',
                  color: formatSuccess ? '#86efac' : '#38bdf8',
                  border: formatSuccess ? '1px solid #22c55e' : '1px solid rgba(56, 189, 248, 0.35)',
                  borderRadius: '6px',
                  padding: '4px 10px',
                  fontSize: '12px',
                  fontWeight: '600',
                  cursor: 'pointer',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '5px',
                  transition: 'all 0.2s ease'
                }}
              >
                <span>{formatSuccess ? '✅ Formatted!' : '✨ Format JSON'}</span>
              </button>
            </div>
            <span style={{ color: '#a1a1aa', fontSize: '12px' }}>
              narration • section_title • shadow • dialogue • free_answer
            </span>
          </div>

          {/* Multi-Speaker Voice & Speed Control Panel */}
          {(() => {
            const vSet = getVoiceSettings();
            const activeVoiceOptions = ttsProvider === 'kokoro' ? KOKORO_VOICE_OPTIONS : GEMINI_VOICE_OPTIONS;
            const speakers = [
              {
                role: 'speaker_a',
                label: '👩 Speaker A',
                sub: 'Emma • Left Dialogue Speaker',
                defaultId: ttsProvider === 'kokoro' ? 'af_heart' : 'Sulafat',
                accentColor: '#38bdf8',
                currentVoice: vSet.speakerAVoice,
                currentSpeed: vSet.speakerASpeed,
              },
              {
                role: 'speaker_b',
                label: '👨 Speaker B',
                sub: 'Alex • Right Dialogue Speaker',
                defaultId: ttsProvider === 'kokoro' ? 'am_michael' : 'Iapetus',
                accentColor: '#c084fc',
                currentVoice: vSet.speakerBVoice,
                currentSpeed: vSet.speakerBSpeed,
              },
              {
                role: 'teacher',
                label: '🧑‍🏫 Teacher',
                sub: 'Lead Teacher & Narrator',
                defaultId: ttsProvider === 'kokoro' ? 'af_bella' : 'Despina',
                accentColor: '#fb923c',
                currentVoice: vSet.teacherVoice,
                currentSpeed: vSet.teacherSpeed,
              }
            ];

            return (
              <div style={{
                display: 'flex',
                flexDirection: 'column',
                gap: '10px',
                background: '#18181b',
                border: '1px solid #27272a',
                borderRadius: '10px',
                padding: '12px 14px'
              }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '6px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                    <span style={{ fontSize: '13px', color: '#38bdf8', fontWeight: '800' }}>
                      🎙️ Voice & Pace Studio: Speaker A & Speaker B
                    </span>
                    <span style={{ fontSize: '11px', color: '#71717a' }}>
                      (Includes Teacher • {ttsProvider === 'kokoro' ? 'Kokoro TTS' : 'Gemini 3.8 TTS'})
                    </span>
                  </div>
                  <span style={{ fontSize: '11px', color: '#a1a1aa' }}>
                    Select voice & pace • Click 🔊 Sample to test before generating
                  </span>
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(290px, 1fr))', gap: '10px' }}>
                  {speakers.map((spk) => {
                    const isPlaying = playingSampleRole === spk.role;
                    return (
                      <div
                        key={spk.role}
                        style={{
                          background: '#27272a',
                          border: `1px solid ${spk.accentColor}44`,
                          borderRadius: '8px',
                          padding: '10px 12px',
                          display: 'flex',
                          flexDirection: 'column',
                          gap: '8px'
                        }}
                      >
                        {/* Header: Name + Sub + Preview Button */}
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                          <div>
                            <span style={{ fontSize: '12px', fontWeight: '800', color: spk.accentColor }}>
                              {spk.label}
                            </span>
                            <span style={{ fontSize: '10px', color: '#a1a1aa', marginLeft: '6px' }}>
                              ({spk.sub})
                            </span>
                          </div>

                          <button
                            type="button"
                            onClick={() => handlePlayVoiceSample(spk.role, spk.currentVoice, spk.currentSpeed)}
                            disabled={isPlaying}
                            title="Generate and listen to sample sentence at chosen pace"
                            style={{
                              background: isPlaying ? spk.accentColor : '#3f3f46',
                              color: isPlaying ? '#000' : '#f4f4f5',
                              border: 'none',
                              borderRadius: '6px',
                              padding: '3px 9px',
                              fontSize: '11px',
                              fontWeight: '700',
                              cursor: isPlaying ? 'wait' : 'pointer',
                              display: 'flex',
                              alignItems: 'center',
                              gap: '4px',
                              transition: 'all 0.2s',
                              boxShadow: isPlaying ? `0 0 10px ${spk.accentColor}` : 'none'
                            }}
                          >
                            <span>{isPlaying ? '⏳' : '🔊'}</span>
                            <span>{isPlaying ? 'Playing...' : 'Sample'}</span>
                          </button>
                        </div>

                        {/* Dropdown for Voice */}
                        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                          <span style={{ fontSize: '11px', color: '#94a3b8', fontWeight: '600', width: '42px' }}>
                            Voice:
                          </span>
                          <select
                            value={spk.currentVoice}
                            onChange={(e) => updateRoleVoiceSetting(spk.role, 'voice_id', e.target.value)}
                            style={{
                              flex: 1,
                              background: '#09090b',
                              color: '#f4f4f5',
                              border: '1px solid #3f3f46',
                              borderRadius: '6px',
                              padding: '4px 8px',
                              fontSize: '11px',
                              fontWeight: '600',
                              cursor: 'pointer'
                            }}
                          >
                            {activeVoiceOptions.map((opt) => (
                              <option key={opt.id} value={opt.id}>
                                {opt.id} — {opt.name} {opt.id === spk.defaultId ? '(Default)' : ''}
                              </option>
                            ))}
                          </select>
                        </div>

                        {/* Speed selector */}
                        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                          <span style={{ fontSize: '11px', color: '#94a3b8', fontWeight: '600', width: '42px' }}>
                            Speed:
                          </span>
                          <div style={{ display: 'flex', gap: '4px', flexWrap: 'wrap', flex: 1 }}>
                            {SPEED_OPTIONS.map((s) => {
                              const active = Math.abs(spk.currentSpeed - s) < 0.01;
                              return (
                                <button
                                  key={s}
                                  type="button"
                                  onClick={() => updateRoleVoiceSetting(spk.role, 'speed', s)}
                                  style={{
                                    background: active ? (spk.accentColor) : '#18181b',
                                    color: active ? '#000' : '#d4d4d8',
                                    border: active ? `1px solid ${spk.accentColor}` : '1px solid #3f3f46',
                                    borderRadius: '5px',
                                    padding: '2px 6px',
                                    fontSize: '10px',
                                    fontWeight: '700',
                                    cursor: 'pointer'
                                  }}
                                >
                                  {s < 1 ? `${s.toFixed(2)}x` : '1.0x'}
                                </button>
                              );
                            })}
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>

                {/* Active Configuration Summary */}
                <div style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  flexWrap: 'wrap',
                  gap: '6px',
                  background: '#09090b',
                  border: '1px solid #27272a',
                  borderRadius: '6px',
                  padding: '7px 12px',
                  fontSize: '11px'
                }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' }}>
                    <span style={{ color: '#4ade80', fontWeight: '800' }}>✓ Active Voice Config:</span>
                    <span>
                      <strong style={{ color: '#38bdf8' }}>Speaker A:</strong> {vSet.speakerAVoice} ({Number(vSet.speakerASpeed) < 1 ? Number(vSet.speakerASpeed).toFixed(2) : '1.0'}x) •{' '}
                      <strong style={{ color: '#c084fc' }}>Speaker B:</strong> {vSet.speakerBVoice} ({Number(vSet.speakerBSpeed) < 1 ? Number(vSet.speakerBSpeed).toFixed(2) : '1.0'}x) •{' '}
                      <strong style={{ color: '#fb923c' }}>Teacher:</strong> {vSet.teacherVoice} ({Number(vSet.teacherSpeed) < 1 ? Number(vSet.teacherSpeed).toFixed(2) : '1.0'}x)
                    </span>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                    <button
                      type="button"
                      onClick={() => {
                        try {
                          const parsed = JSON.parse(scriptJson);
                          parsed.settings = parsed.settings || {};
                          parsed.settings.voices = parsed.settings.voices || {};
                          ['speaker_a', 'speaker_b', 'teacher'].forEach(r => {
                            parsed.settings.voices[r] = parsed.settings.voices[r] || {};
                            parsed.settings.voices[r].speed = 0.8;
                          });
                          parsed.settings.speed = 0.8;
                          parsed.settings.speed_speaker_a = 0.8;
                          parsed.settings.speed_speaker_b = 0.8;
                          setScriptJson(JSON.stringify(parsed, null, 2));
                        } catch (_) { }
                      }}
                      style={{
                        background: '#27272a',
                        color: '#fde047',
                        border: '1px solid #ca8a04',
                        borderRadius: '4px',
                        padding: '2px 8px',
                        fontSize: '10px',
                        fontWeight: '700',
                        cursor: 'pointer'
                      }}
                      title="Set all speakers (Speaker A, Speaker B, Teacher) to 0.80x speed"
                    >
                      ⚡ Set All to 0.80x
                    </button>
                    <span style={{ color: '#71717a', fontSize: '11px' }}>
                      Auto-saved to script settings • Used for full video & reel generation
                    </span>
                  </div>
                </div>
              </div>
            );
          })()}

          <textarea
            value={scriptJson}
            onChange={(e) => setScriptJson(e.target.value)}
            onKeyDown={handleKeyDown}
            rows={18}
            placeholder="Paste or write your shadowing script JSON here..."
            style={{
              width: '100%',
              background: '#09090b',
              color: '#f4f4f5',
              fontFamily: 'monospace',
              fontSize: '13px',
              lineHeight: '1.5',
              border: '1px solid #3f3f46',
              borderRadius: '10px',
              padding: '14px',
              resize: 'vertical',
              outline: 'none',
              boxSizing: 'border-box'
            }}
          />

          {/* AI QA Notification Banner */}
          {auditNotice && (
            <div style={{
              background: 'rgba(34, 197, 94, 0.15)',
              border: '1px solid #22c55e',
              color: '#86efac',
              padding: '10px 14px',
              borderRadius: '8px',
              fontSize: '13px',
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              boxShadow: '0 2px 8px rgba(34, 197, 94, 0.1)'
            }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <span>🛡️</span>
                <span>{auditNotice}</span>
              </div>
              <button
                type="button"
                onClick={() => setAuditNotice('')}
                style={{
                  background: 'none',
                  border: 'none',
                  color: '#86efac',
                  cursor: 'pointer',
                  fontSize: '15px',
                  fontWeight: 'bold',
                  padding: '2px 6px'
                }}
              >
                ✕
              </button>
            </div>
          )}

          {/* Bottom Toolbar right below editor */}
          <div style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            marginTop: '-4px',
            flexWrap: 'wrap',
            gap: '10px'
          }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
              <button
                type="button"
                onClick={handleFormatJson}
                title="Format, prettify & auto-repair JSON (Alt+Shift+F)"
                style={{
                  background: formatSuccess ? '#166534' : 'rgba(56, 189, 248, 0.15)',
                  color: formatSuccess ? '#86efac' : '#38bdf8',
                  border: formatSuccess ? '1px solid #22c55e' : '1px solid #0284c7',
                  borderRadius: '6px',
                  padding: '6px 14px',
                  fontSize: '12px',
                  fontWeight: '600',
                  cursor: 'pointer',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '6px',
                  transition: 'all 0.15s ease'
                }}
              >
                <span>
                  {formatSuccess === 'repaired'
                    ? '🛠️ Repaired & Formatted!'
                    : formatSuccess === 'formatted'
                      ? '✅ Formatted!'
                      : '✨ Format / Fix JSON'}
                </span>
              </button>

              <button
                type="button"
                onClick={handleValidateJson}
                title="Verify JSON syntax and segment count"
                style={{
                  background: '#27272a',
                  color: '#d4d4d8',
                  border: '1px solid #3f3f46',
                  borderRadius: '6px',
                  padding: '6px 12px',
                  fontSize: '12px',
                  fontWeight: '500',
                  cursor: 'pointer'
                }}
              >
                🔍 Check Syntax
              </button>

              <button
                type="button"
                disabled={loading || auditing}
                onClick={handleRunAudit}
                title="Audit script quality, phonetic spoken overrides, and TTS safety using Groq LLM"
                style={{
                  background: auditing ? '#581c87' : 'rgba(168, 85, 247, 0.15)',
                  color: '#d8b4fe',
                  border: '1px solid rgba(168, 85, 247, 0.4)',
                  borderRadius: '6px',
                  padding: '6px 14px',
                  fontSize: '12px',
                  fontWeight: '600',
                  cursor: (loading || auditing) ? 'not-allowed' : 'pointer',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '6px',
                  transition: 'all 0.15s ease',
                  boxShadow: '0 2px 6px rgba(168, 85, 247, 0.15)'
                }}
              >
                <span>{auditing ? '⏳ Auditing Script...' : '🛡️ Audit Script (AI QA)'}</span>
              </button>
            </div>

            <span style={{ fontSize: '11px', color: '#71717a' }}>
              Pro tip: press <kbd style={{ background: '#27272a', border: '1px solid #3f3f46', padding: '1px 5px', borderRadius: '4px', color: '#e4e4e7' }}>Alt+Shift+F</kbd> or <kbd style={{ background: '#27272a', border: '1px solid #3f3f46', padding: '1px 5px', borderRadius: '4px', color: '#e4e4e7' }}>Tab</kbd> in editor
            </span>
          </div>

          {/* Live Validation & YouTube Metadata Stats */}
          {scriptStats.valid && (
            <div style={{
              background: '#27272a',
              borderRadius: '10px',
              padding: '14px',
              display: 'flex',
              flexDirection: 'column',
              gap: '10px',
              border: '1px solid #3f3f46'
            }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '8px' }}>
                <span style={{ fontSize: '13px', fontWeight: '700', color: '#38bdf8' }}>
                  📊 Script & YouTube Metadata Summary
                </span>
                <span style={{ fontSize: '12px', color: '#a1a1aa' }}>
                  {scriptStats.segmentsCount} segments • {scriptStats.shadowCount} shadow sentences • ~{scriptStats.estimatedDurationMinutes} mins
                </span>
              </div>

              {scriptStats.yt ? (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '6px', fontSize: '12px' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                    <span style={{ color: '#d4d4d8' }}>
                      <strong>Title:</strong> {scriptStats.ytTitle}
                    </span>
                    <span style={{
                      color: scriptStats.titleWarn ? '#f59e0b' : '#10b981',
                      fontWeight: '600'
                    }}>
                      {scriptStats.ytTitleLen}/100 chars {scriptStats.titleWarn ? '(>70 warn)' : ''}
                    </span>
                  </div>

                  <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                    <span style={{ color: '#d4d4d8' }}>
                      <strong>Tags:</strong> {scriptStats.ytTagsCount} tags
                    </span>
                    <span style={{
                      color: scriptStats.tagsWarn ? '#f59e0b' : '#10b981',
                      fontWeight: '600'
                    }}>
                      {scriptStats.ytTagsLen}/500 chars {scriptStats.tagsWarn ? '(>450 warn)' : ''}
                    </span>
                  </div>

                  <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                    <span style={{ color: '#d4d4d8' }}>
                      <strong>Chapters:</strong> {scriptStats.chapters.length} chapters (starts with 00:00 Intro)
                    </span>
                    <button
                      type="button"
                      onClick={() => setShowMetaPreview(!showMetaPreview)}
                      style={{
                        background: 'transparent',
                        border: 'none',
                        color: '#38bdf8',
                        cursor: 'pointer',
                        padding: 0,
                        textDecoration: 'underline',
                        fontSize: '12px'
                      }}
                    >
                      {showMetaPreview ? 'Hide Description Preview' : 'Show Description Preview'}
                    </button>
                  </div>

                  {showMetaPreview && (
                    <div style={{
                      marginTop: '6px',
                      background: '#18181b',
                      borderRadius: '8px',
                      padding: '12px',
                      border: '1px solid #3f3f46',
                      maxHeight: '180px',
                      overflowY: 'auto',
                      whiteSpace: 'pre-wrap',
                      color: '#cbd5e1',
                      fontSize: '11px',
                      fontFamily: 'monospace'
                    }}>
                      <div style={{ color: '#fb923c', fontWeight: 'bold', marginBottom: '4px' }}>
                        Description Preview with {'{{CHAPTERS}}'} Replaced ({scriptStats.descLen}/5000 chars):
                      </div>
                      {scriptStats.descPreview}
                    </div>
                  )}
                </div>
              ) : (
                <div style={{ color: '#f87171', fontSize: '12px' }}>
                  ⚠️ Missing 'youtube' metadata block in script JSON.
                </div>
              )}
            </div>
          )}

          {errorMsg && (
            <div style={{
              background: '#450a0a',
              border: '1px solid #991b1b',
              color: '#fca5a5',
              padding: '12px 14px',
              borderRadius: '8px',
              fontSize: '13px',
              whiteSpace: 'pre-wrap'
            }}>
              {errorMsg}
            </div>
          )}

          {/* Output Format Selector: Longform vs Reel */}
          <div style={{
            background: '#18181b',
            border: '1px solid #27272a',
            borderRadius: '12px',
            padding: '14px 16px',
            display: 'flex',
            flexDirection: 'column',
            gap: '12px'
          }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <span style={{ fontSize: '13px', fontWeight: '800', color: '#f4f4f5', display: 'flex', alignItems: 'center', gap: '6px' }}>
                🎯 Select Generation Target:
              </span>
              <span style={{ fontSize: '11px', color: '#a1a1aa' }}>
                Choose whether to render Longform Video or Mobile Reel
              </span>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: '10px' }}>
              {/* Option 1: YouTube Longform */}
              <div
                onClick={() => setVideoTargetMode('longform')}
                style={{
                  cursor: 'pointer',
                  background: videoTargetMode === 'longform' ? 'rgba(234, 88, 12, 0.14)' : '#27272a',
                  border: videoTargetMode === 'longform' ? '2px solid #ea580c' : '1px solid #3f3f46',
                  borderRadius: '10px',
                  padding: '12px 14px',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '5px',
                  transition: 'all 0.2s ease',
                  boxShadow: videoTargetMode === 'longform' ? '0 0 16px rgba(234, 88, 12, 0.3)' : 'none'
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                  <span style={{ fontSize: '14px', fontWeight: '800', color: videoTargetMode === 'longform' ? '#fb923c' : '#f4f4f5', display: 'flex', alignItems: 'center', gap: '6px' }}>
                    <span>🎬</span>
                    <span>1. YouTube Longform</span>
                  </span>
                  <span style={{
                    fontSize: '11px',
                    fontWeight: '700',
                    background: videoTargetMode === 'longform' ? '#ea580c' : '#3f3f46',
                    color: '#fff',
                    padding: '2px 8px',
                    borderRadius: '8px'
                  }}>
                    16:9 Landscape
                  </span>
                </div>
                <p style={{ margin: 0, fontSize: '11px', color: '#a1a1aa', lineHeight: '1.4' }}>
                  Renders full 15–20 min horizontal video with teacher narration, shadow practice, chapters, waveform & auto-upload.
                </p>
              </div>

              {/* Option 2: Instagram Reel / YouTube Shorts */}
              <div
                onClick={() => setVideoTargetMode('reel')}
                style={{
                  cursor: 'pointer',
                  background: videoTargetMode === 'reel' ? 'rgba(219, 39, 119, 0.14)' : '#27272a',
                  border: videoTargetMode === 'reel' ? '2px solid #db2777' : '1px solid #3f3f46',
                  borderRadius: '10px',
                  padding: '12px 14px',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '5px',
                  transition: 'all 0.2s ease',
                  boxShadow: videoTargetMode === 'reel' ? '0 0 16px rgba(219, 39, 119, 0.3)' : 'none'
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                  <span style={{ fontSize: '14px', fontWeight: '800', color: videoTargetMode === 'reel' ? '#f472b6' : '#f4f4f5', display: 'flex', alignItems: 'center', gap: '6px' }}>
                    <span>📱</span>
                    <span>2. Reel / Shorts</span>
                  </span>
                  <span style={{
                    fontSize: '11px',
                    fontWeight: '700',
                    background: videoTargetMode === 'reel' ? '#db2777' : '#3f3f46',
                    color: '#fff',
                    padding: '2px 8px',
                    borderRadius: '8px'
                  }}>
                    9:16 Vertical
                  </span>
                </div>
                <p style={{ margin: 0, fontSize: '11px', color: '#a1a1aa', lineHeight: '1.4' }}>
                  Renders 1080x1920 mobile reels from the script's shorts plan with hook header, clean gradient, and CTA card.
                </p>
              </div>
            </div>

            {/* Dynamic Action Buttons based on chosen mode */}
            <div style={{ display: 'flex', gap: '10px', marginTop: '4px', flexWrap: 'wrap' }}>
              {videoTargetMode === 'longform' ? (
                <>
                  <button
                    type="button"
                    disabled={loading || exportingMeta}
                    onClick={() => handleStartGeneration(false)}
                    style={{
                      flex: '2 1 220px',
                      background: 'linear-gradient(135deg, #ea580c 0%, #f97316 100%)',
                      color: '#fff',
                      border: 'none',
                      padding: '14px 18px',
                      borderRadius: '10px',
                      fontWeight: '700',
                      fontSize: '15px',
                      cursor: (loading || exportingMeta) ? 'not-allowed' : 'pointer',
                      opacity: (loading || exportingMeta) ? 0.6 : 1,
                      boxShadow: '0 4px 14px rgba(234, 88, 12, 0.4)',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      gap: '8px'
                    }}
                  >
                    <span>🎬</span>
                    <span>Generate Longform Video & Auto-Upload (Private)</span>
                  </button>

                  <button
                    type="button"
                    disabled={loading || exportingMeta}
                    onClick={handleExportMetadata}
                    style={{
                      flex: '1 1 140px',
                      background: 'linear-gradient(135deg, #0284c7 0%, #0369a1 100%)',
                      color: '#fff',
                      border: 'none',
                      padding: '14px 16px',
                      borderRadius: '10px',
                      fontWeight: '700',
                      fontSize: '14px',
                      cursor: (loading || exportingMeta) ? 'not-allowed' : 'pointer',
                      opacity: (loading || exportingMeta) ? 0.6 : 1,
                      boxShadow: '0 4px 14px rgba(2, 132, 199, 0.3)'
                    }}
                  >
                    {exportingMeta ? 'Exporting...' : '📄 Export Metadata'}
                  </button>

                  <button
                    type="button"
                    disabled={loading || exportingMeta}
                    onClick={() => handleStartGeneration(true)}
                    style={{
                      background: '#27272a',
                      color: '#e4e4e7',
                      border: '1px solid #3f3f46',
                      padding: '14px 16px',
                      borderRadius: '10px',
                      fontWeight: '600',
                      fontSize: '13px',
                      cursor: (loading || exportingMeta) ? 'not-allowed' : 'pointer',
                      opacity: (loading || exportingMeta) ? 0.6 : 1
                    }}
                  >
                    Fast Preview (5 Segments)
                  </button>
                </>
              ) : (
                <>
                  <button
                    type="button"
                    disabled={loading || exportingMeta}
                    onClick={handleStartReelsGeneration}
                    style={{
                      flex: '2 1 240px',
                      background: 'linear-gradient(135deg, #9333ea 0%, #db2777 100%)',
                      color: '#fff',
                      border: 'none',
                      padding: '14px 20px',
                      borderRadius: '10px',
                      fontWeight: '700',
                      fontSize: '15px',
                      cursor: (loading || exportingMeta) ? 'not-allowed' : 'pointer',
                      opacity: (loading || exportingMeta) ? 0.6 : 1,
                      boxShadow: '0 4px 16px rgba(219, 39, 119, 0.4)',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      gap: '8px'
                    }}
                  >
                    <span>📱</span>
                    <span>Generate Reels / Shorts (9:16 Vertical)</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => setVideoTargetMode('longform')}
                    style={{
                      background: '#27272a',
                      color: '#cbd5e1',
                      border: '1px solid #3f3f46',
                      padding: '14px 16px',
                      borderRadius: '10px',
                      fontWeight: '600',
                      fontSize: '13px',
                      cursor: 'pointer'
                    }}
                  >
                    Switch to Longform 🎬
                  </button>
                </>
              )}
            </div>
          </div>
        </div>

        {/* Status & Preview Output */}
        <div style={{
          background: '#18181b',
          border: '1px solid #27272a',
          borderRadius: '14px',
          padding: '20px',
          display: 'flex',
          flexDirection: 'column',
          gap: '16px'
        }}>
          <h3 style={{ margin: 0, fontSize: '17px', color: '#e4e4e7', fontWeight: '700' }}>
            Output & Deliverables
          </h3>

          {(loading || exportingMeta) && (
            <div style={{ background: '#27272a', padding: '16px', borderRadius: '10px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px', color: '#fb923c', fontWeight: '600', marginBottom: '8px' }}>
                <span>{statusText}</span>
                <span>{progress.toFixed(0)}%</span>
              </div>
              <div style={{ width: '100%', height: '10px', background: '#3f3f46', borderRadius: '5px', overflow: 'hidden' }}>
                <div style={{
                  width: `${progress}%`,
                  height: '100%',
                  background: 'linear-gradient(90deg, #ea580c, #fb923c)',
                  transition: 'width 0.3s ease'
                }} />
              </div>
            </div>
          )}

          {!loading && !exportingMeta && !result && (
            <div style={{
              flex: 1,
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              justifyContent: 'center',
              padding: '60px 20px',
              border: '2px dashed #27272a',
              borderRadius: '12px',
              color: '#71717a'
            }}>
              <span style={{ fontSize: '40px', marginBottom: '12px' }}>🎬</span>
              <p style={{ margin: 0, fontWeight: '600', fontSize: '15px', color: '#a1a1aa' }}>Ready to Generate</p>
              <p style={{ margin: '4px 0 0 0', fontSize: '13px' }}>Click "Generate Video" to render MP4 or "Export Metadata" for YouTube files.</p>
            </div>
          )}

          {result && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
              {result.video_url && (
                <video
                  controls
                  src={result.video_url}
                  style={{
                    width: '100%',
                    borderRadius: '10px',
                    background: '#000',
                    boxShadow: '0 4px 20px rgba(0,0,0,0.5)'
                  }}
                />
              )}

              {result.is_metadata_only && (
                <div style={{
                  background: '#064e3b',
                  border: '1px solid #059669',
                  borderRadius: '10px',
                  padding: '16px',
                  color: '#a7f3d0'
                }}>
                  <div style={{ fontWeight: '700', fontSize: '15px', marginBottom: '4px' }}>
                    ✅ YouTube Metadata Exported Successfully
                  </div>
                  <div style={{ fontSize: '13px' }}>
                    All YouTube files with computed chapters and duration are ready for copy-paste or upload.
                  </div>
                </div>
              )}

              {result.is_shorts_only && (
                <div style={{
                  background: '#311042',
                  border: '1px solid #c084fc',
                  borderRadius: '10px',
                  padding: '16px',
                  color: '#f5d0fe'
                }}>
                  <div style={{ fontWeight: '700', fontSize: '15px', marginBottom: '4px', display: 'flex', alignItems: 'center', gap: '8px' }}>
                    <span>📱</span>
                    <span>Vertical Reels & Shorts Rendered Successfully!</span>
                  </div>
                  <div style={{ fontSize: '13px' }}>
                    All 9:16 mobile video clips are generated at 1080x1920 with speech waveforms and call-to-action cards.
                  </div>
                </div>
              )}

              <div style={{ display: 'flex', gap: '10px', flexWrap: 'wrap' }}>
                {result.video_url && (
                  <a
                    href={result.video_url}
                    download
                    style={{
                      flex: '1 1 180px',
                      textAlign: 'center',
                      background: '#16a34a',
                      color: '#fff',
                      padding: '12px',
                      borderRadius: '8px',
                      textDecoration: 'none',
                      fontWeight: '700',
                      fontSize: '14px'
                    }}
                  >
                    Download MP4 Video
                  </a>
                )}
                {result.metadata_url && (
                  <a
                    href={result.metadata_url}
                    download
                    style={{
                      background: '#0369a1',
                      color: '#fff',
                      padding: '12px 16px',
                      borderRadius: '8px',
                      textDecoration: 'none',
                      fontWeight: '600',
                      fontSize: '13px'
                    }}
                  >
                    video_metadata.json
                  </a>
                )}
                {result.description_url && (
                  <a
                    href={result.description_url}
                    download
                    style={{
                      background: '#27272a',
                      color: '#e4e4e7',
                      padding: '12px 16px',
                      borderRadius: '8px',
                      textDecoration: 'none',
                      fontWeight: '600',
                      fontSize: '13px'
                    }}
                  >
                    description.txt
                  </a>
                )}
                {result.tags_url && (
                  <a
                    href={result.tags_url}
                    download
                    style={{
                      background: '#27272a',
                      color: '#e4e4e7',
                      padding: '12px 16px',
                      borderRadius: '8px',
                      textDecoration: 'none',
                      fontWeight: '600',
                      fontSize: '13px'
                    }}
                  >
                    tags.txt
                  </a>
                )}
                {result.chapters_url && (
                  <a
                    href={result.chapters_url}
                    download
                    style={{
                      background: '#27272a',
                      color: '#e4e4e7',
                      padding: '12px 16px',
                      borderRadius: '8px',
                      textDecoration: 'none',
                      fontWeight: '600',
                      fontSize: '13px'
                    }}
                  >
                    chapters.txt
                  </a>
                )}
                {result.srt_url && (
                  <a
                    href={result.srt_url}
                    download
                    style={{
                      background: '#27272a',
                      color: '#e4e4e7',
                      padding: '12px 16px',
                      borderRadius: '8px',
                      textDecoration: 'none',
                      fontWeight: '600',
                      fontSize: '13px'
                    }}
                  >
                    SRT Subtitles
                  </a>
                )}
              </div>

              {/* Vertical Reels & Shorts Card (9:16) */}
              {result.shorts && result.shorts.length > 0 && (
                <div style={{
                  marginTop: '16px',
                  background: 'linear-gradient(180deg, #18181b 0%, #1e1b4b 100%)',
                  border: '1.5px solid #818cf8',
                  borderRadius: '12px',
                  padding: '18px',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '14px',
                  boxShadow: '0 4px 20px rgba(99, 102, 241, 0.2)'
                }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '8px' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: '#c7d2fe', fontWeight: '800', fontSize: '15px' }}>
                      <span>📱</span>
                      <span>Vertical Reels & Shorts (9:16 • 1080x1920)</span>
                    </div>
                    <span style={{ background: '#4338ca', color: '#e0e7ff', padding: '3px 10px', borderRadius: '12px', fontSize: '12px', fontWeight: '700' }}>
                      {result.shorts.length} Reel{result.shorts.length > 1 ? 's' : ''} Ready
                    </span>
                  </div>

                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: '14px' }}>
                    {result.shorts.map((shortUrl, idx) => {
                      const shortName = shortUrl.split('/').pop();
                      return (
                        <div
                          key={idx}
                          style={{
                            background: '#09090b',
                            border: '1px solid #334155',
                            borderRadius: '10px',
                            padding: '12px',
                            display: 'flex',
                            flexDirection: 'column',
                            gap: '10px'
                          }}
                        >
                          <div style={{ fontWeight: '700', fontSize: '12px', color: '#cbd5e1', display: 'flex', justifyContent: 'space-between' }}>
                            <span>🎬 Reel #{idx + 1}</span>
                            <span style={{ color: '#38bdf8' }}>{shortName}</span>
                          </div>
                          <video
                            controls
                            src={shortUrl}
                            style={{
                              width: '100%',
                              maxHeight: '340px',
                              borderRadius: '8px',
                              background: '#000',
                              objectFit: 'contain'
                            }}
                          />
                          <a
                            href={shortUrl}
                            download={shortName}
                            style={{
                              textAlign: 'center',
                              background: 'linear-gradient(135deg, #9333ea 0%, #db2777 100%)',
                              color: '#fff',
                              padding: '9px 12px',
                              borderRadius: '7px',
                              textDecoration: 'none',
                              fontWeight: '700',
                              fontSize: '12px',
                              boxShadow: '0 2px 10px rgba(219, 39, 119, 0.3)'
                            }}
                          >
                            ⬇️ Download {shortName}
                          </a>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              {/* YouTube Auto-Upload Success Banner */}
              {result.youtube_url && (
                <div style={{
                  marginTop: '16px',
                  background: '#052e16',
                  border: '1px solid #16a34a',
                  borderRadius: '10px',
                  padding: '16px',
                  color: '#86efac',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '6px'
                }}>
                  <div style={{ fontWeight: '700', fontSize: '15px', color: '#4ade80', display: 'flex', alignItems: 'center', gap: '8px' }}>
                    <span>🎉</span>
                    <span>Auto-Uploaded to YouTube as Private Video!</span>
                  </div>
                  <div style={{ fontSize: '13px' }}>
                    <strong>Channel:</strong> {ytChannel ? `${ytChannel.channel_title} (${ytChannel.custom_url})` : '@ShadowEnglishDaily-d4z'}
                  </div>
                  <div style={{ fontSize: '13px' }}>
                    <strong>YouTube Link:</strong>{' '}
                    <a
                      href={result.youtube_url}
                      target="_blank"
                      rel="noreferrer"
                      style={{ color: '#38bdf8', textDecoration: 'underline', fontWeight: 'bold' }}
                    >
                      {result.youtube_url} ↗
                    </a>
                  </div>
                  <div style={{ color: '#fef08a', fontSize: '12px', marginTop: '4px' }}>
                    🔒 Video uploaded as <strong>Private</strong>. Review it anytime in YouTube Studio!
                  </div>
                </div>
              )}

              {/* YouTube Auto-Upload Error / Notice if any */}
              {result.youtube_upload_error && (
                <div style={{
                  marginTop: '16px',
                  background: '#450a0a',
                  border: '1px solid #991b1b',
                  borderRadius: '10px',
                  padding: '14px',
                  color: '#fca5a5',
                  fontSize: '13px'
                }}>
                  <strong>⚠️ YouTube Auto-Upload Notice:</strong> {result.youtube_upload_error}
                  <div style={{ color: '#cbd5e1', fontSize: '12px', marginTop: '4px' }}>
                    (The MP4 video, subtitles, chapters, and metadata were all generated successfully above).
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {/* AI QA Audit & Approval Modal */}
      {auditModalOpen && auditData && (
        <div style={{
          position: 'fixed',
          top: 0,
          left: 0,
          right: 0,
          bottom: 0,
          backgroundColor: 'rgba(0, 0, 0, 0.85)',
          backdropFilter: 'blur(5px)',
          display: 'flex',
          justifyContent: 'center',
          alignItems: 'center',
          zIndex: 10000,
          padding: '20px'
        }}>
          <div style={{
            background: '#18181b',
            border: '1px solid #3f3f46',
            borderRadius: '16px',
            width: '100%',
            maxWidth: '850px',
            maxHeight: '90vh',
            display: 'flex',
            flexDirection: 'column',
            boxShadow: '0 20px 50px rgba(0,0,0,0.7)',
            overflow: 'hidden'
          }}>
            {/* Modal Header */}
            <div style={{
              padding: '18px 24px',
              borderBottom: '1px solid #27272a',
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              background: '#121215'
            }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
                <span style={{ fontSize: '24px' }}>🛡️</span>
                <div>
                  <h3 style={{ margin: 0, color: '#f4f4f5', fontSize: '18px', fontWeight: '700' }}>
                    AI Script QA Audit & Patch Review
                  </h3>
                  <div style={{ fontSize: '12px', color: '#a1a1aa', marginTop: '2px' }}>
                    Inspected with Groq LLM (ESL A2-B2 Shadowing Rules & TTS Safety)
                  </div>
                </div>
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                <span style={{
                  background: auditData.requires_approval ? 'rgba(239, 68, 68, 0.2)' : 'rgba(34, 197, 94, 0.2)',
                  color: auditData.requires_approval ? '#fca5a5' : '#86efac',
                  border: `1px solid ${auditData.requires_approval ? '#ef4444' : '#22c55e'}`,
                  fontSize: '11px',
                  fontWeight: '700',
                  padding: '4px 10px',
                  borderRadius: '12px'
                }}>
                  {auditData.requires_approval ? `Approval Required (${auditData.patch_percentage}% > 10%)` : `Safe / Minor (${auditData.patch_percentage}% ≤ 10%)`}
                </span>
                <button
                  type="button"
                  onClick={() => { setAuditModalOpen(false); setPendingRenderPreview(null); }}
                  style={{
                    background: 'transparent',
                    border: 'none',
                    color: '#9ca3af',
                    fontSize: '20px',
                    cursor: 'pointer',
                    padding: '4px'
                  }}
                >
                  ✕
                </button>
              </div>
            </div>

            {/* Modal Body */}
            <div style={{
              padding: '20px 24px',
              overflowY: 'auto',
              display: 'flex',
              flexDirection: 'column',
              gap: '16px'
            }}>
              {/* Summary Metrics */}
              <div style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))',
                gap: '12px'
              }}>
                <div style={{ background: '#27272a', padding: '12px 14px', borderRadius: '10px', border: '1px solid #3f3f46' }}>
                  <div style={{ fontSize: '11px', color: '#a1a1aa' }}>Audit Verdict</div>
                  <div style={{ fontSize: '16px', fontWeight: '700', color: auditData.summary?.verdict === 'pass' ? '#4ade80' : auditData.summary?.verdict === 'major_rewrite' ? '#f87171' : '#fbbf24', textTransform: 'capitalize' }}>
                    {auditData.summary?.verdict || 'Reviewed'}
                  </div>
                </div>

                <div style={{ background: '#27272a', padding: '12px 14px', borderRadius: '10px', border: '1px solid #3f3f46' }}>
                  <div style={{ fontSize: '11px', color: '#a1a1aa' }}>Patches / Affected</div>
                  <div style={{ fontSize: '16px', fontWeight: '700', color: auditData.requires_approval ? '#fca5a5' : '#38bdf8' }}>
                    {auditData.patch_count} / {auditData.total_segments} ({auditData.patch_percentage}%)
                  </div>
                </div>

                <div style={{ background: '#27272a', padding: '12px 14px', borderRadius: '10px', border: '1px solid #3f3f46' }}>
                  <div style={{ fontSize: '11px', color: '#a1a1aa' }}>Shadow Sentences</div>
                  <div style={{ fontSize: '16px', fontWeight: '700', color: '#f4f4f5' }}>
                    {auditData.summary?.shadow_count || 0}
                  </div>
                </div>

                <div style={{ background: '#27272a', padding: '12px 14px', borderRadius: '10px', border: '1px solid #3f3f46' }}>
                  <div style={{ fontSize: '11px', color: '#a1a1aa' }}>Est. Duration</div>
                  <div style={{ fontSize: '16px', fontWeight: '700', color: '#f4f4f5' }}>
                    ~{auditData.summary?.estimated_minutes || scriptStats.estimatedDurationMinutes} mins
                  </div>
                </div>
              </div>

              {/* Top Issues Alert Box if any */}
              {auditData.summary?.top_issues && auditData.summary.top_issues.length > 0 && (
                <div style={{
                  background: 'rgba(245, 158, 11, 0.1)',
                  border: '1px solid rgba(245, 158, 11, 0.3)',
                  borderRadius: '10px',
                  padding: '12px 16px'
                }}>
                  <div style={{ fontSize: '12px', fontWeight: '700', color: '#fbbf24', marginBottom: '6px' }}>
                    Key Findings from Auditor:
                  </div>
                  <ul style={{ margin: 0, paddingLeft: '18px', fontSize: '12px', color: '#fef3c7', lineHeight: '1.6' }}>
                    {auditData.summary.top_issues.map((issue, idx) => (
                      <li key={idx}>{issue}</li>
                    ))}
                  </ul>
                </div>
              )}

              {/* Patches List */}
              <div>
                <div style={{ fontSize: '13px', fontWeight: '700', color: '#e4e4e7', marginBottom: '8px', display: 'flex', justifyContent: 'space-between' }}>
                  <span>Proposed Patches ({auditData.patches?.length || 0})</span>
                  <span style={{ fontSize: '11px', color: '#71717a' }}>Changes will only be applied if approved</span>
                </div>

                {(!auditData.patches || auditData.patches.length === 0) ? (
                  <div style={{
                    padding: '24px',
                    textAlign: 'center',
                    background: '#27272a',
                    borderRadius: '10px',
                    color: '#86efac',
                    fontSize: '13px'
                  }}>
                    🎉 <strong>All Clean!</strong> Zero patches required. The script conforms with all ESL shadowing and TTS rules.
                  </div>
                ) : (
                  <div style={{
                    display: 'flex',
                    flexDirection: 'column',
                    gap: '10px',
                    maxHeight: '340px',
                    overflowY: 'auto',
                    paddingRight: '4px'
                  }}>
                    {auditData.patches.map((p, pIdx) => {
                      const origSeg = auditData.original_script?.segments?.find(s => s.id === p.id);
                      return (
                        <div
                          key={pIdx}
                          style={{
                            background: '#27272a',
                            border: '1px solid #3f3f46',
                            borderRadius: '8px',
                            padding: '12px 14px',
                            display: 'flex',
                            flexDirection: 'column',
                            gap: '8px'
                          }}
                        >
                          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                              <span style={{
                                background: p.action === 'replace' ? '#ea580c' : p.action === 'delete' ? '#dc2626' : '#16a34a',
                                color: '#fff',
                                fontSize: '10px',
                                fontWeight: '700',
                                padding: '2px 6px',
                                borderRadius: '4px',
                                textTransform: 'uppercase'
                              }}>
                                {p.action}
                              </span>
                              <span style={{ fontFamily: 'monospace', fontSize: '12px', color: '#38bdf8', fontWeight: 'bold' }}>
                                {p.id}
                              </span>
                            </div>
                            <span style={{ fontSize: '11px', color: '#d4d4d8', fontStyle: 'italic' }}>
                              {p.reason}
                            </span>
                          </div>

                          {/* Detail / Diff */}
                          {p.action === 'replace' && (
                            <div style={{ fontSize: '12px', display: 'flex', flexDirection: 'column', gap: '4px' }}>
                              {origSeg && (
                                <div style={{ color: '#f87171', background: 'rgba(239, 68, 68, 0.1)', padding: '4px 8px', borderRadius: '4px' }}>
                                  <strong style={{ fontSize: '10px' }}>BEFORE:</strong> "{origSeg.text}" {origSeg.spoken ? `[spoken: ${origSeg.spoken}]` : ''}
                                </div>
                              )}
                              <div style={{ color: '#4ade80', background: 'rgba(34, 197, 94, 0.1)', padding: '4px 8px', borderRadius: '4px' }}>
                                <strong style={{ fontSize: '10px' }}>AFTER:</strong> "{p.segment?.text}" {p.segment?.spoken ? <span style={{ color: '#38bdf8' }}>[spoken: "{p.segment.spoken}"]</span> : ''}
                              </div>
                            </div>
                          )}

                          {p.action === 'delete' && (
                            <div style={{ fontSize: '12px', color: '#f87171', background: 'rgba(239, 68, 68, 0.1)', padding: '4px 8px', borderRadius: '4px' }}>
                              <strong style={{ fontSize: '10px' }}>REMOVED:</strong> "{origSeg?.text || p.id}"
                            </div>
                          )}

                          {p.action === 'insert_after' && (
                            <div style={{ fontSize: '12px', color: '#4ade80', background: 'rgba(34, 197, 94, 0.1)', padding: '4px 8px', borderRadius: '4px' }}>
                              <strong style={{ fontSize: '10px' }}>INSERTED ({p.segment?.id}):</strong> "{p.segment?.text}"
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            </div>

            {/* Modal Footer Controls */}
            <div style={{
              padding: '16px 24px',
              borderTop: '1px solid #27272a',
              background: '#121215',
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              flexWrap: 'wrap',
              gap: '12px'
            }}>
              <button
                type="button"
                onClick={() => { setAuditModalOpen(false); setPendingRenderPreview(null); }}
                style={{
                  background: 'transparent',
                  border: '1px solid #3f3f46',
                  color: '#d4d4d8',
                  padding: '8px 16px',
                  borderRadius: '8px',
                  fontSize: '13px',
                  cursor: 'pointer'
                }}
              >
                Cancel
              </button>

              <div style={{ display: 'flex', gap: '10px', flexWrap: 'wrap' }}>
                <button
                  type="button"
                  onClick={handleApplyPatchesToEditor}
                  title="Apply changes into JSON editor to review or edit manually"
                  style={{
                    background: '#27272a',
                    border: '1px solid #0284c7',
                    color: '#38bdf8',
                    padding: '8px 14px',
                    borderRadius: '8px',
                    fontSize: '13px',
                    fontWeight: '600',
                    cursor: 'pointer'
                  }}
                >
                  ✏️ Apply to Editor Only
                </button>

                {pendingRenderPreview !== null && (
                  <button
                    type="button"
                    onClick={handleIgnoreAndRender}
                    title="Ignore patches and render video with your original script"
                    style={{
                      background: '#3f3f46',
                      border: 'none',
                      color: '#f4f4f5',
                      padding: '8px 14px',
                      borderRadius: '8px',
                      fontSize: '13px',
                      fontWeight: '600',
                      cursor: 'pointer'
                    }}
                  >
                    🚫 Keep Original & Render
                  </button>
                )}

                <button
                  type="button"
                  onClick={pendingRenderPreview !== null ? handleApproveAndRender : handleApplyPatchesToEditor}
                  style={{
                    background: 'linear-gradient(135deg, #16a34a 0%, #15803d 100%)',
                    border: 'none',
                    color: '#fff',
                    padding: '8px 18px',
                    borderRadius: '8px',
                    fontSize: '13px',
                    fontWeight: '700',
                    cursor: 'pointer',
                    boxShadow: '0 4px 12px rgba(22, 163, 74, 0.4)'
                  }}
                >
                  {pendingRenderPreview !== null ? '✅ Approve & Render Video' : '✅ Apply All Patches'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
