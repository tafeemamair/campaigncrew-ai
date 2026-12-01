"""Separately authorized combined Lyzr/BAND campaign, no revisions or publishing."""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from .band import BandCommunication, ROOM, AGENTS
from .band_config import load_band_credentials
from .lyzr import LyzrExecution
from .lyzr_smoke import verify_config, digest
from .models import Brief, now
from .workflow import run_campaign
from .sponsor_http import ProviderError
from .finch_runtime import FinchResearchExecution

RESULT=Path('artifacts/integrated-campaign.jsonl')
DRAFT=Path('artifacts/integrated-campaign-draft.json')
DEADLINE=60
LYZR_BUDGET=2
BAND_BUDGET=8


def prepare(allow_live=False,evidence=None):
    load_band_credentials()
    emit=evidence or (lambda event: None)
    lyzr=LyzrExecution.from_local_config(allow_live=allow_live,timeout=20,max_calls=LYZR_BUDGET,evidence=lambda e:emit({'provider':'lyzr',**e}))
    band=BandCommunication(allow_live=allow_live,polls=1,timeout=10,operation_budget=BAND_BUDGET,evidence=lambda e:emit({'provider':'band',**e}))
    verify_pair(lyzr,band)
    return lyzr,band


def verify_pair(lyzr,band):
    verify_config(lyzr)
    if band.room!=ROOM or band.agents!=AGENTS or band.remaining!=BAND_BUDGET or band.polls!=1 or band.timeout!=10 or band.pending or band.active:
        raise ProviderError('Integrated BAND configuration mismatch')


def run_integrated(lyzr,band,evidence,finch_runtime=None):
    verify_pair(lyzr,band)
    protected=[lyzr.key,lyzr.user_id,*band.keys.values()]
    def guard(value):
        text=json.dumps(value,ensure_ascii=False)
        if any(secret and len(secret)>=8 and secret in text for secret in protected):
            raise ProviderError('Protected configuration value in generated output')
    brief=Brief('Creator Retention Coach','Creator analytics','Improve content retention','Video creators','Helpful and professional',('#18243D','#FFB347'),('Instagram','LinkedIn'),7)
    execution=FinchResearchExecution(lyzr,finch_runtime) if finch_runtime is not None else lyzr
    campaign=run_campaign(brief,execution,band,max_revisions=0,evidence=evidence,output_guard=guard)
    if campaign['status']!='pending_human_approval':
        raise ProviderError('Integrated campaign failed; inspect sanitized evidence')
    if lyzr.operation_count!=LYZR_BUDGET or band.operation_count!=BAND_BUDGET or campaign['revision_count']!=0:
        raise ProviderError('Integrated operation count mismatch')
    guard(campaign)
    evidence({'event':'integrated_campaign_confirmed','campaign_id':campaign['campaign_id'],'mode':campaign['mode'],'lyzr_requests':lyzr.operation_count,'band_requests':band.operation_count,'revision_required':not campaign['alignment_resolved'],'revision_executed':False,'status':campaign['status'],'draft_sha256':digest(campaign)})
    return campaign


def append(event):
    with RESULT.open('a',encoding='utf-8') as stream:
        stream.write(json.dumps({'timestamp':now(),**event})+'\n');stream.flush()


def supervise():
    prepare()
    if DRAFT.exists(): raise ProviderError('Existing draft requires reconciliation')
    RESULT.parent.mkdir(exist_ok=True)
    with RESULT.open('x',encoding='utf-8') as stream:
        stream.write(json.dumps({'event':'attempt_started','timestamp':now(),'lyzr_budget':LYZR_BUDGET,'band_budget':BAND_BUDGET,'deadline_seconds':DEADLINE})+'\n')
    start=time.monotonic()
    try:
        result=subprocess.run([sys.executable,'-B','-m','backend.integrated_smoke','--worker'],timeout=DEADLINE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        append({'event':'worker_exit','exit_code':result.returncode,'elapsed_seconds':round(time.monotonic()-start,3)})
        return result.returncode
    except subprocess.TimeoutExpired:
        append({'event':'deadline_exceeded','outcome':'ambiguous_do_not_retry','elapsed_seconds':round(time.monotonic()-start,3)})
        return 124


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--authorize-integrated',action='store_true')
    parser.add_argument('--confirm-credit-allowance',action='store_true')
    parser.add_argument('--worker',action='store_true',help=argparse.SUPPRESS)
    args=parser.parse_args()
    if args.worker:
        if not RESULT.is_file(): parser.error('Missing supervised marker')
        with RESULT.with_suffix('.worker.lock').open('x',encoding='utf-8') as marker: marker.write(now())
        lyzr=band=None
        try:
            lyzr,band=prepare(allow_live=True,evidence=append)
            campaign=run_integrated(lyzr,band,append)
            with DRAFT.open('x',encoding='utf-8') as stream: json.dump(campaign,stream,indent=2,ensure_ascii=True)
            append({'event':'draft_saved','status':'pending_human_approval','sha256':digest(campaign)})
        except Exception as exc:
            append({'event':'worker_failed','exception_type':type(exc).__name__,'lyzr_requests':lyzr.operation_count if lyzr else 0,'band_requests':band.operation_count if band else 0,'outcome':'review_required'})
            sys.exit(1)
    elif args.authorize_integrated and args.confirm_credit_allowance:
        sys.exit(supervise())
    else:
        parser.error('Separate owner approval and confirmed credit allowance required')
