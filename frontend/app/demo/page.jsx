'use client';

import { useState } from 'react';

const initialBrief = {
  brand: 'Sample Studio',
  product: 'Creator analytics',
  objective: 'Introduce a weekly insights report',
  audience: 'Independent video creators',
  tone: 'Clear and encouraging',
  colors: ['#18243D', '#FFB347'],
  platforms: ['Instagram', 'LinkedIn'],
  duration: 3,
};

export default function PublicDemoPage() {
  const [campaign, setCampaign] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function generate(event) {
    event.preventDefault();
    setBusy(true);
    setError('');
    setCampaign(null);
    try {
      const response = await fetch('/api/demo/campaigns', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(initialBrief),
      });
      if (!response.ok) throw new Error(`Demo request failed (${response.status})`);
      setCampaign(await response.json());
    } catch (requestError) {
      setError(requestError.message || 'The deterministic demo is unavailable.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="dashboard-shell">
      <section className="panel" style={{ maxWidth: 900, margin: '5vh auto' }}>
        <span className="eyebrow">PUBLIC DETERMINISTIC DEMO</span>
        <h1>CampaignCrew <em>AI</em></h1>
        <p className="muted">This sample uses fixed local agents. It does not call sponsors or AI models, create campaign history, or modify private campaigns.</p>
        <form onSubmit={generate}>
          <button disabled={busy}>{busy ? 'Preparing fixture…' : 'Run deterministic demo'}</button>
          <a href="/" style={{ marginLeft: 16 }}>Owner sign-in</a>
        </form>
        {error && <p role="alert" className="error">{error}</p>}
        {campaign && <section aria-live="polite" style={{ marginTop: 24 }}>
          <h2>{campaign.visual_concept?.headline || campaign.copy?.headline}</h2>
          <p><strong>Fixture status:</strong> {campaign.status} · {campaign.mode}</p>
          <p>{campaign.visual_concept?.rationale}</p>
          <h3>Sample copy</h3>
          <p>{campaign.copy?.headline}</p>
          <p>{campaign.copy?.cta}</p>
          <h3>Sample calendar</h3>
          <ol>{(campaign.calendar || []).map((item) => <li key={`${item.day}-${item.platform}`}>Day {item.day} · {item.platform}: {item.topic}</li>)}</ol>
          <p className="muted">This fixture is not a live sponsor result and cannot be approved or exported from the public demo.</p>
        </section>}
      </section>
    </main>
  );
}
