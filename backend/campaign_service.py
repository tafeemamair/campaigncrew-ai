"""Local in-memory campaign review and export; never publishes externally."""
import copy
import io
import json
import csv
import zipfile
from threading import RLock
from .agents import FixtureExecution
from .providers import LocalTestCommunication
from .workflow import run_campaign
from .models import now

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
                raise KeyError(campaign_id)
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
