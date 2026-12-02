'use client';

import { useEffect, useMemo, useRef, useState } from 'react';

const initial = {
  brand: 'Creator Retention Coach',
  product: 'Creator analytics',
  objective: 'Improve content retention',
  audience: 'Video creators',
  tone: 'Helpful and professional',
  colors: '#18243D, #FFB347',
  platforms: 'Instagram, LinkedIn',
  duration: '7',
};
const fields = [
  ['brand', 'Brand'], ['product', 'Product or service'], ['objective', 'Objective'],
  ['audience', 'Audience'], ['tone', 'Brand tone'], ['colors', 'Brand colors (hex)'],
  ['platforms', 'Platforms'], ['duration', 'Duration (days)'],
];
const supabaseUrl = (process.env.NEXT_PUBLIC_SUPABASE_URL || '').replace(/\/$/, '');
const supabasePublishableKey = process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY || '';
const authConfigured = Boolean(supabaseUrl && supabasePublishableKey);
const tabs = [
  ['creative', 'Creative'], ['copy', 'Copy'], ['calendar', 'Calendar'], ['collaboration', 'Collaboration'],
];
const templates = [
  ['editorial', 'Editorial'], ['analytics', 'Analytics'], ['spotlight', 'Spotlight'],
];

async function api(path, options, accessToken) {
  const headers = new Headers(options?.headers || {});
  headers.set('Authorization', `Bearer ${accessToken}`);
  const response = await fetch(path, { ...options, headers });
  if (!response.ok) {
    const error = new Error(`Request failed (${response.status})`);
    error.status = response.status;
    throw error;
  }
  return response.json();
}

