"""BAND Agent REST API, bounded single-room handoffs; not a WebSocket worker."""
import json
import os
import time
from dataclasses import dataclass
from uuid import UUID
from .models import Message
from .sponsor_http import HTTPS, ProviderError, required

ROOM = '00000000-0000-4000-8000-000000000001'
AGENTS = {
    'visual': ('00000000-0000-4000-8000-000000000002','campaigncrew-visual','CampaignCrew Visual'),
    'copy': ('00000000-0000-4000-8000-000000000003','campaigncrew-copy','CampaignCrew Copy'),
}
BASE_URL = 'https://app.band.ai/api/v1'


def configured_band_identity(environ=None):
    values = os.environ if environ is None else environ
    room = str(UUID(values.get('BAND_ROOM_ID') or ROOM))
    agents = {
        role: (str(UUID(values.get(f'BAND_{role.upper()}_AGENT_ID') or data[0])), *data[1:])
        for role, data in AGENTS.items()
    }
    if agents['visual'][0] == agents['copy'][0]:
        raise ValueError('Distinct BAND agent identifiers are required')
    return room, agents


@dataclass(frozen=True)
class RoomRetrieval:
    """Local request provenance, never decoded from a server response."""
    response: object
    room_id: str
    recipient: str
    agent_id: str
    url: str
    method: str
    request_index: int

    def matches(self, row, room, recipient, agent_id):
        try:
            canonical = str(UUID(room))
        except (ValueError,TypeError,AttributeError):
            return False
        urls = {f'{BASE_URL}/agent/chats/{canonical}/messages?{query}' for query in ('limit=50&sort_order=desc','status=all&limit=50&sort_order=desc')}
        return (canonical==room==self.room_id and self.recipient==recipient and self.agent_id==agent_id and self.method=='GET' and self.url in urls and self.request_index>0 and any(candidate is row for candidate in message_rows(self.response)))


class BandResponseError(ProviderError):
    def __init__(self, stage, *, fields=None):
        self.stage = stage
        self.fields = fields or []
        super().__init__(stage)

    def diagnostics(self):
        return {'stage':self.stage,'exception_type':type(self).__name__,'fields':self.fields}


def message_rows(response):
    if not isinstance(response,dict) or not isinstance(response.get('data'),list):
        raise BandResponseError('retrieval_response_schema')
    if any(not isinstance(row,dict) for row in response['data']):
        raise BandResponseError('retrieval_row_schema')
    return response['data']


def decode_handoff(row, remote_id, room, agents, sender, recipient, *, allow_fixture_literal=False, retrieval=None):
    """Validate server identity and routed mention before decoding an envelope."""
    expected = {'id':remote_id,'sender_id':agents[sender][0],'chat_room_id':room,'message_type':'text','sender_type':'Agent'}
    fields = []
    try:
        if str(UUID(room)) != room:
            raise ValueError('Noncanonical room')
    except (ValueError,TypeError,AttributeError):
        raise BandResponseError('retrieval_room_configuration') from None
    scoped = retrieval is not None and isinstance(retrieval,RoomRetrieval) and retrieval.matches(row,room,recipient,agents[recipient][0])
    if retrieval is not None and not scoped:
        raise BandResponseError('retrieval_room_context')
    for field, value in expected.items():
        if field=='chat_room_id' and field not in row and scoped:
            continue  # room established by the exact authenticated request, not payload
        if field=='sender_type' and field not in row and allow_fixture_literal:
            continue  # historical offline fixtures omitted this field
        observed = row.get(field)
        if field not in row or type(observed) is not str or observed != value:
            fields.append({'field':field,'expected_type':'str','expected_format':'uuid' if field in ('id','sender_id','chat_room_id') else 'enum','observed_type':type(observed).__name__ if field in row else 'missing','reason':'missing' if field not in row else ('type_mismatch' if type(observed) is not str else 'value_mismatch')})
    if fields:
        raise BandResponseError('retrieval_message_identity',fields=fields)
    content = row.get('content')
    if not isinstance(content,str):
        raise BandResponseError('retrieval_content_schema')
    recipient_id, handle, _ = agents[recipient]
    token = '@[['+recipient_id+']]'
    literal = '@'+handle
    # The documented wire form is the UUID token. Literal handle is accepted
    # only for the explicit legacy fixture contract or verified mention metadata.
    metadata = row.get('metadata')
    mentions = metadata.get('mentions') if isinstance(metadata,dict) else None
    routed = isinstance(mentions,list) and any(isinstance(m,dict) and m.get('id')==recipient_id and m.get('kind')=='mention' for m in mentions)
    prefix = next((p for p in (token,literal) if content.startswith(p+' ')),None)
    if prefix is None or not (routed or (allow_fixture_literal and prefix==literal and metadata is None)):
        raise BandResponseError('retrieval_mention_routing')
    try:
        value = json.loads(content[len(prefix):].strip())
        if not isinstance(value,dict):
            raise TypeError('Expected object')
        return Message(**value)
    except (ValueError,TypeError,KeyError) as exc:
        raise BandResponseError('retrieval_envelope_schema') from exc


