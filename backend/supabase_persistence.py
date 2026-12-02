"""Supabase Data API adapter for the private authenticated campaign service.

All caller identity comes from the verified Auth principal. Reads and owner
decisions use that user's access token so database RLS/auth.uid() applies.
Trusted writes use the server-only service key and repeat owner filters because
service_role bypasses RLS. This module never logs request headers or secrets.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import os
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import NAMESPACE_URL, UUID, uuid5

from .persistence import AuthenticatedPrincipal


class SupabasePersistenceError(RuntimeError):
    """Safe adapter error that does not include request headers or response data."""

    def __init__(self, message, *, upstream_status=None, upstream_code=None, resource=None):
        super().__init__(message)
        self.upstream_status = upstream_status
        self.upstream_code = upstream_code
        self.resource = resource


@dataclass(frozen=True)
class DataApiResponse:
    status: int
    headers: dict[str, str]
    data: object


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class SupabaseDataApi:
    """Small synchronous PostgREST client with injectable opener for offline tests."""

    def __init__(self, url: str, publishable_key: str, service_role_key: str,
                 *, opener=None, timeout: float = 8):
        parsed = urlsplit(url.strip() if isinstance(url, str) else '')
        local_http = parsed.scheme == 'http' and parsed.hostname in ('127.0.0.1', 'localhost')
        if ((parsed.scheme != 'https' and not local_http) or not parsed.hostname
                or parsed.username or parsed.password or parsed.query or parsed.fragment
                or parsed.path not in ('', '/')):
            raise ValueError('Supabase URL must be an HTTPS project URL (or local loopback)')
        if not isinstance(publishable_key, str) or not publishable_key.strip():
            raise ValueError('Supabase publishable key is required')
        if not isinstance(service_role_key, str) or not service_role_key.strip():
            raise ValueError('Server-only Supabase service key is required')
        if not 0 < timeout <= 20:
            raise ValueError('Supabase request timeout is outside the allowed range')
        self.base_url = url.rstrip('/') + '/rest/v1/'
        self.publishable_key = publishable_key.strip()
        self._service_role_key = service_role_key.strip()
        self.timeout = timeout
        self.opener = opener or build_opener(_NoRedirect())

    @classmethod
    def from_environment(cls):
        return cls(os.environ.get('SUPABASE_URL', ''),
                   os.environ.get('SUPABASE_PUBLISHABLE_KEY', ''),
                   os.environ.get('SUPABASE_SERVICE_ROLE_KEY', ''))

    def request(self, method: str, path: str, *, params=None, json_body=None,
                role: str = 'service', access_token: str | None = None,
                prefer: str | None = None, range_header: str | None = None) -> DataApiResponse:
        if role not in ('service', 'user'):
            raise ValueError('Unsupported Supabase request role')
        if not path or path.startswith('/') or '..' in path.split('/'):
            raise ValueError('Invalid Supabase resource path')
        if role == 'user' and (not isinstance(access_token, str) or not access_token):
            raise PermissionError('Verified user access token is required for this operation')
        key = self._service_role_key if role == 'service' else self.publishable_key
        bearer = self._service_role_key if role == 'service' else access_token
        query = urlencode(params or [], doseq=True)
        url = self.base_url + path + (('?' + query) if query else '')
        headers = {
            'Accept': 'application/json',
            'apikey': key,
            'Authorization': f'Bearer {bearer}',
            'User-Agent': 'CampaignCrew-SupabasePersistence/1',
        }
        if json_body is not None:
            headers['Content-Type'] = 'application/json'
        if prefer:
            headers['Prefer'] = prefer
        if range_header:
            headers['Range'] = range_header
        body = json.dumps(json_body, separators=(',', ':'), ensure_ascii=False).encode() if json_body is not None else None
        request = Request(url, data=body, headers=headers, method=method.upper())
        try:
            try:
                response = self.opener.open(request, timeout=self.timeout)
            except HTTPError as exc:
                payload = exc.read(65_537)
                if len(payload) > 65_536:
                    payload = b''
                # PostgREST's machine code identifies the failure class. Never retain
                # its message/details/hint because they can contain row data or SQL.
                upstream_code = None
                try:
                    decoded = json.loads(payload.decode('utf-8')) if payload else None
                    candidate = decoded.get('code') if isinstance(decoded, dict) else None
                    if isinstance(candidate, str) and len(candidate) <= 32 and all(
                            char.isascii() and (char.isupper() or char.isdigit() or char == '_')
                            for char in candidate):
                        upstream_code = candidate
                except (UnicodeDecodeError, json.JSONDecodeError):
                    pass
                resource = path.split('/', 1)[0]
                if resource not in {'campaigns', 'agent_messages', 'campaign_artifacts',
                                    'campaign_approval_history', 'execution_authorizations',
                                    'execution_requests', 'rpc'}:
                    resource = 'other'
                raise SupabasePersistenceError(
                    f'Supabase Data API rejected the request ({exc.code})',
                    upstream_status=exc.code, upstream_code=upstream_code,
                    resource=resource) from None
            with response:
                raw = response.read(1_048_577)
                if len(raw) > 1_048_576:
                    raise SupabasePersistenceError('Supabase Data API response exceeded the size limit')
                headers_out = {str(k).lower(): str(v) for k, v in response.headers.items()}
                try:
                    value = json.loads(raw.decode('utf-8')) if raw else None
                except (UnicodeDecodeError, json.JSONDecodeError):
                    raise SupabasePersistenceError('Supabase Data API returned invalid JSON') from None
                return DataApiResponse(response.status, headers_out, value)
        except SupabasePersistenceError:
            raise
        except (URLError, TimeoutError, OSError):
            raise SupabasePersistenceError('Supabase Data API is unavailable; inspect persisted request state before retrying') from None


class SupabaseStorageApi:
    """Bounded private Storage HTTP client; uploads are server-only, reads use caller JWTs."""

    MAX_BYTES = 10 * 1024 * 1024
    MEDIA_SUFFIX = {
        'image/svg+xml': '.svg',
        'image/png': '.png',
        'application/zip': '.zip',
    }

    def __init__(self, url: str, publishable_key: str, service_role_key: str,
                 *, opener=None, timeout: float = 8):
        parsed = urlsplit(url.strip() if isinstance(url, str) else '')
        local_http = parsed.scheme == 'http' and parsed.hostname in ('127.0.0.1', 'localhost')
        if ((parsed.scheme != 'https' and not local_http) or not parsed.hostname
                or parsed.username or parsed.password or parsed.query or parsed.fragment
                or parsed.path not in ('', '/')):
            raise ValueError('Supabase URL must be an HTTPS project URL (or local loopback)')
        if not isinstance(publishable_key, str) or not publishable_key.strip():
            raise ValueError('Supabase publishable key is required')
        if not isinstance(service_role_key, str) or not service_role_key.strip():
            raise ValueError('Server-only Supabase service key is required')
        if not 0 < timeout <= 20:
            raise ValueError('Supabase request timeout is outside the allowed range')
        self.base_url = url.rstrip('/') + '/storage/v1/object/'
        self.publishable_key = publishable_key.strip()
        self._service_role_key = service_role_key.strip()
        self.timeout = timeout
        self.opener = opener or build_opener(_NoRedirect())

    @classmethod
    def from_environment(cls):
        return cls(os.environ.get('SUPABASE_URL', ''),
                   os.environ.get('SUPABASE_PUBLISHABLE_KEY', ''),
                   os.environ.get('SUPABASE_SERVICE_ROLE_KEY', ''))

    @classmethod
    def _validate_path(cls, path: str, media_type: str | None = None):
        if not isinstance(path, str) or len(path) > 256 or '\\' in path or '%' in path:
            raise ValueError('Invalid private artifact path')
        parts = path.split('/')
        if len(parts) != 3 or any(not part or part in ('.', '..') for part in parts):
            raise ValueError('Invalid private artifact path')
        try:
            if str(UUID(parts[0])) != parts[0] or str(UUID(parts[1])) != parts[1]:
                raise ValueError
            artifact = parts[2]
            artifact_id, dot, suffix = artifact.rpartition('.')
            if str(UUID(artifact_id)) != artifact_id:
                raise ValueError
        except (ValueError, TypeError, AttributeError):
            raise ValueError('Invalid private artifact path') from None
        expected_type = next((kind for kind, ext in cls.MEDIA_SUFFIX.items() if dot and ext == f'.{suffix}'), None)
        if expected_type is None or (media_type is not None and cls.MEDIA_SUFFIX.get(media_type) != f'.{suffix}'):
            raise ValueError('Artifact path and media type do not match')
        return expected_type

    def _request(self, method: str, path: str, *, media_type: str | None = None,
                 content: bytes | None = None, access_token: str | None = None) -> bytes:
        if method not in ('POST', 'GET', 'DELETE'):
            raise ValueError('Unsupported private Storage operation')
        inferred_type = self._validate_path(path, media_type)
        is_upload_or_delete = method in ('POST', 'DELETE')
        if is_upload_or_delete:
            key = self._service_role_key
            bearer = self._service_role_key
        else:
            if not isinstance(access_token, str) or not access_token:
                raise PermissionError('Verified user access token is required for Storage reads')
            key = self.publishable_key
            bearer = access_token
        access_prefix = 'authenticated/' if method == 'GET' else ''
        url = self.base_url + access_prefix + 'campaign-artifacts/' + quote(path, safe='/')
        headers = {
            'Accept': 'application/octet-stream',
            'apikey': key,
            'Authorization': f'Bearer {bearer}',
            'User-Agent': 'CampaignCrew-SupabaseStorage/1',
        }
        if method == 'POST':
            if not isinstance(content, bytes) or not 1 <= len(content) <= self.MAX_BYTES:
                raise ValueError('Artifact size is outside the private Storage limit')
            if media_type != inferred_type:
                raise ValueError('Unsupported private artifact media type')
            headers['Content-Type'] = media_type
            headers['x-upsert'] = 'true'
        request = Request(url, data=content if method == 'POST' else None,
                          headers=headers, method=method)
        try:
            try:
                response = self.opener.open(request, timeout=self.timeout)
            except HTTPError as exc:
                exc.read(1024)
                raise SupabasePersistenceError(f'Supabase Storage rejected the request ({exc.code})') from None
            with response:
                raw = response.read(self.MAX_BYTES + 1)
                if len(raw) > self.MAX_BYTES:
                    raise SupabasePersistenceError('Supabase Storage response exceeded the artifact size limit')
                if method == 'GET' and response.status != 200:
                    raise SupabasePersistenceError('Supabase Storage returned an unexpected response')
                return raw
        except SupabasePersistenceError:
            raise
        except (URLError, TimeoutError, OSError):
            raise SupabasePersistenceError('Supabase Storage is unavailable; inspect artifact state before retrying') from None

    def upload(self, path: str, content: bytes, media_type: str):
        self._request('POST', path, media_type=media_type, content=content)

    def download(self, path: str, *, access_token: str, media_type: str):
        return self._request('GET', path, media_type=media_type, access_token=access_token)

    def delete(self, path: str, media_type: str):
        self._request('DELETE', path, media_type=media_type)


class SupabaseCampaignRepository:
    """Owner-scoped persistence implementation matching CampaignRepository."""

    _CAMPAIGN_SELECT = (
        'id,owner_id,mode,status,brief,visual_concept,copy_content,content_calendar,created_at,'
        'agent_messages(id,sequence,sender,recipient,message_type,payload,created_at),'
        'campaign_approval_history(id,actor_id,previous_status,new_status,reason,decided_at)'
    )

    def __init__(self, data_api: SupabaseDataApi, storage_api: SupabaseStorageApi | None = None):
        self.data_api = data_api
        self.storage_api = storage_api

    @staticmethod
    def _principal(principal: AuthenticatedPrincipal) -> str:
        """Satisfy the repository contract after validating a Supabase UUID subject."""
        return SupabaseCampaignRepository._owner(principal)

    @classmethod
    def from_environment(cls):
        return cls(SupabaseDataApi.from_environment(), SupabaseStorageApi.from_environment())

    @staticmethod
    def _owner(principal: AuthenticatedPrincipal) -> str:
        if not isinstance(principal, AuthenticatedPrincipal):
            raise PermissionError('Verified caller identity required')
        try:
            return str(UUID(principal.subject))
        except (ValueError, TypeError, AttributeError):
            raise PermissionError('Verified Supabase user UUID required') from None

    @staticmethod
    def _user_token(principal: AuthenticatedPrincipal) -> str:
        SupabaseCampaignRepository._owner(principal)
        token = principal.access_token
        if not isinstance(token, str) or not token:
            raise PermissionError('Verified user access token is required')
        return token

    def _request(self, method, path, *, params=None, body=None, role='service', principal=None,
                 prefer=None, range_header=None):
        return self.data_api.request(method, path, params=params, json_body=body, role=role,
            access_token=self._user_token(principal) if role == 'user' else None,
            prefer=prefer, range_header=range_header)

    @staticmethod
    def _rows(response: DataApiResponse) -> list[dict]:
        if not isinstance(response.data, list) or any(not isinstance(row, dict) for row in response.data):
            raise SupabasePersistenceError('Supabase returned an unexpected row shape')
        return response.data

    @staticmethod
    def _one(response: DataApiResponse) -> dict | None:
        rows = SupabaseCampaignRepository._rows(response)
        return rows[0] if rows else None

    @staticmethod
    def _uuid(value: str, label='identifier') -> str:
        try:
            return str(UUID(value))
        except (ValueError, TypeError, AttributeError):
            raise ValueError(f'Valid UUID {label} required') from None

    @staticmethod
    def _to_timestamp(value: float | str) -> str:
        if isinstance(value, str):
            try:
                return datetime.fromtimestamp(float(value), timezone.utc).isoformat()
            except (ValueError, TypeError):
                return value
        return datetime.fromtimestamp(value, timezone.utc).isoformat()

    @staticmethod
    def _brief_payload(campaign: dict) -> dict:
        request = campaign.get('brief') or {}
        workflow = {key: campaign.get(key) for key in (
            'mode', 'execution_provider', 'communication_provider', 'revision_count',
            'alignment_resolved', 'strategy')}
        return {'request': request, 'workflow': workflow}

    @staticmethod
    def _campaign_row(owner_id: str, campaign: dict) -> dict:
        campaign_id = SupabaseCampaignRepository._uuid(campaign.get('campaign_id'), 'campaign ID')
        if campaign.get('status') != 'pending_human_approval':
            raise ValueError('Only pending campaigns can be persisted')
        return {
            'id': campaign_id,
            'owner_id': owner_id,
            'mode': 'live' if str(campaign.get('mode', '')).startswith('lyzr_api') else 'demo',
            'status': 'pending_human_approval',
            'brief': SupabaseCampaignRepository._brief_payload(campaign),
            'visual_concept': campaign.get('visual_concept'),
            'copy_content': campaign.get('copy'),
            'content_calendar': campaign.get('calendar'),
        }

    def _campaign_json(self, row: dict, *, execution: dict | None = None) -> dict:
        try:
            bundle = row['brief'] if isinstance(row['brief'], dict) else {}
            request = bundle.get('request') or {}
            workflow = bundle.get('workflow') or {}
            messages = sorted(row.get('agent_messages') or [], key=lambda item: item.get('sequence', 0))
            approvals = sorted(row.get('campaign_approval_history') or [], key=lambda item: item.get('decided_at', ''))
            outputs_complete = all(row.get(field) is not None for field in ('visual_concept', 'copy_content', 'content_calendar'))
            state = 'complete' if outputs_complete else 'in_progress'
            if execution and execution.get('status') in ('failed', 'result_read_uncertain'):
                state = execution['status']
            logs = [item.get('payload', {}) for item in messages]
            handoff_logs = [item for item in logs if not (
                isinstance(item, dict) and str(item.get('kind', '')).startswith('quality_review_'))]
            quality_review = self._quality_review_from_messages(messages)
            alignment_resolved = workflow.get('alignment_resolved', True)
            # Live attempts are first inserted with a pre-generation workflow
            # placeholder. The final feedback handoff carries the computed
            # outcome, so prefer that durable value after generation completes.
            for message in reversed(logs):
                outcome = message.get('alignment_resolved') if isinstance(message, dict) else None
                if type(outcome) is bool:
                    alignment_resolved = outcome
                    break
            result = {
                'campaign_id': row['id'],
                'status': row['status'],
                'mode': workflow.get('mode') or row.get('mode', 'demo'),
                'execution_provider': workflow.get('execution_provider'),
                'communication_provider': workflow.get('communication_provider'),
                'created_at': row.get('created_at'),
                'brief': request,
                'revision_count': workflow.get('revision_count', max(0, len(handoff_logs) // 2 - 1)),
                'alignment_resolved': alignment_resolved,
                'visual_concept': row.get('visual_concept'),
                'copy': row.get('copy_content'),
                'calendar': row.get('content_calendar'),
                'logs': logs,
                'strategy': workflow.get('strategy') or {
                    'objective': request.get('objective'),
                    'duration_days': request.get('duration'),
                    'audience': request.get('audience'),
                },
                'generation_state': state,
            }
            if quality_review is not None:
                result['quality_review'] = quality_review
            if approvals:
                result['reviewed_at'] = approvals[-1].get('decided_at')
            return result
        except (KeyError, TypeError):
            raise SupabasePersistenceError('Stored campaign row failed validation') from None

    @staticmethod
    def _quality_review_from_messages(messages):
        outcomes = {}
        latest_review_id = None
        for message in sorted(messages or [], key=lambda item: item.get('sequence', 0)):
            payload = message.get('payload')
            if not isinstance(payload, dict) or not str(payload.get('kind', '')).startswith('quality_review_'):
                continue
            review_id = payload.get('review_id')
            if not isinstance(review_id, str):
                continue
            if payload.get('kind') == 'quality_review_started':
                latest_review_id = review_id
                outcomes[review_id] = {'status': 'in_progress', 'review_id': review_id,
                                       'timestamp': payload.get('timestamp')}
            elif payload.get('kind') == 'quality_review_completed':
                latest_review_id = review_id
                outcomes[review_id] = {key: payload.get(key) for key in
                    ('status', 'review_id', 'provider', 'model', 'sdk_version', 'feedback',
                     'query_invocations', 'tool_invocations', 'timestamp')}
            elif payload.get('kind') == 'quality_review_failed':
                latest_review_id = review_id
                outcomes[review_id] = {key: payload.get(key) for key in
                    ('status', 'review_id', 'error_category', 'timestamp')}
        return outcomes.get(latest_review_id) if latest_review_id else None

    def _campaign_row_for_quality_review(self, principal, campaign_id):
        owner_id = self._owner(principal)
        campaign_id = self._uuid(campaign_id, 'campaign ID')
        row = self._one(self._request('GET', 'campaigns', role='user', principal=principal,
            params=[('select', self._CAMPAIGN_SELECT), ('id', f'eq.{campaign_id}'),
                    ('owner_id', f'eq.{owner_id}'), ('limit', '1')]))
        return row

    def _append_quality_review_message(self, principal, campaign_id, row, payload, message_type):
        owner_id = self._owner(principal)
        messages = row.get('agent_messages') or []
        sequence = max((item.get('sequence', 0) for item in messages
                        if isinstance(item, dict) and type(item.get('sequence')) is int), default=0) + 1
        message = {'campaign_id': self._uuid(campaign_id, 'campaign ID'), 'owner_id': owner_id,
                   'sequence': sequence, 'sender': 'AdaL Copy Quality Reviewer',
                   'recipient': 'human reviewer', 'message_type': message_type,
                   'payload': payload}
        try:
            response = self._request('POST', 'agent_messages', body=message, prefer='return=minimal')
        except SupabasePersistenceError as exc:
            # A unique-sequence race means another request reserved the next
            # message position first. No inference starts unless reservation
            # persistence succeeds.
            if exc.upstream_status == 409:
                raise ValueError('Campaign review changed concurrently') from None
            raise
        if not 200 <= response.status < 300:
            raise SupabasePersistenceError('Supabase did not confirm reviewer message persistence',
                                           resource='agent_messages')

    def begin_quality_review(self, principal: AuthenticatedPrincipal, campaign_id: str, review_id: str):
        owner_id = self._owner(principal)
        review_id = self._uuid(review_id, 'review ID')
        row = self._campaign_row_for_quality_review(principal, campaign_id)
        if not row:
            return None
        campaign = self._campaign_json(row)
        if row.get('status') != 'pending_human_approval' or campaign.get('generation_state') != 'complete':
            raise ValueError('Campaign is not awaiting human review')
        matching_messages = [item for item in row.get('agent_messages') or []
                             if isinstance(item.get('payload'), dict)
                             and item['payload'].get('review_id') == review_id]
        same_request = self._quality_review_from_messages(matching_messages)
        if same_request:
            campaign['quality_review'] = same_request
            return {'campaign': campaign, 'started': False}
        previous = self._quality_review_from_messages(row.get('agent_messages') or [])
        if previous and previous.get('status') == 'in_progress':
            raise ValueError('A prior AdaL review has no recorded outcome')
        event = {'kind': 'quality_review_started', 'review_id': review_id,
                 'sender': 'AdaL Copy Quality Reviewer', 'recipient': 'human reviewer',
                 'timestamp': datetime.now(timezone.utc).isoformat()}
        self._append_quality_review_message(principal, campaign_id, row, event,
                                            'quality_review_started')
        return {'campaign': {**campaign, 'quality_review': {'status': 'in_progress', 'review_id': review_id}},
                'started': True}

    def finish_quality_review(self, principal: AuthenticatedPrincipal, campaign_id: str,
                              review_id: str, outcome: dict):
        self._owner(principal)
        campaign_id = self._uuid(campaign_id, 'campaign ID')
        review_id = self._uuid(review_id, 'review ID')
        if not isinstance(outcome, dict) or outcome.get('status') not in ('completed', 'failed'):
            raise ValueError('AdaL review outcome is invalid')
        row = self._campaign_row_for_quality_review(principal, campaign_id)
        if not row:
            return None
        review_state = self._quality_review_from_messages(row.get('agent_messages') or [])
        if not review_state or review_state.get('review_id') != review_id or review_state.get('status') != 'in_progress':
            raise ValueError('AdaL review reservation was not found')
        timestamp = datetime.now(timezone.utc).isoformat()
        if outcome['status'] == 'completed':
            feedback = outcome.get('feedback')
            if (not isinstance(feedback, str) or not feedback.strip() or len(feedback) > 4000
                    or outcome.get('query_invocations') != 1 or outcome.get('tool_invocations') != 0):
                raise ValueError('AdaL review feedback is invalid')
            payload = {'kind': 'quality_review_completed', 'status': 'completed',
                       'sender': 'AdaL Copy Quality Reviewer', 'recipient': 'human reviewer',
                       'review_id': review_id, 'provider': 'adal_sdk',
                       'model': outcome.get('model'), 'sdk_version': outcome.get('sdk_version'),
                       'feedback': feedback, 'query_invocations': 1, 'tool_invocations': 0,
                       'timestamp': timestamp}
            message_type = 'quality_review_completed'
        else:
            category = outcome.get('error_category')
            if category not in ('authentication', 'configuration', 'runtime_unavailable', 'timeout',
                                'provider_failed', 'malformed_response', 'tool_invocation',
                                'execution_failed', 'persistence_failed'):
                category = 'execution_failed'
            payload = {'kind': 'quality_review_failed', 'status': 'failed',
                       'sender': 'AdaL Copy Quality Reviewer', 'recipient': 'human reviewer',
                       'review_id': review_id, 'error_category': category, 'timestamp': timestamp}
            message_type = 'quality_review_failed'
        self._append_quality_review_message(principal, campaign_id, row, payload, message_type)
        return self.get_campaign(principal, campaign_id)

    def _execution_for_campaign(self, principal, campaign_ids: list[str]) -> dict[str, dict]:
        if not campaign_ids:
            return {}
        values = ','.join(self._uuid(value, 'campaign ID') for value in campaign_ids)
        rows = self._rows(self._request('GET', 'execution_requests', role='user', principal=principal,
            params=[('select', 'campaign_id,status,lyzr_calls_used,band_requests_used,authorization_id,idempotency_key,request_sha256,lyzr_call_limit,band_request_limit,revision_limit'),
                    ('owner_id', f'eq.{self._owner(principal)}'), ('campaign_id', f'in.({values})')]))
        return {row['campaign_id']: row for row in rows}

    def create_campaign(self, principal: AuthenticatedPrincipal, campaign: dict):
        owner_id = self._owner(principal)
        row = self._campaign_row(owner_id, campaign)
        created = self._one(self._request('POST', 'campaigns', body=row, prefer='return=representation'))
        if not created:
            raise SupabasePersistenceError('Supabase did not return the created campaign')
        logs = campaign.get('logs') or []
        if logs:
            messages = []
            for sequence, entry in enumerate(logs, 1):
                if not isinstance(entry, dict):
                    raise ValueError('Campaign message log is invalid')
                messages.append({
                    'campaign_id': row['id'], 'owner_id': owner_id, 'sequence': sequence,
                    'sender': entry.get('sender'), 'recipient': entry.get('recipient'),
                    'message_type': entry.get('kind'), 'payload': entry,
                })
            self._request('POST', 'agent_messages', body=messages, prefer='return=minimal')
        return campaign['campaign_id']

    def get_campaign(self, principal: AuthenticatedPrincipal, campaign_id: str):
        owner_id = self._owner(principal)
        campaign_id = self._uuid(campaign_id, 'campaign ID')
        row = self._one(self._request('GET', 'campaigns', role='user', principal=principal,
            params=[('select', self._CAMPAIGN_SELECT), ('id', f'eq.{campaign_id}'),
                    ('owner_id', f'eq.{owner_id}'), ('limit', '1')]))
        if not row:
            return None
        execution = self._execution_for_campaign(principal, [campaign_id]).get(campaign_id)
        return self._campaign_json(row, execution=execution)

    def list_campaigns(self, principal: AuthenticatedPrincipal, *, limit=50, offset=0):
        owner_id = self._owner(principal)
        if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or offset < 0:
            raise ValueError('Invalid campaign history page')
        rows = self._rows(self._request('GET', 'campaigns', role='user', principal=principal,
            params=[('select', self._CAMPAIGN_SELECT), ('owner_id', f'eq.{owner_id}'),
                    ('order', 'created_at.desc'), ('limit', str(limit)), ('offset', str(offset))]))
        execution = self._execution_for_campaign(principal, [row['id'] for row in rows])
        return [self._campaign_json(row, execution=execution.get(row['id'])) for row in rows]

    def campaign_count(self, principal: AuthenticatedPrincipal):
        owner_id = self._owner(principal)
        response = self._request('GET', 'campaigns', role='user', principal=principal,
            params=[('select', 'id'), ('owner_id', f'eq.{owner_id}')],
            prefer='count=exact', range_header='0-0')
        content_range = response.headers.get('content-range', '')
        total = content_range.rsplit('/', 1)[-1]
        if total == '*' or not total.isdigit():
            raise SupabasePersistenceError('Supabase campaign count was not returned')
        return int(total)

    def decide_campaign(self, principal: AuthenticatedPrincipal, campaign_id: str, approve: bool):
        if type(approve) is not bool:
            raise ValueError('Approval must be boolean')
        owner_id = self._owner(principal)
        campaign_id = self._uuid(campaign_id, 'campaign ID')
        row = self._one(self._request('PATCH', 'campaigns', role='user', principal=principal,
            params=[('id', f'eq.{campaign_id}'), ('owner_id', f'eq.{owner_id}'),
                    ('status', 'eq.pending_human_approval'), ('select', 'id,status')],
            body={'status': 'approved' if approve else 'rejected'}, prefer='return=representation'))
        if not row:
            existing = self.get_campaign(principal, campaign_id)
            if not existing:
                return None
            raise ValueError('Campaign is not pending review')
        result = self.get_campaign(principal, campaign_id)
        if not result or result['status'] != row['status']:
            raise SupabasePersistenceError('Campaign decision could not be confirmed')
        return result

    def approval_history(self, principal: AuthenticatedPrincipal, campaign_id: str):
        owner_id = self._owner(principal)
        campaign_id = self._uuid(campaign_id, 'campaign ID')
        rows = self._rows(self._request('GET', 'campaign_approval_history', role='user', principal=principal,
            params=[('select', 'owner_id,actor_id,previous_status,new_status,reason,decided_at'),
                    ('campaign_id', f'eq.{campaign_id}'), ('owner_id', f'eq.{owner_id}'),
                    ('order', 'decided_at.asc')]))
        return rows

    def record_artifact(self, principal: AuthenticatedPrincipal, *, artifact_id: str, campaign_id: str,
                        storage_path: str, media_type: str, byte_length: int, sha256: str):
        owner_id = self._owner(principal)
        campaign_id = self._uuid(campaign_id, 'campaign ID')
        artifact_id = self._uuid(artifact_id, 'artifact ID')
        suffix_by_type = {'image/svg+xml': '.svg', 'image/png': '.png', 'application/zip': '.zip'}
        if media_type not in suffix_by_type or type(byte_length) is not int or not 1 <= byte_length <= 10 * 1024 * 1024:
            raise ValueError('Artifact type or size is outside the private storage policy')
        if not isinstance(sha256, str) or len(sha256) != 64 or any(ch not in '0123456789abcdef' for ch in sha256):
            raise ValueError('Artifact SHA-256 must be lowercase hexadecimal')
        expected = f'{owner_id}/{campaign_id}/{artifact_id}{suffix_by_type[media_type]}'
        if storage_path != expected:
            raise ValueError('Artifact path must be owner and campaign scoped')
        existing = self._one(self._request('GET', 'campaigns', role='user', principal=principal,
            params=[('select', 'id'), ('id', f'eq.{campaign_id}'),
                    ('owner_id', f'eq.{owner_id}'), ('limit', '1')]))
        if not existing:
            raise PermissionError('Campaign owner authorization failed')
        self._request('POST', 'campaign_artifacts', body={'id': artifact_id, 'campaign_id': campaign_id,
            'owner_id': owner_id, 'storage_path': expected, 'media_type': media_type,
            'byte_length': byte_length, 'sha256': sha256}, prefer='return=minimal')

    def get_artifact(self, principal: AuthenticatedPrincipal, artifact_id: str):
        owner_id = self._owner(principal)
        artifact_id = self._uuid(artifact_id, 'artifact ID')
        return self._one(self._request('GET', 'campaign_artifacts', role='user', principal=principal,
            params=[('select', 'id,campaign_id,owner_id,storage_path,media_type,byte_length,sha256,created_at'),
                    ('id', f'eq.{artifact_id}'), ('owner_id', f'eq.{owner_id}'), ('limit', '1')]))

    def store_approved_export(self, principal: AuthenticatedPrincipal, campaign_id: str, content: bytes):
        """Persist a deterministic approved export, then read it back through the owner's JWT."""
        if self.storage_api is None:
            raise SupabasePersistenceError('Private campaign Storage is not configured')
        owner_id = self._owner(principal)
        campaign_id = self._uuid(campaign_id, 'campaign ID')
        if not isinstance(content, bytes) or not 1 <= len(content) <= self.storage_api.MAX_BYTES:
            raise ValueError('Export size is outside the private Storage limit')
        campaign = self._one(self._request('GET', 'campaigns', role='user', principal=principal,
            params=[('select', 'id,status'), ('id', f'eq.{campaign_id}'),
                    ('owner_id', f'eq.{owner_id}'), ('limit', '1')]))
        if not campaign:
            raise PermissionError('Campaign owner authorization failed')
        if campaign.get('status') != 'approved':
            raise ValueError('Human approval is required before export storage')

        media_type = 'application/zip'
        digest = hashlib.sha256(content).hexdigest()
        artifact_id = str(uuid5(NAMESPACE_URL,
            f'campaigncrew-export:{owner_id}:{campaign_id}:{digest}'))
        path = f'{owner_id}/{campaign_id}/{artifact_id}.zip'
        existing = self._one(self._request('GET', 'campaign_artifacts', role='user', principal=principal,
            params=[('select', 'id,campaign_id,owner_id,storage_path,media_type,byte_length,sha256'),
                    ('id', f'eq.{artifact_id}'), ('owner_id', f'eq.{owner_id}'), ('limit', '1')]))
        expected = {'id': artifact_id, 'campaign_id': campaign_id, 'owner_id': owner_id, 'storage_path': path,
                    'media_type': media_type, 'byte_length': len(content), 'sha256': digest}
        if existing:
            if any(existing.get(key) != value for key, value in expected.items()):
                raise SupabasePersistenceError('Stored export metadata does not match this artifact')
        else:
            self.storage_api.upload(path, content, media_type)
            try:
                self.record_artifact(principal, artifact_id=artifact_id, campaign_id=campaign_id,
                    storage_path=path, media_type=media_type, byte_length=len(content), sha256=digest)
            except Exception:
                # The POST may have succeeded before a network error. Check through
                # the owner-scoped API before deciding whether this object is orphaned.
                try:
                    persisted = self._one(self._request('GET', 'campaign_artifacts', role='user',
                        principal=principal, params=[('select', 'id,campaign_id,owner_id,storage_path,media_type,byte_length,sha256'),
                            ('id', f'eq.{artifact_id}'), ('owner_id', f'eq.{owner_id}'), ('limit', '1')]))
                except Exception:
                    raise
                if not persisted:
                    try:
                        self.storage_api.delete(path, media_type)
                    except Exception:
                        pass
                    raise
                if any(persisted.get(key) != value for key, value in expected.items()):
                    raise SupabasePersistenceError('Stored export metadata does not match this artifact') from None

        downloaded = self.download_artifact(principal, artifact_id, campaign_id=campaign_id)
        if len(downloaded) != len(content) or hashlib.sha256(downloaded).hexdigest() != digest:
            raise SupabasePersistenceError('Private Storage returned an artifact with an invalid digest')
        return artifact_id, downloaded

    def download_artifact(self, principal: AuthenticatedPrincipal, artifact_id: str, *, campaign_id: str):
        if self.storage_api is None:
            raise SupabasePersistenceError('Private campaign Storage is not configured')
        owner_id = self._owner(principal)
        artifact_id = self._uuid(artifact_id, 'artifact ID')
        campaign_id = self._uuid(campaign_id, 'campaign ID')
        campaign = self._one(self._request('GET', 'campaigns', role='user', principal=principal,
            params=[('select', 'id,status'), ('id', f'eq.{campaign_id}'),
                    ('owner_id', f'eq.{owner_id}'), ('limit', '1')]))
        if not campaign:
            raise PermissionError('Campaign owner authorization failed')
        if campaign.get('status') != 'approved':
            raise PermissionError('Approved campaign access is required for artifact download')
        artifact = self.get_artifact(principal, artifact_id)
        if not artifact or artifact.get('campaign_id') != campaign_id:
            raise PermissionError('Artifact owner authorization failed')
        expected_prefix = f'{owner_id}/{campaign_id}/{artifact_id}'
        if (artifact.get('owner_id') != owner_id
                or artifact.get('storage_path', '').rsplit('.', 1)[0] != expected_prefix
                or artifact.get('media_type') not in SupabaseStorageApi.MEDIA_SUFFIX):
            raise SupabasePersistenceError('Stored artifact metadata failed validation')
        token = self._user_token(principal)
        content = self.storage_api.download(artifact['storage_path'], access_token=token,
                                            media_type=artifact['media_type'])
        if (len(content) != artifact.get('byte_length')
                or hashlib.sha256(content).hexdigest() != artifact.get('sha256')):
            raise SupabasePersistenceError('Private Storage returned an artifact with an invalid digest')
        return content

    def prepare_live_attempt(self, principal: AuthenticatedPrincipal, *, campaign_id: str,
                             campaign_draft: dict, authorization_id: str, idempotency_key: str,
                             request_hash: str, expires_at: float):
        owner_id = self._owner(principal)
        campaign_id = self._uuid(campaign_id, 'campaign ID')
        authorization_id = self._uuid(authorization_id, 'authorization ID')
        idempotency_key = self._uuid(idempotency_key, 'idempotency key')
        if (campaign_draft.get('campaign_id') != campaign_id
                or campaign_draft.get('generation_state') != 'in_progress'
                or campaign_draft.get('status') != 'pending_human_approval'):
            raise ValueError('Invalid live campaign draft')
        if not isinstance(request_hash, str) or len(request_hash) != 64 or any(ch not in '0123456789abcdef' for ch in request_hash):
            raise ValueError('A lowercase SHA-256 request hash is required')
        current = time.time()
        if (isinstance(expires_at, bool) or not isinstance(expires_at, (int, float))
                or not math.isfinite(expires_at) or not current < expires_at <= current + 900):
            raise ValueError('Execution authorization must expire within 15 minutes')
        expiry = datetime.fromtimestamp(expires_at, timezone.utc).isoformat()
        request = campaign_draft.get('brief') or {}
        workflow = {key: campaign_draft.get(key) for key in (
            'mode', 'execution_provider', 'communication_provider', 'revision_count',
            'alignment_resolved', 'strategy')}
        response = self._request('POST', 'rpc/prepare_live_attempt', body={
            'p_campaign_id': campaign_id, 'p_owner_id': owner_id,
            'p_authorization_id': authorization_id, 'p_idempotency_key': idempotency_key,
            'p_request_sha256': request_hash, 'p_expires_at': expiry,
            'p_brief': {'request': request, 'workflow': workflow},
        })
        result = response.data[0] if isinstance(response.data, list) and response.data else response.data
        if not isinstance(result, dict) or type(result.get('created')) is not bool:
            raise SupabasePersistenceError('Supabase did not confirm the live attempt transaction')
        result_campaign_id = self._uuid(result.get('campaign_id', campaign_id), 'campaign ID')
        persisted_campaign = campaign_draft if result['created'] else self.get_campaign(principal, result_campaign_id)
        if not persisted_campaign:
            raise SupabasePersistenceError('Existing idempotent campaign could not be retrieved')
        return {'created': result['created'], 'campaign': persisted_campaign,
                'authorization_id': result.get('authorization_id', authorization_id),
                'status': result.get('status', 'pending')}

    def get_campaign_for_idempotency(self, principal: AuthenticatedPrincipal, idempotency_key: str):
        owner_id = self._owner(principal)
        key = self._uuid(idempotency_key, 'idempotency key')
        authorization = self._one(self._request('GET', 'execution_authorizations', role='user', principal=principal,
            params=[('select', 'id,campaign_id,owner_id,idempotency_key,brief_sha256,lyzr_call_limit,band_request_limit,revision_limit,expires_at'),
                    ('owner_id', f'eq.{owner_id}'), ('idempotency_key', f'eq.{key}'), ('limit', '1')]))
        if not authorization:
            return None
        execution = self._one(self._request('GET', 'execution_requests', role='user', principal=principal,
            params=[('select', '*'), ('authorization_id', f"eq.{authorization['id']}"),
                    ('owner_id', f'eq.{owner_id}'), ('limit', '1')]))
        if not execution:
            return None
        return {**authorization, **execution, 'authorization_id': authorization['id'],
                'request_hash': execution['request_sha256'], 'lyzr_used': execution['lyzr_calls_used'],
                'band_used': execution['band_requests_used']}

    def get_execution_by_authorization(self, principal: AuthenticatedPrincipal, authorization_id: str):
        owner_id = self._owner(principal)
        authorization_id = self._uuid(authorization_id, 'authorization ID')
        row = self._one(self._request('GET', 'execution_requests', role='user', principal=principal,
            params=[('select', '*'), ('authorization_id', f'eq.{authorization_id}'),
                    ('owner_id', f'eq.{owner_id}'), ('limit', '1')]))
        if not row:
            return None
        return {**row, 'authorization_id': row['authorization_id'],
                'lyzr_used': row['lyzr_calls_used'], 'band_used': row['band_requests_used']}

    def complete_live_campaign(self, principal: AuthenticatedPrincipal, campaign: dict):
        owner_id = self._owner(principal)
        campaign_id = self._uuid(campaign.get('campaign_id'), 'campaign ID')
        if campaign.get('status') != 'pending_human_approval':
            raise ValueError('Only completed pending campaigns can be saved')
        if campaign.get('revision_count') != 0:
            raise ValueError('Live collaboration persistence expects zero revisions')
        logs = campaign.get('logs')
        if not isinstance(logs, list) or len(logs) != 2:
            raise ValueError('A completed live campaign must contain both correlated handoffs')
        expected = (('visual', 'copy', 'concept'), ('copy', 'visual', 'feedback'))
        copy = campaign.get('copy')
        visual = campaign.get('visual_concept')
        if not isinstance(copy, dict) or not isinstance(visual, dict):
            raise ValueError('Live campaign outputs are incomplete')
        feedback = copy.get('feedback')
        if not isinstance(feedback, dict) or type(feedback.get('revise')) is not bool:
            raise ValueError('Live campaign feedback is incomplete')
        alignment_resolved = not (feedback['revise'] or copy.get('headline') != visual.get('headline'))
        if type(campaign.get('alignment_resolved')) is not bool or campaign['alignment_resolved'] != alignment_resolved:
            raise ValueError('Live campaign alignment does not match generated feedback')

        message_rows = []
        for sequence, (entry, attribution) in enumerate(zip(logs, expected), 1):
            sender, recipient, kind = attribution
            if (not isinstance(entry, dict) or entry.get('campaign_id') != campaign_id
                    or entry.get('sender') != sender or entry.get('recipient') != recipient
                    or entry.get('kind') != kind or not isinstance(entry.get('payload'), dict)):
                raise ValueError('Live campaign handoff identity or attribution is invalid')
            # Keep the generated message intact and attach the computed workflow
            # outcome to its final feedback envelope for durable retrieval.
            persisted_entry = dict(entry)
            if kind == 'feedback':
                persisted_entry['alignment_resolved'] = alignment_resolved
            if len(json.dumps(persisted_entry, ensure_ascii=False).encode('utf-8')) > 65_536:
                raise ValueError('Live campaign handoff exceeds the persistence limit')
            message_rows.append({
                'campaign_id': campaign_id, 'owner_id': owner_id, 'sequence': sequence,
                'sender': sender, 'recipient': recipient, 'message_type': kind,
                'payload': persisted_entry,
            })
        updated = self._one(self._request('PATCH', 'campaigns', params=[('id', f'eq.{campaign_id}'),
            ('owner_id', f'eq.{owner_id}'), ('status', 'eq.pending_human_approval')],
            body={'visual_concept': visual,
                  'copy_content': copy, 'content_calendar': campaign.get('calendar')},
            prefer='return=representation'))
        if not updated:
            raise ValueError('Live campaign draft not found or no longer writable')
        response = self._request('POST', 'agent_messages', body=message_rows,
                                 prefer='return=minimal')
        if not 200 <= response.status < 300:
            raise SupabasePersistenceError('Supabase did not confirm live handoff persistence',
                                           resource='agent_messages')
        return {**campaign, 'generation_state': 'complete'}

    def fail_live_campaign(self, principal: AuthenticatedPrincipal, campaign_id: str, *, error_type: str):
        # The execution row is the durable source of failure/uncertain state. The
        # proposed schema intentionally keeps campaign review status pending.
        self._owner(principal)
        self._uuid(campaign_id, 'campaign ID')

    def authorize_execution(self, principal: AuthenticatedPrincipal, *, authorization_id: str,
                            campaign_id: str, idempotency_key: str, request_hash: str,
                            lyzr_limit: int, band_limit: int, expires_at: float):
        owner_id = self._owner(principal)
        if type(lyzr_limit) is not int or not 0 <= lyzr_limit <= 2 or type(band_limit) is not int or not 0 <= band_limit <= 8:
            raise ValueError('Persisted execution limits exceed the accepted 2/8/0 cap')
        if not isinstance(request_hash, str) or len(request_hash) != 64 or any(ch not in '0123456789abcdef' for ch in request_hash):
            raise ValueError('A lowercase SHA-256 request hash is required')
        self._request('POST', 'execution_authorizations', body={
            'id': self._uuid(authorization_id, 'authorization ID'),
            'campaign_id': self._uuid(campaign_id, 'campaign ID'), 'owner_id': owner_id,
            'idempotency_key': self._uuid(idempotency_key, 'idempotency key'),
            'brief_sha256': request_hash, 'lyzr_call_limit': lyzr_limit,
            'band_request_limit': band_limit, 'revision_limit': 0,
            'expires_at': self._to_timestamp(expires_at)}, prefer='return=minimal')

    def begin_execution(self, principal: AuthenticatedPrincipal, *, authorization_id: str,
                        idempotency_key: str, request_hash: str):
        owner_id = self._owner(principal)
        key = self._uuid(idempotency_key, 'idempotency key')
        auth_id = self._uuid(authorization_id, 'authorization ID')
        auth = self._one(self._request('GET', 'execution_authorizations', role='user', principal=principal,
            params=[('select', '*'), ('id', f'eq.{auth_id}'), ('owner_id', f'eq.{owner_id}'), ('limit', '1')]))
        if not auth or auth.get('brief_sha256') != request_hash or auth.get('idempotency_key') != key:
            raise PermissionError('Execution authorization is missing or mismatched')
        existing = self._one(self._request('GET', 'execution_requests', role='user', principal=principal,
            params=[('select', '*'), ('authorization_id', f'eq.{auth_id}'), ('owner_id', f'eq.{owner_id}'), ('limit', '1')]))
        if existing:
            if existing.get('request_sha256') != request_hash:
                raise ValueError('Idempotency key conflicts with another request')
            return {**existing, 'created': False, 'lyzr_used': existing['lyzr_calls_used'],
                    'band_used': existing['band_requests_used']}
        self._request('POST', 'execution_requests', body={
            'authorization_id': auth_id, 'campaign_id': auth['campaign_id'], 'owner_id': owner_id,
            'idempotency_key': key, 'request_sha256': request_hash, 'status': 'pending',
            'lyzr_call_limit': auth['lyzr_call_limit'], 'band_request_limit': auth['band_request_limit'],
            'revision_limit': 0, 'lyzr_calls_used': 0, 'band_requests_used': 0}, prefer='return=minimal')
        return {'authorization_id': auth_id, 'status': 'pending', 'created': True,
                'lyzr_used': 0, 'band_used': 0}

    def consume_budget(self, principal: AuthenticatedPrincipal, authorization_id: str, *, lyzr=0, band=0):
        owner_id = self._owner(principal)
        if type(lyzr) is not int or type(band) is not int or lyzr < 0 or band < 0 or lyzr + band == 0:
            raise ValueError('Positive integer operation usage required')
        response = self._request('POST', 'rpc/reserve_execution_budget', body={
            'p_authorization_id': self._uuid(authorization_id, 'authorization ID'),
            'p_owner_id': owner_id, 'p_lyzr': lyzr, 'p_band': band})
        if not response.data:
            raise ValueError('Execution budget exhausted or request is not pending')

    def finish_execution(self, principal: AuthenticatedPrincipal, authorization_id: str, *, status: str):
        owner_id = self._owner(principal)
        if status not in ('result_read_uncertain', 'succeeded', 'failed'):
            raise ValueError('Unsupported execution result state')
        completed = datetime.now(timezone.utc).isoformat() if status in ('succeeded', 'failed') else None
        row = self._one(self._request('PATCH', 'execution_requests', params=[
            ('authorization_id', f'eq.{self._uuid(authorization_id, "authorization ID")}'),
            ('owner_id', f'eq.{owner_id}'), ('status', 'in.(pending,result_read_uncertain)')],
            body={'status': status, 'completed_at': completed, 'updated_at': datetime.now(timezone.utc).isoformat()},
            prefer='return=representation'))
        if not row:
            raise ValueError('Execution request not found or transition rejected')
