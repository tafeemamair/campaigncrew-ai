"""Read-only reconciliation of the consumed smoke attempt; never sends or marks messages."""
import argparse
import json
from pathlib import Path
from .band import BandCommunication, BandResponseError, message_rows, decode_handoff, configured_band_identity
from .band_config import load_band_credentials
from .models import now

SOURCE = Path('artifacts/band-smoke.jsonl')
RESULT = Path('artifacts/band-reconcile.jsonl')
DIAGNOSTIC = Path('artifacts/band-identity-diagnostic.jsonl')
ROOM_RESULT = Path('artifacts/band-room-reconciliation.jsonl')


def read_original(path=SOURCE):
    room, _ = configured_band_identity()
    events = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
    intents = [e for e in events if e['event']=='send_intent']
    confirmations = [e for e in events if e['event']=='send_confirmed']
    if len(intents)!=1 or len(confirmations)!=1 or intents[0]['message_id']!=confirmations[0]['message_id'] or intents[0]['sender']!='visual' or intents[0]['recipient']!='copy' or intents[0]['room_id']!=room or not any(e['event']=='worker_exit' and e['exit_code']==1 for e in events):
        raise BandResponseError('reconciliation_original_evidence')
    return {**intents[0],**confirmations[0]}


def reconcile_page(response, original, *, retrieval=None):
    room, agents = configured_band_identity()
    rows = message_rows(response)
    targets = [row for row in rows if row.get('id')==original['remote_id']]
    if len(targets)!=1:
        return {'event':'target_not_uniquely_observed','row_count':len(rows),'target_count':len(targets)}
    message = decode_handoff(targets[0], original['remote_id'], room, agents,'visual','copy',retrieval=retrieval)
    if message.campaign_id!=original['campaign_id'] or message.message_id!=original['message_id'] or message.kind!='concept' or message.task_id!='creative' or message.sender!='visual' or message.recipient!='copy' or message.payload!={'headline':'Synthetic test concept'}:
        raise BandResponseError('reconciliation_envelope_mismatch')
    return {'event':'retrieval_correlated','remote_id':original['remote_id'],'message_id':message.message_id,'campaign_id':message.campaign_id,'room_id':room,'room_identity_source':('response_and_room_scoped_request' if retrieval else 'response') if 'chat_room_id' in targets[0] else 'room_scoped_request','sender':'visual','recipient':'copy','processing_status':'not_verified'}


def execute_once(*, diagnostic=False, room_reconciliation=False):
    load_band_credentials()
    original = read_original()
    if room_reconciliation:
        previous = [json.loads(line) for line in DIAGNOSTIC.read_text(encoding='utf-8').splitlines()]
        if not any(e.get('event')=='reconciliation_failed' and e.get('stage')=='retrieval_message_identity' and any(f.get('field')=='chat_room_id' and f.get('reason')=='missing' for f in e.get('fields',[])) for e in previous):
            raise BandResponseError('room_reconciliation_previous_evidence')
    if diagnostic:
        previous = [json.loads(line) for line in RESULT.read_text(encoding='utf-8').splitlines()]
        if not any(e.get('event')=='reconciliation_failed' and e.get('stage')=='retrieval_message_identity' for e in previous):
            raise BandResponseError('diagnostic_previous_evidence')
    band = BandCommunication(allow_live=True,polls=1,timeout=10,operation_budget=1)
    room, agents = configured_band_identity()
    if band.room!=room or band.agents!=agents:
        raise BandResponseError('reconciliation_config_mismatch')
    def write(stream,event):
        stream.write(json.dumps({'timestamp':now(),**event})+'\n'); stream.flush()
    with (ROOM_RESULT if room_reconciliation else DIAGNOSTIC if diagnostic else RESULT).open('x',encoding='utf-8') as stream:
        band.evidence = lambda event: write(stream,event)
        band.stage = 'reconciliation_read'
        try:
            retrieval = band.retrieve_page('copy',all_statuses=True)
            result = reconcile_page(retrieval.response,original,retrieval=retrieval)
            write(stream,result)
            return 0 if result['event']=='retrieval_correlated' else 1
        except Exception as exc:
            write(stream,{'event':'reconciliation_failed','exception_type':type(exc).__name__,'stage':exc.stage if isinstance(exc,BandResponseError) else band.stage,'request_count':band.operation_count,**({'fields':exc.fields} if isinstance(exc,BandResponseError) else {})})
            return 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--authorize-read-only',action='store_true')
    parser.add_argument('--authorize-identity-diagnostic',action='store_true')
    parser.add_argument('--authorize-room-reconciliation',action='store_true')
    args = parser.parse_args()
    if sum((args.authorize_read_only,args.authorize_identity_diagnostic,args.authorize_room_reconciliation))!=1:
        parser.error('Explicit new owner approval required')
    raise SystemExit(execute_once(diagnostic=args.authorize_identity_diagnostic,room_reconciliation=args.authorize_room_reconciliation))
