"""Local in-memory campaign review and export; never publishes externally."""
import copy
import hashlib
import io
import json
import csv
import zipfile
from collections import Counter
from pathlib import Path
from threading import RLock
from .agents import FixtureExecution
from .providers import LocalTestCommunication
from .workflow import run_campaign
from .models import now

ROOT = Path(__file__).resolve().parent.parent
INTEGRATED_DRAFT = ROOT / 'artifacts' / 'integrated-campaign-draft.json'
INTEGRATED_EVIDENCE = ROOT / 'artifacts' / 'integrated-campaign.jsonl'
INTEGRATED_CAMPAIGN_ID = 'bdbbe615-5c02-4f36-8475-0839c81dbf6d'
INTEGRATED_DRAFT_SHA256 = 'd48df9c90587610b416164a78fe60129155b6c635bd04fc41dd56b6300530751'


def _campaign_digest(campaign):
    encoded = json.dumps(campaign, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()
    return hashlib.sha256(encoded).hexdigest()


def _load_verified_integrated_draft(campaign_id):
    if campaign_id != INTEGRATED_CAMPAIGN_ID:
        raise KeyError(campaign_id)
    try:
        campaign = json.loads(INTEGRATED_DRAFT.read_text(encoding='utf-8'))
        events = [json.loads(line) for line in INTEGRATED_EVIDENCE.read_text(encoding='utf-8').splitlines() if line.strip()]
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError('Verified campaign evidence is unavailable or invalid') from exc

    confirmed = [event for event in events if event.get('event') == 'integrated_campaign_confirmed']
    saved = [event for event in events if event.get('event') == 'draft_saved']
    exits = [event for event in events if event.get('event') == 'worker_exit']
    started = Counter(event.get('provider') for event in events if event.get('event') == 'request_started')
    returned = Counter(event.get('provider') for event in events if event.get('event') == 'request_returned')
    required_events = {
        'send_confirmed': 2,
        'room_identity_verified': 2,
        'processing_confirmed': 2,
        'handoff_correlated': 2,
        'processed_confirmed': 2,
    }
    lifecycle_ok = all(sum(event.get('event') == name for event in events) == count for name, count in required_events.items())
    if (
        campaign.get('campaign_id') != campaign_id
        or campaign.get('status') != 'pending_human_approval'
        or campaign.get('mode') != 'lyzr_api+band_rest'
        or _campaign_digest(campaign) != INTEGRATED_DRAFT_SHA256
        or len(confirmed) != 1
        or confirmed[0].get('draft_sha256') != INTEGRATED_DRAFT_SHA256
        or confirmed[0].get('lyzr_requests') != 2
        or confirmed[0].get('band_requests') != 8
        or confirmed[0].get('revision_required') is not False
        or confirmed[0].get('revision_executed') is not False
        or confirmed[0].get('status') != 'pending_human_approval'
        or len(saved) != 1
        or saved[0].get('sha256') != INTEGRATED_DRAFT_SHA256
        or len(exits) != 1
        or exits[0].get('exit_code') != 0
        or started != Counter({'band': 8, 'lyzr': 2})
        or returned != started
        or not lifecycle_ok
    ):
        raise ValueError('Saved campaign does not match its accepted execution evidence')
    return campaign


class CampaignService:
    def __init__(self):
        self._campaigns = {}
        self._lock = RLock()

    def create(self, brief):
        campaign = run_campaign(brief,FixtureExecution(),LocalTestCommunication())
        with self._lock:
            self._campaigns[campaign['campaign_id']] = campaign
        return copy.deepcopy(campaign)

    def get(self, campaign_id):
        with self._lock:
            campaign = self._campaigns.get(campaign_id)
            if campaign is None:
                campaign = _load_verified_integrated_draft(campaign_id)
                self._campaigns[campaign_id] = campaign
            return copy.deepcopy(campaign)

    def review(self, campaign_id, approve):
        if type(approve) is not bool:
            raise ValueError('Approval must be boolean')
        with self._lock:
            campaign = self._campaigns[campaign_id]
            if campaign['status'] != 'pending_human_approval':
                raise ValueError('Campaign is not pending review')
            campaign['status'] = 'approved' if approve else 'rejected'
            campaign['reviewed_at'] = now()
            return copy.deepcopy(campaign)

    def export(self, campaign_id, renderer=None):
        campaign = self.get(campaign_id)
        return export_campaign(campaign, renderer)


def export_campaign(campaign, renderer=None):
    if campaign.get('status') != 'approved' or campaign.get('generation_state') not in (None, 'complete'):
        raise ValueError('Human approval required before export')
    content = io.BytesIO()
    calendar = io.StringIO(newline='')
    writer = csv.DictWriter(calendar,fieldnames=('day','platform','topic','caption'))
    writer.writeheader()
    # Prevent spreadsheet formula interpretation of user/agent text.
    for row in campaign['calendar']:
        writer.writerow({k:("'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v) for k,v in row.items()})
    with zipfile.ZipFile(content,'w',zipfile.ZIP_DEFLATED) as archive:
        def add_file(name, value):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            archive.writestr(info, value)

        add_file('campaign.json',json.dumps(campaign,indent=2))
        add_file('calendar.csv',calendar.getvalue())
        if renderer:
            filename = getattr(renderer,'filename','creative.png')
            if filename not in ('creative.png','creative.svg'):
                raise ValueError('Unsupported graphic format')
            add_file(filename,renderer.render(campaign['visual_concept'],campaign['copy']))
    return content.getvalue()
