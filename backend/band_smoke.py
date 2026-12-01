"""Owner-authorized synthetic BAND smoke test; never invoked by regression tests."""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4
from .band import BandCommunication
from .models import Message
from .models import now
from .band_config import load_band_credentials

DEADLINE_SECONDS = 60
OPERATION_BUDGET = 14
EVIDENCE = Path('artifacts/band-smoke.jsonl')


def append_evidence(event):
    with EVIDENCE.open('a',encoding='utf-8') as stream:
        stream.write(json.dumps({'timestamp':now(),**event})+'\n')
        stream.flush()


def supervised():
    # A durable one-attempt marker prevents accidental resubmission after
    # a timeout or ambiguous provider response. Manual review is required.
    load_band_credentials()
    EVIDENCE.parent.mkdir(exist_ok=True)
    with EVIDENCE.open('x',encoding='utf-8') as stream:
        stream.write(json.dumps({'event':'attempt_started','timestamp':now(),'budget':OPERATION_BUDGET,'deadline_seconds':DEADLINE_SECONDS})+'\n')
    started = time.monotonic()
    try:
        completed = subprocess.run([sys.executable,'-B','-m','backend.band_smoke','--worker'],timeout=DEADLINE_SECONDS,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        append_evidence({'event':'worker_exit','exit_code':completed.returncode,'elapsed_seconds':round(time.monotonic()-started,3)})
        return completed.returncode
    except subprocess.TimeoutExpired:
        append_evidence({'event':'deadline_exceeded','outcome':'ambiguous_do_not_retry','elapsed_seconds':round(time.monotonic()-started,3)})
        return 124


def smoke(band):
    band.authenticate()
    campaign = str(uuid4())
    for sender, recipient, kind, payload in (
        ('visual','copy','concept',{'headline':'Synthetic test concept'}),
        ('copy','visual','feedback',{'revise':False,'headline':'Synthetic test concept'}),
    ):
        msg = Message.create(campaign,sender,recipient,kind,payload)
        band.send(msg)
        if band.receive(campaign,recipient) != msg:
            raise RuntimeError('Handoff mismatch')
        band.complete()
    return campaign


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--authorize-live',action='store_true')
    parser.add_argument('--worker',action='store_true',help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        if not EVIDENCE.is_file():
            parser.error('Missing supervised attempt marker')
        # Even direct worker re-invocation cannot repeat an attempted send.
        with EVIDENCE.with_suffix('.worker.lock').open('x',encoding='utf-8') as marker:
            marker.write(now())
        band = None
        try:
            band = BandCommunication(allow_live=True,operation_budget=OPERATION_BUDGET,evidence=append_evidence)
            campaign = smoke(band)
            append_evidence({'event':'roundtrip_confirmed','campaign_id':campaign})
        except Exception as exc:
            from .band import BandResponseError
            stage = exc.stage if isinstance(exc,BandResponseError) else (band.stage if band else 'configuration')
            append_evidence({'event':'worker_failed','outcome':'review_required','exception_type':type(exc).__name__,'stage':stage,'request_count':band.operation_count if band else 0,**({'fields':exc.fields} if isinstance(exc,BandResponseError) else {})})
            sys.exit(1)
    elif not args.authorize_live:
        parser.error('Explicit owner authorization required for live operations')
    else:
        sys.exit(supervised())
