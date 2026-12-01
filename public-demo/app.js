const runButton = document.querySelector('#run-demo');
const statusLine = document.querySelector('#demo-status');
const campaignSection = document.querySelector('#campaign');

function addText(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.textContent = text;
  return element;
}

function renderCampaign(data) {
  if (data.mode !== 'local_fixture' || !Array.isArray(data.calendar) || data.calendar.length !== 7) {
    throw new Error('The static fixture is incomplete.');
  }

  document.querySelector('#campaign-title').textContent = data.visual_concept.headline;
  document.querySelector('#campaign-state').textContent = data.status.replaceAll('_', ' ');
  document.querySelector('#campaign-rationale').textContent = data.visual_concept.rationale;
  document.querySelector('#copy-title').textContent = data.copy.headline;
  document.querySelector('#copy-cta').textContent = data.copy.cta;

  const palette = document.querySelector('#campaign-palette');
  palette.replaceChildren(...data.visual_concept.palette.map((color, index) => {
    const swatch = addText('span', 'swatch', color);
    swatch.classList.add(index === 0 ? 'color-one' : 'color-two');
    swatch.setAttribute('aria-label', `Palette color ${color}`);
    return swatch;
  }));

  const hashtags = document.querySelector('#hashtags');
  hashtags.replaceChildren(...data.copy.hashtags.map((tag) => addText('li', '', tag)));

  const captions = document.querySelector('#captions');
  captions.replaceChildren(...data.copy.captions.map((caption) => addText('li', '', caption)));

  const calendar = document.querySelector('#calendar');
  calendar.replaceChildren(...data.calendar.map((item) => {
    const row = document.createElement('li');
    row.className = 'calendar-item';
    row.append(
      addText('span', 'day', `Day ${item.day}`),
      addText('span', 'platform', item.platform),
      addText('strong', 'topic', item.topic),
      addText('p', 'calendar-caption', item.caption),
    );
    return row;
  }));

  campaignSection.hidden = false;
  statusLine.textContent = 'Deterministic fixture loaded. Nothing was saved.';
}

runButton.addEventListener('click', async () => {
  runButton.disabled = true;
  statusLine.textContent = 'Loading the committed fixture…';
  try {
    const response = await fetch('/campaign.json', { cache: 'no-store' });
    if (!response.ok) throw new Error(`Fixture request failed (${response.status}).`);
    renderCampaign(await response.json());
  } catch (error) {
    statusLine.textContent = error.message || 'The deterministic demo is unavailable.';
  } finally {
    runButton.disabled = false;
  }
});
