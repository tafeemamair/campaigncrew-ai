"""Continue the existing correlated synthetic exchange; never resend its concept."""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from uuid import UUID
from .band import BandCommunication, BandResponseError, configured_band_identity
from .band_config import load_band_credentials
from .band_reconcile import read_original, ROOM_RESULT
from .models import Message, now

RESULT = Path('artifacts/band-continuation.jsonl')
DEADLINE = 60
BUDGET = 6


def verified_forward(original, evidence):
    configured_room, _ = configured_band_identity()
    started=[e for e in evidence if e.get('event')=='request_started']
    returned=[e for e in evidence if e.get('event')=='request_returned']
    records=[e for e in evidence if e.get('event')=='retrieval_correlated']
    if len(started)!=1 or len(returned)!=1 or started[0].get('method')!='GET' or started[0].get('role')!='copy' or started[0].get('index')!=1 or returned[0].get('index')!=1 or len(records)!=1 or len(evidence)!=3:
        raise BandResponseError('continuation_forward_evidence')
    receipt=records[0]
    expected={k:original[k] for k in ('remote_id','message_id','campaign_id','room_id','sender','recipient')}
    if any(receipt.get(k)!=v for k,v in expected.items()) or receipt.get('room_id')!=configured_room or receipt.get('sender')!='visual' or receipt.get('recipient')!='copy' or receipt.get('processing_status')!='not_verified' or receipt.get('room_identity_source') not in ('room_scoped_request','response_and_room_scoped_request'):
        raise BandResponseError('continuation_forward_evidence')
    for key in ('remote_id','message_id','campaign_id'):
        try:
            if str(UUID(receipt[key]))!=receipt[key]: raise ValueError()
        except (ValueError,TypeError,AttributeError):
            raise BandResponseError('continuation_forward_evidence') from None
    return receipt


def load_forward():
    return verified_forward(read_original(),[json.loads(line) for line in ROOM_RESULT.read_text(encoding='utf-8').splitlines()])


def continue_exchange(band, receipt):
    configured_room, configured_agents = configured_band_identity()
    if band.room!=configured_room or band.agents!=configured_agents or band.remaining!=BUDGET or band.polls!=1 or band.timeout!=10 or band.pending or band.active:
        raise BandResponseError('continuation_configuration')
    original_id=receipt['remote_id']
    band.stage='original_processing'
    band._status('copy',original_id,'processing')
    band.evidence({'event':'processing_confirmed','remote_id':original_id,'recipient':'copy','room_id':configured_room})
    band.active=('copy',original_id)
    band.complete()
    feedback=Message.create(receipt['campaign_id'],'copy','visual','feedback',{'headline':'Synthetic test concept','revise':False,'in_reply_to_message_id':receipt['message_id'],'in_reply_to_remote_id':original_id})
    band.send(feedback)
    if band.receive(receipt['campaign_id'],'visual')!=feedback:
        raise BandResponseError('continuation_feedback_mismatch')
    band.complete()
    if band.operation_count!=BUDGET:
        raise BandResponseError('continuation_operation_count')
    band.evidence({'event':'continuation_confirmed','campaign_id':receipt['campaign_id'],'original_remote_id':original_id,'feedback_message_id':feedback.message_id,'request_count':band.operation_count})


def append(event):
    with RESULT.open('a',encoding='utf-8') as stream:
        stream.write(json.dumps({'timestamp':now(),**event})+'\n'); stream.flush()


def supervise():
    load_band_credentials()
    load_forward()
    with RESULT.open('x',encoding='utf-8') as stream:
        stream.write(json.dumps({'event':'attempt_started','timestamp':now(),'budget':BUDGET,'deadline_seconds':DEADLINE})+'\n')
    started=time.monotonic()
    try:
        result=subprocess.run([sys.executable,'-B','-m','backend.band_continue','--worker'],timeout=DEADLINE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        append({'event':'worker_exit','exit_code':result.returncode,'elapsed_seconds':round(time.monotonic()-started,3)})
        return result.returncode
    except subprocess.TimeoutExpired:
        append({'event':'deadline_exceeded','outcome':'ambiguous_do_not_retry','elapsed_seconds':round(time.monotonic()-started,3)})
        return 124


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--authorize-six-requests',action='store_true')
    parser.add_argument('--confirm-no-other-worker',action='store_true')
    parser.add_argument('--worker',action='store_true',help=argparse.SUPPRESS)
    args=parser.parse_args()
    if args.worker:
        if not RESULT.is_file(): parser.error('Missing supervised marker')
        with RESULT.with_suffix('.worker.lock').open('x',encoding='utf-8') as marker: marker.write(now())
        band=None
        try:
            load_band_credentials()
            receipt=load_forward()
            band=BandCommunication(allow_live=True,polls=1,timeout=10,operation_budget=BUDGET,evidence=append)
            continue_exchange(band,receipt)
        except Exception as exc:
            append({'event':'worker_failed','exception_type':type(exc).__name__,'stage':exc.stage if isinstance(exc,BandResponseError) else band.stage if band else 'configuration','request_count':band.operation_count if band else 0,'outcome':'review_required'})
            sys.exit(1)
    elif args.authorize_six_requests and args.confirm_no_other_worker:
        sys.exit(supervise())
    else:
        parser.error('Separate owner approval and confirmation of no intervening worker required')