export default function Dashboard() {
  const [brief, setBrief] = useState(initial);
  const [campaign, setCampaign] = useState(null);
  const [campaignHistory, setCampaignHistory] = useState([]);
  const [session, setSession] = useState(null);
  const sessionRef = useRef(null);
  const refreshPromiseRef = useRef(null);
  const [previewUrl, setPreviewUrl] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [authBusy, setAuthBusy] = useState(false);
  const [authError, setAuthError] = useState('');
  const [busy, setBusy] = useState(false);
  const [loadingSaved, setLoadingSaved] = useState(false);
  const [error, setError] = useState('');
  const [activeTab, setActiveTab] = useState('creative');
  const [selectedTemplate, setSelectedTemplate] = useState('analytics');
  const [liveEnabled, setLiveEnabled] = useState(false);
  const [liveConfirmed, setLiveConfirmed] = useState(false);
  const [qualityReviewEnabled, setQualityReviewEnabled] = useState(false);
  const liveAttemptRef = useRef(null);
  const qualityReviewAttemptRef = useRef(null);

  function updateSession(value) {
    sessionRef.current = value;
    setSession(value);
  }

  async function getAccessToken() {
    const current = sessionRef.current;
    if (!current) throw new Error('Sign in to continue.');
    if (Date.now() < current.expiresAt - 30_000) return current.accessToken;
    if (!refreshPromiseRef.current) {
      refreshPromiseRef.current = (async () => {
        const response = await fetch(`${supabaseUrl}/auth/v1/token?grant_type=refresh_token`, {
          method: 'POST',
          headers: { apikey: supabasePublishableKey, 'Content-Type': 'application/json' },
          body: JSON.stringify({ refresh_token: current.refreshToken }),
        });
        if (!response.ok) throw new Error('Session expired. Sign in again.');
        const value = await response.json();
        if (!value.access_token || !value.refresh_token) throw new Error('Supabase Auth returned no refreshed session.');
        const refreshed = { accessToken: value.access_token, refreshToken: value.refresh_token,
          expiresAt: Date.now() + Number(value.expires_in || 0) * 1000 };
        if (sessionRef.current === current) sessionRef.current = refreshed;
        return refreshed.accessToken;
      })().catch(error => {
        if (sessionRef.current === current) updateSession(null);
        throw error;
      }).finally(() => { refreshPromiseRef.current = null; });
    }
    return refreshPromiseRef.current;
  }

  useEffect(() => {
    if (!session) return undefined;
    let active = true;
    setLoadingSaved(true);
    getAccessToken().then(accessToken => api('/api/campaigns', {}, accessToken))
      .then(value => {
        if (!active) return;
        setCampaignHistory(value.items || []);
        setCampaign(value.items?.[0] || null);
        setError('');
      })
      .catch(e => { if (active) setError(`Campaign history could not be loaded: ${e.message}`); })
      .finally(() => { if (active) setLoadingSaved(false); });
    return () => { active = false; };
  }, [session]);

  useEffect(() => {
    if (!session) {
      setLiveEnabled(false);
      setLiveConfirmed(false);
      setQualityReviewEnabled(false);
      return undefined;
    }
    let active = true;
    getAccessToken()
      .then(accessToken => api('/api/live/status', {}, accessToken))
      .then(value => { if (active) setLiveEnabled(value.enabled === true); })
      .catch(() => { if (active) setLiveEnabled(false); });
    getAccessToken()
      .then(accessToken => api('/api/quality-review/status', {}, accessToken))
      .then(value => { if (active) setQualityReviewEnabled(value.enabled === true); })
      .catch(() => { if (active) setQualityReviewEnabled(false); });
    return () => { active = false; };
  }, [session]);

  useEffect(() => {
    if (!session || !campaign) return undefined;
    let active = true;
    let objectUrl;
    getAccessToken().then(accessToken => fetch(`/api/campaigns/${campaign.campaign_id}/graphic-preview?template=${selectedTemplate}`, {
      headers: { Authorization: `Bearer ${accessToken}` },
    })).then(response => {
      if (!response.ok) throw new Error(`Preview unavailable (${response.status})`);
      return response.blob();
    }).then(blob => {
      if (!active) return;
      objectUrl = URL.createObjectURL(blob);
      setPreviewUrl(objectUrl);
    }).catch(e => { if (active) setError(e.message); });
    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
      setPreviewUrl('');
    };
  }, [session, campaign?.campaign_id, selectedTemplate]);

  const platforms = useMemo(() => [...new Set((campaign?.calendar || []).map(row => row.platform))], [campaign]);
  const mode = loadingSaved ? 'LOADING PRIVATE HISTORY' : !campaign ? 'NO CAMPAIGN SELECTED' : campaign.mode;

  async function signIn(event) {
    event.preventDefault();
    setAuthBusy(true);
    setAuthError('');
    try {
      const response = await fetch(`${supabaseUrl}/auth/v1/token?grant_type=password`, {
        method: 'POST',
        headers: { apikey: supabasePublishableKey, 'Content-Type': 'application/json' },
        body: JSON.stringify({ email, password }),
      });
      if (!response.ok) throw new Error('Sign-in failed. Check the account and password.');
      const value = await response.json();
      if (!value.access_token || value.token_type?.toLowerCase() !== 'bearer') {
        throw new Error('Supabase Auth returned no usable access token.');
      }
      if (!value.refresh_token) throw new Error('Supabase Auth returned no refresh token.');
      updateSession({ accessToken: value.access_token, refreshToken: value.refresh_token,
        expiresAt: Date.now() + Number(value.expires_in || 0) * 1000 });
      setPassword('');
    } catch (e) {
      setAuthError(e.message || 'Sign-in failed.');
    } finally {
      setAuthBusy(false);
    }
  }

  async function signOut() {
    const current = sessionRef.current;
    if (current && authConfigured) {
      try {
        await fetch(`${supabaseUrl}/auth/v1/logout`, {
          method: 'POST',
          headers: { apikey: supabasePublishableKey, Authorization: `Bearer ${current.accessToken}` },
        });
      } catch { /* Local session is cleared even when revocation cannot be reached. */ }
    }
    updateSession(null);
    setCampaign(null);
    setCampaignHistory([]);
    setPreviewUrl('');
    setError('');
    setLiveConfirmed(false);
    liveAttemptRef.current = null;
  }

  async function generate(event) {
    event.preventDefault();
    setBusy(true);
    setError('');
    setCampaign(null);
    try {
      const payload = {
        ...brief,
        colors: brief.colors.split(',').map(value => value.trim()).filter(Boolean),
        platforms: brief.platforms.split(',').map(value => value.trim()).filter(Boolean),
        duration: Number(brief.duration),
      };
      const created = await api('/api/campaigns', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
      }, await getAccessToken());
      setCampaign(created);
      setCampaignHistory(history => [created, ...history.filter(item => item.campaign_id !== created.campaign_id)]);
      setActiveTab('creative');
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }

  async function generateLive() {
    if (!liveEnabled || !liveConfirmed || busy) return;
    const payload = {
      ...brief,
      colors: brief.colors.split(',').map(value => value.trim()).filter(Boolean),
      platforms: brief.platforms.split(',').map(value => value.trim()).filter(Boolean),
      duration: Number(brief.duration),
      confirm_live_generation: true,
    };
    const fingerprint = JSON.stringify(payload);
    if (liveAttemptRef.current && liveAttemptRef.current.fingerprint !== fingerprint) {
      setError('A live attempt may still be unresolved. Keep the original brief and reuse its idempotency key before starting another request.');
      return;
    }
    if (!liveAttemptRef.current) {
      liveAttemptRef.current = { key: crypto.randomUUID(), fingerprint };
    }
    setBusy(true);
    setError('');
    try {
      const created = await api('/api/live/campaigns', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Idempotency-Key': liveAttemptRef.current.key },
        body: JSON.stringify(payload),
      }, await getAccessToken());
      liveAttemptRef.current = null;
      setLiveConfirmed(false);
      setCampaign(created);
      setCampaignHistory(history => [created, ...history.filter(item => item.campaign_id !== created.campaign_id)]);
      setActiveTab('creative');
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }

  async function review(approve) {
    setBusy(true);
    setError('');
    try {
      const decided = await api(`/api/campaigns/${campaign.campaign_id}/approve`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ approve }),
      }, await getAccessToken());
      setCampaign(decided);
      setCampaignHistory(history => history.map(item => item.campaign_id === decided.campaign_id ? decided : item));
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }

  async function reviewQuality() {
    if (!qualityReviewEnabled || !campaign || campaign.status !== 'pending_human_approval' || busy) return;
    if (!qualityReviewAttemptRef.current
        || qualityReviewAttemptRef.current.campaignId !== campaign.campaign_id) {
      qualityReviewAttemptRef.current = { campaignId: campaign.campaign_id, key: crypto.randomUUID() };
    }
    setBusy(true);
    setError('');
    try {
      const reviewed = await api(`/api/campaigns/${campaign.campaign_id}/quality-review`, {
        method: 'POST', headers: { 'Content-Type': 'application/json',
          'Idempotency-Key': qualityReviewAttemptRef.current.key },
        body: JSON.stringify({ confirm_adal_review: true }),
      }, await getAccessToken());
      qualityReviewAttemptRef.current = null;
      setCampaign(reviewed);
      setCampaignHistory(history => history.map(item => item.campaign_id === reviewed.campaign_id ? reviewed : item));
    } catch (e) {
      if (e.status && e.status !== 409) qualityReviewAttemptRef.current = null;
      setError(e.status === 503
        ? 'AdaL did not provide a completed review. Campaign content and human approval status are unchanged.'
        : e.message);
    } finally { setBusy(false); }
  }

  async function download(graphic, format = 'png') {
    setBusy(true);
    setError('');
    try {
      const response = await fetch(`/api/campaigns/${campaign.campaign_id}/export?graphic=${graphic}&format=${format}`, {
        headers: { Authorization: `Bearer ${await getAccessToken()}` },
      });
      if (!response.ok) throw new Error(`Export failed (${response.status})`);
      const url = URL.createObjectURL(await response.blob());
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = 'campaign.zip';
      anchor.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }

  if (!authConfigured || !session) {
    return (
      <main className="dashboard-shell">
        <section className="panel" style={{ maxWidth: 520, margin: '10vh auto' }}>
          <span className="eyebrow">CAMPAIGN STUDIO</span>
          <h1>CampaignCrew <em>AI</em></h1>
          {!authConfigured ? <p role="alert" className="error">Owner setup required: configure the public Supabase URL and publishable key for this local frontend, and the server-only Auth issuer and HS256 secret for FastAPI.</p> : <>
            <p className="muted">Sign in with an existing CampaignCrew Supabase Auth account to open private campaign history. No account is created here.</p>
            <form onSubmit={signIn}>
              <label>Email<input autoComplete="username" type="email" required value={email} onChange={event => setEmail(event.target.value)} /></label>
              <label>Password<input autoComplete="current-password" type="password" required value={password} onChange={event => setPassword(event.target.value)} /></label>
              {authError && <p role="alert" className="error">{authError}</p>}
              <button disabled={authBusy}>{authBusy ? 'Signing in…' : 'Sign in'}</button>
            </form>
          </>}
        </section>
      </main>
    );
  }

  return (
    <main className="dashboard-shell">
      <header className="app-header">
        <div>
          <span className="eyebrow">CAMPAIGN STUDIO</span>
          <h1>CampaignCrew <em>AI</em></h1>
          <p>One brief. Two collaborating creative agents. Human-controlled delivery.</p>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}><div className={`mode-pill ${loadingSaved ? 'mode-check' : campaign ? 'mode-demo' : 'mode-empty'}`}><span className="mode-dot" />{mode}</div><button type="button" className="secondary" onClick={signOut}>Sign out</button></div>
      </header>

      <section className="overview" aria-label="Campaign overview">
        <div className="overview-heading">
          <div>
            <span className="eyebrow">CAMPAIGN OVERVIEW</span>
            <h2>{campaign?.visual_concept?.brand || 'Owner review workspace'}</h2>
          </div>
          {campaign && <span className="status-pill">{campaign.status.replaceAll('_', ' ')}</span>}
        </div>
        <div className="metric-grid">
          <article className="metric-card"><span>Campaign days</span><strong>{campaign?.strategy?.duration_days ?? '—'}</strong></article>
          <article className="metric-card"><span>Planned posts</span><strong>{campaign?.calendar?.length ?? '—'}</strong></article>
          <article className="metric-card"><span>Platforms</span><strong>{platforms.length || '—'}</strong><small>{platforms.join(' · ')}</small></article>
          <article className="metric-card"><span>Agent handoffs</span><strong>{campaign?.logs?.filter(log => !String(log.kind || '').startsWith('quality_review_')).length ?? '—'}</strong><small>{campaign?.revision_count ?? 0} revisions</small></article>
        </div>
      </section>

      <div className="workspace-grid">
        <details className="panel brief-panel" open>
          <summary className="panel-title"><span><span className="eyebrow">LOCAL DEMO BUILDER</span><strong>Campaign brief</strong></span><span className="summary-chevron">⌄</span></summary>
          <p className="muted">Build a deterministic local demo. This form never invokes a sponsor or AI model.</p>
          <form onSubmit={generate}>
            {fields.map(([key, label]) => (
              <label key={key}>{label}
                <input
                  required
                  value={brief[key]}
                  type={key === 'duration' ? 'number' : 'text'}
                  min={key === 'duration' ? 1 : undefined}
                  max={key === 'duration' ? 90 : undefined}
                  onChange={event => setBrief({ ...brief, [key]: event.target.value })}
                />
              </label>
            ))}
            <button disabled={busy}>{busy ? 'Working…' : 'Generate demo campaign'}</button>
          </form>
          <section className="live-generation" aria-labelledby="live-title">
            <span className="eyebrow">CONTROLLED LIVE RUN</span>
            <h3 id="live-title">BAND + Lyzr campaign</h3>
            <p className="muted">{liveEnabled
              ? 'One explicit run: at most 2 Lyzr calls, 8 BAND requests, and 0 revisions. An uncertain result is never replayed.'
              : 'Live generation is disabled by the server-side execution and persistence gates.'}</p>
            <label className="live-confirm-label">
              <input type="checkbox" checked={liveConfirmed} disabled={!liveEnabled || busy}
                onChange={event => setLiveConfirmed(event.target.checked)} />
              I authorize one live run for this exact brief.
            </label>
            <button type="button" className="live-button" disabled={!liveEnabled || !liveConfirmed || busy}
              onClick={generateLive}>{busy ? 'Working…' : 'Generate live campaign'}</button>
          </section>
        </details>

        <section className="panel campaign-panel">
          {error && <p role="alert" className="error">{error}</p>}
          {loadingSaved && !campaign && <p className="muted">Loading your private campaign history…</p>}
          {!loadingSaved && !campaign && <p className="muted">No private campaign is selected. Generate a deterministic local demo to add one to your history.</p>}
          {campaign && <>
            <div className="campaign-heading">
              <div>
                <span className="eyebrow">OWNER CAMPAIGN</span>
                <h2>{campaign.visual_concept?.headline || campaign.copy?.headline}</h2>
              </div>
              <span className="badge">{campaign.mode}</span>
            </div>
            {campaignHistory.length > 1 && <label>Campaign history<select value={campaign.campaign_id} onChange={event => setCampaign(campaignHistory.find(item => item.campaign_id === event.target.value) || null)}>{campaignHistory.map(item => <option key={item.campaign_id} value={item.campaign_id}>{item.visual_concept?.brand || item.copy?.headline || item.campaign_id} · {item.status}</option>)}</select></label>}

            <nav className="workspace-tabs" aria-label="Campaign workspace">
              {tabs.map(([key, label]) => (
                <button key={key} type="button" className={activeTab === key ? 'tab active-tab' : 'tab'} onClick={() => setActiveTab(key)} aria-current={activeTab === key ? 'page' : undefined}>{label}</button>
              ))}
            </nav>

            {activeTab === 'creative' && <section className="tab-content" aria-label="Creative preview">
              <div className="brief-context">
                <div><span className="eyebrow">PRODUCT</span><strong>{campaign.brief?.product || campaign.visual_concept?.brand}</strong></div>
                <div><span className="eyebrow">OBJECTIVE</span><strong>{campaign.brief?.objective || campaign.strategy?.objective}</strong></div>
                <div><span className="eyebrow">AUDIENCE</span><strong>{campaign.brief?.audience || campaign.strategy?.audience}</strong></div>
              </div>
              <div className="template-picker" aria-label="Creative layout templates">
                <span>Layout</span>
                {templates.map(([key, label]) => <button key={key} type="button" className={selectedTemplate === key ? 'template-choice selected-template' : 'template-choice'} onClick={() => setSelectedTemplate(key)}>{label}</button>)}
              </div>
              {previewUrl ? <img key={`${campaign.campaign_id}-${selectedTemplate}`} className="graphic-preview" data-template={selectedTemplate} src={previewUrl} alt={`${selectedTemplate} SVG creative preview`} /> : <p className="muted">Loading private preview…</p>}
              <div className="concept-details">
                <span className="eyebrow">ART DIRECTION</span>
                <p>{campaign.visual_concept?.layout}</p>
                <p className="muted">{campaign.visual_concept?.rationale}</p>
              </div>
            </section>}

            {activeTab === 'copy' && <section className="tab-content copy-workspace" aria-label="Campaign copy">
              <article className="copy-feature"><span className="eyebrow">CAMPAIGN HEADLINE</span><h3>{campaign.copy.headline}</h3><span className="eyebrow">CALL TO ACTION</span><strong className="cta-preview">{campaign.copy.cta}</strong></article>
              <div className="caption-grid">{campaign.copy.captions.map((caption, index) => <article className="content-card" key={`${index}-${caption}`}><span className="eyebrow">CAPTION {String(index + 1).padStart(2, '0')}</span><p>{caption}</p></article>)}</div>
              <div className="tag-row">{campaign.copy.hashtags.map(tag => <span className="hashtag" key={tag}>{tag}</span>)}</div>
              {campaign.copy.feedback && <article className="feedback-card"><span className="eyebrow">AGENT FEEDBACK</span><p>Revision {campaign.copy.feedback.revise ? 'requested' : 'not required'}</p><p className="muted">{campaign.copy.feedback.headline}</p></article>}
              <article className="feedback-card" aria-label="AdaL copy quality review">
                <span className="eyebrow">OPTIONAL ADAL QUALITY REVIEW</span>
                {campaign.quality_review?.status === 'completed' ? <>
                  <p className="muted">Advisory feedback from {campaign.quality_review.model} · {new Date(campaign.quality_review.timestamp).toLocaleString()}</p>
                  <pre className="message-payload" style={{ whiteSpace: 'pre-wrap' }}>{campaign.quality_review.feedback}</pre>
                </> : campaign.quality_review?.status === 'failed' ? <p role="status">The reviewer did not complete ({campaign.quality_review.error_category}). Human review is still required.</p>
                  : campaign.quality_review?.status === 'in_progress' ? <p role="status">A reviewer attempt has no recorded result. Do not repeat it automatically; continue with human review.</p>
                    : <p className="muted">No AdaL quality review is recorded. Feedback is advisory and cannot change or approve campaign content.</p>}
                {campaign.status === 'pending_human_approval' && <div className="actions">
                  <button type="button" className="secondary" disabled={busy || !qualityReviewEnabled || campaign.quality_review?.status === 'in_progress'} onClick={reviewQuality}>
                    {busy ? 'Working…' : 'Run AdaL quality review'}
                  </button>
                  {!qualityReviewEnabled && <small className="muted">Disabled by default. Requires separate server authorization.</small>}
                </div>}
              </article>
            </section>}

            {activeTab === 'calendar' && <section className="tab-content" aria-label="Content calendar">
              <div className="section-intro"><div><span className="eyebrow">PUBLISHING PLAN</span><h3>{campaign.calendar.length} planned days</h3></div><span className="muted">{platforms.join(' · ')}</span></div>
              <div className="calendar-list">{campaign.calendar.map(row => <article className="calendar-card" key={row.day}>
                <div className="calendar-day"><span>DAY</span><strong>{String(row.day).padStart(2, '0')}</strong></div>
                <div className="calendar-copy"><div><span className="platform-chip">{row.platform}</span><strong>{row.topic}</strong></div><p>{row.caption}</p></div>
              </article>)}</div>
            </section>}

            {activeTab === 'collaboration' && <section className="tab-content" aria-label="Agent collaboration history">
              <div className="section-intro"><div><span className="eyebrow">AGENT ACTIVITY</span><h3>Creative handoff timeline</h3><p className="muted">Alignment {campaign.alignment_resolved ? 'resolved' : 'unresolved'} · {campaign.revision_count} revisions</p></div><span className="muted">{campaign.logs.length} messages</span></div>
              <ol className="activity-timeline">{[...campaign.logs].sort((a, b) => new Date(a.timestamp) - new Date(b.timestamp)).map(log => <li className="timeline-item" key={log.message_id || `${log.review_id}-${log.kind}-${log.timestamp}`}>
                <span className="timeline-marker" />
                <article className="timeline-card"><div className="timeline-heading"><strong>{log.sender} <span>→</span> {log.recipient}</strong><time dateTime={log.timestamp}>{new Date(log.timestamp).toLocaleString()}</time></div><span className="activity-kind">{log.kind}</span>
                  <details><summary>Inspect message payload</summary><pre className="message-payload">{JSON.stringify(log.payload, null, 2)}</pre></details>
                </article>
              </li>)}</ol>
            </section>}

            <footer className="review-bar">
              <div><span className="eyebrow">HUMAN REVIEW</span><strong>{campaign.status.replaceAll('_', ' ')}</strong><small>Approval decisions and audit history are stored with this owner-scoped campaign.</small></div>
              {campaign.status === 'pending_human_approval' && <div className="actions"><button disabled={busy} onClick={() => review(true)}>Approve</button><button disabled={busy} className="secondary" onClick={() => review(false)}>Reject</button></div>}
              {campaign.status === 'approved' && <div className="actions"><button disabled={busy} onClick={() => download(false)}>Download ZIP</button><button disabled={busy} className="secondary" onClick={() => download(true, 'svg')}>ZIP + SVG</button><button disabled={busy} className="secondary" onClick={() => download(true)}>ZIP + PNG</button></div>}
            </footer>
          </>}
        </section>
      </div>
    </main>
  );
}