class BandCommunication:
    mode = 'band_rest'

    def __init__(self, *, transport=None, allow_live=False, polls=3, timeout=10, operation_budget=64, evidence=None):
        if not 1 <= polls <= 5 or not 0 < timeout <= 30:
            raise ValueError('Invalid transport bounds')
        self.keys = {role:required(f'BAND_{role.upper()}_API_KEY') for role in AGENTS}
        if self.keys['visual'] == self.keys['copy']:
            raise ProviderError('Two distinct agent credentials required')
        self.room, self.agents = configured_band_identity()
        self.http = transport or HTTPS(allow_live=allow_live)
        if transport is not None:
            self.mode = 'band_contract_fixture'
        self.polls, self.timeout = polls, timeout
        self.pending = None
        self.active = None
        self.seen = set()
        self.submitted = set()
        self.remaining = operation_budget
        self.operation_count = 0
        self.evidence = evidence or (lambda event: None)
        self.stage = 'initialized'

    def _request(self, role, method, path, body=None):
        if self.remaining <= 0:
            raise ProviderError('BAND operation budget exhausted')
        self.remaining -= 1
        self.operation_count += 1
        # Record an attempt before I/O; on timeout the remote outcome is unknown.
        self.evidence({'event':'request_started','index':self.operation_count,'role':role,'method':method})
        try:
            result = self.http.request(method,BASE_URL+path,self.keys[role],body,self.timeout)
        except Exception as exc:
            self.evidence({'event':'request_failed','index':self.operation_count,'exception_type':type(exc).__name__,'stage':self.stage})
            raise
        self.evidence({'event':'request_returned','index':self.operation_count})
        return result

    def authenticate(self):
        self.stage = 'authentication'
        for role in self.agents:
            profile = self._request(role,'GET','/agent/me').get('data',{})
            if profile.get('id') != self.agents[role][0]:
                raise ProviderError('BAND agent identity mismatch')
            self.evidence({'event':'authenticated','role':role,'agent_id':self.agents[role][0]})

    @property
    def path(self):
        return f'/agent/chats/{self.room}/messages'

    def retrieve_page(self, recipient, *, all_statuses=False):
        """Bind the returned page to this authenticated role and exact room GET."""
        if recipient not in self.agents or str(UUID(self.room))!=self.room:
            raise BandResponseError('retrieval_room_configuration')
        query = ('status=all&' if all_statuses else '')+'limit=50&sort_order=desc'
        path = f'/agent/chats/{self.room}/messages?{query}'
        response = self._request(recipient,'GET',path)
        return RoomRetrieval(response,self.room,recipient,self.agents[recipient][0],BASE_URL+path,'GET',self.operation_count)

    def send(self, message: Message):
        self.stage = 'submission'
        if self.pending or self.active or message.message_id in self.submitted:
            raise ProviderError('An earlier handoff is unfinished')
        self.submitted.add(message.message_id)
        self.evidence({'event':'send_intent','campaign_id':message.campaign_id,'message_id':message.message_id,'sender':message.sender,'recipient':message.recipient,'room_id':self.room})
        aid, handle, name = self.agents[message.recipient]
        content = '@'+handle+' '+json.dumps(message.to_dict(),ensure_ascii=True,separators=(',',':'))
        data = self._request(message.sender,'POST',self.path,{'message':{'content':content,'mentions':[{'id':aid,'handle':handle,'name':name}]}}).get('data',{})
        if data.get('success') is not True:
            raise ProviderError('BAND send not confirmed')
        remote_id = str(UUID(data['id']))
        self.pending = (message, remote_id)
        self.evidence({'event':'send_confirmed','message_id':message.message_id,'remote_id':remote_id})

    def receive(self, campaign_id, recipient):
        self.stage = 'retrieval_precondition'
        if not self.pending:
            raise ProviderError('No pending handoff')
        expected, remote_id = self.pending
        if (campaign_id,recipient) != (expected.campaign_id,expected.recipient):
            raise ProviderError('Unexpected correlation')
        for attempt in range(self.polls):
            self.stage = 'retrieval_request'
            retrieval = self.retrieve_page(recipient)
            response = retrieval.response
            self.stage = 'retrieval_response_schema'
            rows = message_rows(response)
            self.evidence({'event':'retrieval_page','index':self.operation_count,'row_count':len(rows),'target_present':any(row.get('id')==remote_id for row in rows)})
            for row in rows:
                if row.get('id') != remote_id:
                    continue
                self.stage = 'retrieval_correlation'
                if remote_id in self.seen:
                    raise BandResponseError('retrieval_duplicate')
                actual = decode_handoff(row,remote_id,self.room,self.agents,expected.sender,recipient,allow_fixture_literal=self.mode=='band_contract_fixture',retrieval=retrieval)
                if actual != expected:
                    raise BandResponseError('retrieval_envelope_mismatch')
                self.evidence({'event':'room_identity_verified','source':'response_and_room_scoped_request' if 'chat_room_id' in row else 'room_scoped_request','room_id':self.room,'request_index':retrieval.request_index})
                self.stage = 'processing_status'
                self._status(recipient, remote_id, 'processing')
                self.active = (recipient,remote_id)
                self.pending = None
                self.seen.add(remote_id)
                self.evidence({'event':'processing_confirmed','remote_id':remote_id,'recipient':recipient,'room_id':self.room})
                return actual
            if attempt+1 < self.polls:
                time.sleep(0.25)
        raise BandResponseError('retrieval_target_not_observed')

    def _status(self, role, remote_id, status):
        data = self._request(role,'POST',f'{self.path}/{remote_id}/{status}').get('data',{})
        if data.get('success') is not True:
            raise ProviderError('BAND status update not confirmed')

    def complete(self):
        if self.active:
            self.stage = 'processed_status'
            role, remote_id = self.active
            self._status(role,remote_id,'processed')
            self.evidence({'event':'processed_confirmed','remote_id':remote_id,'recipient':role})
            self.active = None
