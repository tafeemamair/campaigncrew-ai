"""Owner-authorized, two-call Lyzr synthetic campaign inference verification."""
import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4
from .models import Brief, now
from .lyzr import LyzrExecution
from .sponsor_http import ProviderError

RESULT=Path('artifacts/lyzr-inference.jsonl')
DEADLINE=60
BUDGET=2
AGENT_IDS={'visual':'6b0c65567c7ce563978bbd7c','copy':'6b0c6672e7a91fbf0c049082'}


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()).hexdigest()


def verify_config(adapter):
    if adapter.ids!=AGENT_IDS or adapter.remaining!=BUDGET or adapter.timeout!=20:
        raise ProviderError('Lyzr smoke configuration mismatch')


def run_inference(adapter):
    verify_config(adapter)
    campaign_id=str(uuid4())
    brief=Brief('Creator Retention Coach','Creator analytics','Improve content retention','Video creators','Helpful and professional',('#18243D','#FFB347'),('Instagram','LinkedIn'),7)
    concept=adapter.execute('visual',brief,{'campaign_id':campaign_id,'feedback':None})
    if concept['brand']!=brief.brand:
        raise ProviderError('Visual brand mismatch')
    concept_hash=digest(concept)
    adapter.evidence({'event':'validated_concept','campaign_id':campaign_id,'sha256':concept_hash})
    copy=adapter.execute('copy',brief,{'campaign_id':campaign_id,'concept':concept})
    revision=copy['feedback']['revise'] or copy['headline']!=concept['headline']
    adapter.evidence({'event':'validated_copy','campaign_id':campaign_id,'sha256':digest(copy),'input_concept_sha256':concept_hash,'caption_count':len(copy['captions']),'hashtag_count':len(copy['hashtags']),'agent_requested_revision':copy['feedback']['revise'],'headline_matches':copy['headline']==concept['headline'],'revision_required':revision})
    if adapter.operation_count!=BUDGET:
        raise ProviderError('Inference call count mismatch')
    adapter.evidence({'event':'inference_confirmed','campaign_id':campaign_id,'mode':adapter.mode,'request_count':adapter.operation_count,'revision_required':revision,'revision_executed':False})


def append(event):
    with RESULT.open('a',encoding='utf-8') as stream:
        stream.write(json.dumps({'timestamp':now(),**event})+'\n');stream.flush()


def supervise():
    verify_config(LyzrExecution.from_local_config(timeout=20,max_calls=BUDGET))
    RESULT.parent.mkdir(exist_ok=True)
    with RESULT.open('x',encoding='utf-8') as stream:
        stream.write(json.dumps({'event':'attempt_started','timestamp':now(),'budget':BUDGET,'deadline_seconds':DEADLINE})+'\n')
    start=time.monotonic()
    try:
        result=subprocess.run([sys.executable,'-B','-m','backend.lyzr_smoke','--worker'],timeout=DEADLINE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        append({'event':'worker_exit','exit_code':result.returncode,'elapsed_seconds':round(time.monotonic()-start,3)})
        return result.returncode
    except subprocess.TimeoutExpired:
        append({'event':'deadline_exceeded','outcome':'ambiguous_do_not_retry','elapsed_seconds':round(time.monotonic()-start,3)})
        return 124


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--authorize-two-calls',action='store_true')
    parser.add_argument('--confirm-credit-allowance',action='store_true')
    parser.add_argument('--worker',action='store_true',help=argparse.SUPPRESS)
    args=parser.parse_args()
    if args.worker:
        if not RESULT.is_file(): parser.error('Missing supervised marker')
        with RESULT.with_suffix('.worker.lock').open('x',encoding='utf-8') as marker: marker.write(now())
        adapter=None
        try:
            adapter=LyzrExecution.from_local_config(allow_live=True,timeout=20,max_calls=BUDGET,evidence=append)
            run_inference(adapter)
        except Exception as exc:
            append({'event':'worker_failed','exception_type':type(exc).__name__,'request_count':adapter.operation_count if adapter else 0,'outcome':'review_required'})
            sys.exit(1)
    elif args.authorize_two_calls and args.confirm_credit_allowance:
        sys.exit(supervise())
    else:
        parser.error('Separate owner approval and confirmed credit allowance required')
