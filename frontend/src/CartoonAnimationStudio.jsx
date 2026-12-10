import { useState, useEffect } from 'react'

const API_BASE = 'http://localhost:8000'

export default function CartoonAnimationStudio() {
  const [subTab, setSubTab] = useState('images') // 'images' | 'video'
  const [projectName, setProjectName] = useState('')
  const [scriptText, setScriptText] = useState('')
  const [forceRegen, setForceRegen] = useState(false)

  const [projects, setProjects] = useState([])
  const [selectedSlug, setSelectedSlug] = useState('')
  const [projectDetails, setProjectDetails] = useState(null)

  const [job, setJob] = useState(null)
  const [error, setError] = useState('')
  const [regenId, setRegenId] = useState(null)
  const [editedActions, setEditedActions] = useState({})

  const fetchProjects = async () => {
    try {
      const res = await fetch(`${API_BASE}/api/cartoon/projects`)
      const data = await res.json()
      const list = data.projects || []
      setProjects(list)
      if (!selectedSlug && list.length > 0) {
        setSelectedSlug(list[0].project_slug)
      }
    } catch (e) {
      console.error('Failed to fetch cartoon projects:', e)
    }
  }

  const fetchProjectDetails = async (slug) => {
    if (!slug) return
    try {
      const res = await fetch(`${API_BASE}/api/cartoon/projects/${slug}`)
      if (!res.ok) return
      const data = await res.json()
      setProjectDetails(data)
      const actions = {}
      for (const img of data.images || []) {
        actions[img.id] = img.scene_action || ''
      }
      setEditedActions(actions)
    } catch (e) {
      console.error('Failed to fetch project details:', e)
    }
  }

  useEffect(() => {
    fetchProjects()
  }, [])

  useEffect(() => {
    if (selectedSlug) {
      fetchProjectDetails(selectedSlug)
    }
  }, [selectedSlug])

  useEffect(() => {
    if (!job || job.status === 'completed' || job.status === 'failed') return
    const timer = setInterval(async () => {
      try {
        const res = await fetch(`${API_BASE}/api/cartoon/jobs/${job.job_id}`)
        if (!res.ok) return
        const data = await res.json()
        setJob(data)
        if (data.status === 'completed') {
          await fetchProjects()
          if (data.project_slug) {
            setSelectedSlug(data.project_slug)
            await fetchProjectDetails(data.project_slug)
          }
        }
      } catch (e) {
        console.error('Polling error:', e)
      }
    }, 1500)
    return () => clearInterval(timer)
  }, [job])

  const handleGenerateImages = async (e) => {
    e.preventDefault()
    setError('')
    if (!scriptText.trim()) {
      setError('Please paste your 4-chunk JSON (or merged script JSON) first.')
      return
    }
    try {
      const res = await fetch(`${API_BASE}/api/cartoon/generate-images`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          project_name: projectName.trim() || null,
          script_text: scriptText,
          force: forceRegen,
        }),
      })
      const data = await res.json()
      if (!res.ok) {
        setError(data.detail || 'Failed to start image generation.')
        return
      }
      setSelectedSlug(data.project_slug)
      setJob({
        job_id: data.job_id,
        type: 'images',
        status: 'running',
        project_slug: data.project_slug,
        progress: 0,
        total: data.total_segments,
        message: `Starting image generation (${data.total_segments} segments)...`,
      })
    } catch (e) {
      setError(e.message)
    }
  }

  const handleRegenerateSingle = async (segId) => {
    if (!selectedSlug) return
    setRegenId(segId)
    setError('')
    try {
      const res = await fetch(`${API_BASE}/api/cartoon/regenerate-image/${selectedSlug}/${segId}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          scene_action: editedActions[segId] ?? null,
        }),
      })
      const data = await res.json()
      if (!res.ok) {
        setError(data.detail || `Failed to regenerate segment ${segId}`)
      } else {
        await fetchProjectDetails(selectedSlug)
      }
    } catch (e) {
      setError(e.message)
    } finally {
      setRegenId(null)
    }
  }

  const handleBuildVideo = async () => {
    setError('')
    if (!selectedSlug) {
      setError('Select a project with generated images first.')
      return
    }
    try {
      const res = await fetch(`${API_BASE}/api/cartoon/build-video`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          project_slug: selectedSlug,
          script_text: scriptText.trim() || null,
        }),
      })
      const data = await res.json()
      if (!res.ok) {
        setError(data.detail || 'Failed to start video build.')
        return
      }
      setJob({
        job_id: data.job_id,
        type: 'video',
        status: 'running',
        project_slug: data.project_slug,
        progress: 0,
        total: (data.total_segments || 1) * 2,
        message: 'Starting Gemini 3.8 Flash TTS & FFmpeg render...',
      })
    } catch (e) {
      setError(e.message)
    }
  }

  const pct = job && job.total > 0 ? Math.min(100, Math.round((job.progress / job.total) * 100)) : 0

  return (
    <div style={{ maxWidth: '1200px', margin: '0 auto', padding: '20px', color: '#f4f4f5' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px', marginBottom: '20px' }}>
        <div>
          <h2 style={{ margin: 0, fontSize: '24px', color: '#fff' }}>🎨 Cartoon Animation Studio</h2>
          <p style={{ margin: '4px 0 0', fontSize: '13px', color: '#a1a1aa' }}>
            Step 1: Generate numbered segment images from your JSON script → Step 2: Generate Gemini 3.8 Flash TTS audio &amp; assemble video in output/ (no YouTube upload).
          </p>
        </div>

        <div style={{ display: 'flex', gap: '8px', background: 'rgba(255,255,255,0.05)', padding: '5px', borderRadius: '10px', border: '1px solid rgba(255,255,255,0.1)' }}>
          <button
            type="button"
            onClick={() => setSubTab('images')}
            style={{
              padding: '9px 16px',
              borderRadius: '8px',
              border: 'none',
              cursor: 'pointer',
              fontWeight: '600',
              fontSize: '13px',
              background: subTab === 'images' ? '#f59e0b' : 'transparent',
              color: subTab === 'images' ? '#111827' : '#d4d4d8',
            }}
          >
            1. Generate Images
          </button>
          <button
            type="button"
            onClick={() => setSubTab('video')}
            style={{
              padding: '9px 16px',
              borderRadius: '8px',
              border: 'none',
              cursor: 'pointer',
              fontWeight: '600',
              fontSize: '13px',
              background: subTab === 'video' ? '#10b981' : 'transparent',
              color: subTab === 'video' ? '#111827' : '#d4d4d8',
            }}
          >
            2. Build Video (Audio + Concat)
          </button>
        </div>
      </div>

      {error && (
        <div style={{ background: 'rgba(239,68,68,0.15)', border: '1px solid #ef4444', color: '#fecaca', padding: '12px 16px', borderRadius: '8px', marginBottom: '16px', fontSize: '13px' }}>
          ⚠️ {error}
        </div>
      )}

      {job && (
        <div style={{ background: 'rgba(255,255,255,0.04)', border: '1px solid rgba(255,255,255,0.12)', borderRadius: '10px', padding: '14px 16px', marginBottom: '20px' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '13px', marginBottom: '8px' }}>
            <span>
              <strong>{job.type === 'images' ? '🖼️ Image Generation' : '🎬 Video Build'}</strong> ({job.project_slug}) — {job.message}
            </span>
            <span>{pct}% ({job.progress}/{job.total})</span>
          </div>
          <div style={{ width: '100%', height: '8px', background: 'rgba(255,255,255,0.1)', borderRadius: '999px', overflow: 'hidden' }}>
            <div style={{
              width: `${pct}%`,
              height: '100%',
              background: job.status === 'failed' ? '#ef4444' : job.status === 'completed' ? '#10b981' : '#f59e0b',
              transition: 'width 0.3s ease',
            }} />
          </div>
        </div>
      )}

      {subTab === 'images' && (
        <div>
          <form onSubmit={handleGenerateImages} style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.1)', borderRadius: '12px', padding: '18px', marginBottom: '22px' }}>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr auto', gap: '12px', alignItems: 'end', marginBottom: '12px' }}>
              <div>
                <label style={{ display: 'block', fontSize: '12px', color: '#a1a1aa', marginBottom: '6px' }}>
                  Project / Folder Name (saved to <code>output/&lt;project&gt;/images/001.png...</code>)
                </label>
                <input
                  type="text"
                  value={projectName}
                  onChange={(e) => setProjectName(e.target.value)}
                  placeholder="Optional (auto-uses script title if blank)"
                  style={{ width: '100%', padding: '10px 12px', borderRadius: '8px', border: '1px solid rgba(255,255,255,0.15)', background: '#18181b', color: '#fff', fontSize: '14px', boxSizing: 'border-box' }}
                />
              </div>
              <label style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '13px', color: '#d4d4d8', cursor: 'pointer', paddingBottom: '10px' }}>
                <input type="checkbox" checked={forceRegen} onChange={(e) => setForceRegen(e.target.checked)} />
                Overwrite existing images
              </label>
            </div>

            <label style={{ display: 'block', fontSize: '12px', color: '#a1a1aa', marginBottom: '6px' }}>
              Paste Script JSON (single merged JSON, or paste Chunks 1–4 back-to-back)
            </label>
            <textarea
              rows={10}
              value={scriptText}
              onChange={(e) => setScriptText(e.target.value)}
              placeholder='Paste Chunk 1, Chunk 2, Chunk 3, Chunk 4 JSON here...'
              style={{ width: '100%', padding: '12px', borderRadius: '8px', border: '1px solid rgba(255,255,255,0.15)', background: '#09090b', color: '#e4e4e7', fontFamily: 'monospace', fontSize: '12px', boxSizing: 'border-box', marginBottom: '14px' }}
            />

            <div style={{ display: 'flex', gap: '12px', alignItems: 'center', flexWrap: 'wrap' }}>
              <button
                type="submit"
                disabled={job?.status === 'running'}
                style={{ padding: '11px 20px', borderRadius: '8px', border: 'none', background: '#f59e0b', color: '#111827', fontWeight: '700', cursor: 'pointer', fontSize: '14px' }}
              >
                {job?.status === 'running' && job?.type === 'images' ? '⏳ Generating Images...' : '🖼️ Generate Numbered Images'}
              </button>

              {selectedSlug && (
                <button
                  type="button"
                  onClick={() => setSubTab('video')}
                  style={{ padding: '11px 18px', borderRadius: '8px', border: '1px solid #10b981', background: 'rgba(16,185,129,0.12)', color: '#6ee7b7', fontWeight: '600', cursor: 'pointer', fontSize: '14px' }}
                >
                  Next: Build Video with "{selectedSlug}" →
                </button>
              )}
            </div>
          </form>

          {projects.length > 0 && (
            <div style={{ marginBottom: '16px', display: 'flex', gap: '10px', alignItems: 'center', flexWrap: 'wrap' }}>
              <span style={{ fontSize: '13px', color: '#a1a1aa' }}>Inspect Project Images:</span>
              <select
                value={selectedSlug}
                onChange={(e) => setSelectedSlug(e.target.value)}
                style={{ padding: '8px 12px', borderRadius: '8px', border: '1px solid rgba(255,255,255,0.15)', background: '#18181b', color: '#fff', fontSize: '13px' }}
              >
                {projects.map((p) => (
                  <option key={p.project_slug} value={p.project_slug}>
                    {p.project_slug} ({p.image_count}/{p.segment_count} images)
                  </option>
                ))}
              </select>
            </div>
          )}

          {projectDetails && projectDetails.images && projectDetails.images.length > 0 && (
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(300px, 1fr))', gap: '16px' }}>
              {projectDetails.images.map((item) => (
                <div key={item.id} style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.1)', borderRadius: '10px', overflow: 'hidden', display: 'flex', flexDirection: 'column' }}>
                  <div style={{ aspectRatio: '16/9', background: '#09090b', display: 'flex', alignItems: 'center', justifyContent: 'center', position: 'relative' }}>
                    {item.image_url ? (
                      <img src={`${API_BASE}${item.image_url}`} alt={`Segment ${item.id}`} style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
                    ) : (
                      <span style={{ fontSize: '12px', color: '#71717a' }}>Not generated yet</span>
                    )}
                    <span style={{ position: 'absolute', top: '8px', left: '8px', background: 'rgba(0,0,0,0.75)', color: '#fff', padding: '3px 8px', borderRadius: '6px', fontSize: '11px', fontWeight: '700' }}>
                      #{String(item.id).padStart(3, '0')} · {item.frame_type} · {item.shot}
                    </span>
                  </div>
                  <div style={{ padding: '12px', display: 'flex', flexDirection: 'column', gap: '8px', flex: 1 }}>
                    <div style={{ fontSize: '12px', color: '#e4e4e7', lineHeight: 1.4 }}>{item.text}</div>
                    <textarea
                      rows={2}
                      value={editedActions[item.id] ?? ''}
                      onChange={(e) => setEditedActions((prev) => ({ ...prev, [item.id]: e.target.value }))}
                      placeholder="Scene action prompt..."
                      style={{ width: '100%', padding: '6px 8px', borderRadius: '6px', border: '1px solid rgba(255,255,255,0.12)', background: '#18181b', color: '#a1a1aa', fontSize: '11px', boxSizing: 'border-box' }}
                    />
                    <button
                      type="button"
                      disabled={regenId === item.id}
                      onClick={() => handleRegenerateSingle(item.id)}
                      style={{ marginTop: 'auto', padding: '7px 10px', borderRadius: '6px', border: '1px solid rgba(245,158,11,0.5)', background: 'rgba(245,158,11,0.1)', color: '#fcd34d', fontSize: '12px', fontWeight: '600', cursor: 'pointer' }}
                    >
                      {regenId === item.id ? '⏳ Regenerating...' : '🔄 Regenerate Image'}
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {subTab === 'video' && (
        <div style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.1)', borderRadius: '12px', padding: '20px' }}>
          <h3 style={{ marginTop: 0, fontSize: '18px' }}>🎬 Step 2: Generate Gemini 3.8 Flash Audio &amp; Build Video</h3>
          <p style={{ fontSize: '13px', color: '#a1a1aa', marginBottom: '16px' }}>
            Select the project folder whose numbered images you generated in Step 1. We will synthesize narration per segment with <code>gemini-3.8-flash-tts</code>, apply motion/overlays/transitions, and save the final <code>.mp4</code> in <code>output/</code>.
          </p>

          <div style={{ marginBottom: '16px' }}>
            <label style={{ display: 'block', fontSize: '12px', color: '#a1a1aa', marginBottom: '6px' }}>Select Project Folder</label>
            <select
              value={selectedSlug}
              onChange={(e) => setSelectedSlug(e.target.value)}
              style={{ width: '100%', maxWidth: '520px', padding: '10px 12px', borderRadius: '8px', border: '1px solid rgba(255,255,255,0.15)', background: '#18181b', color: '#fff', fontSize: '14px' }}
            >
              {projects.length === 0 && <option value="">No projects yet — generate images in Tab 1 first</option>}
              {projects.map((p) => (
                <option key={p.project_slug} value={p.project_slug}>
                  {p.project_slug} — {p.image_count}/{p.segment_count} images {p.has_video ? '✅ Video Ready' : ''}
                </option>
              ))}
            </select>
          </div>

          <button
            type="button"
            disabled={!selectedSlug || job?.status === 'running'}
            onClick={handleBuildVideo}
            style={{ padding: '12px 22px', borderRadius: '8px', border: 'none', background: '#10b981', color: '#111827', fontWeight: '700', cursor: 'pointer', fontSize: '14px' }}
          >
            {job?.status === 'running' && job?.type === 'video' ? '⏳ Building Audio & Video...' : '🚀 Generate Gemini Audio & Build Video'}
          </button>

          {projectDetails && projectDetails.has_video && projectDetails.video_url && (
            <div style={{ marginTop: '24px', borderTop: '1px solid rgba(255,255,255,0.1)', paddingTop: '20px' }}>
              <h4 style={{ margin: '0 0 12px', color: '#6ee7b7' }}>✅ Video Saved Locally: <code>output/{selectedSlug}/{selectedSlug}.mp4</code></h4>
              <video
                key={projectDetails.video_url}
                controls
                src={`${API_BASE}${projectDetails.video_url}`}
                style={{ width: '100%', maxWidth: '860px', borderRadius: '10px', background: '#000', marginBottom: '12px' }}
              />
              <div style={{ display: 'flex', gap: '12px', flexWrap: 'wrap', fontSize: '13px' }}>
                <a href={`${API_BASE}${projectDetails.video_url}`} download style={{ color: '#6ee7b7' }}>⬇️ Download MP4</a>
                {projectDetails.srt_url && <a href={`${API_BASE}${projectDetails.srt_url}`} download style={{ color: '#93c5fd' }}>⬇️ Download SRT</a>}
                {projectDetails.chapters_url && <a href={`${API_BASE}${projectDetails.chapters_url}`} download style={{ color: '#fcd34d' }}>⬇️ Download Chapters</a>}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

