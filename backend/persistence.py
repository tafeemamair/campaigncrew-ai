"""Provider-independent, durable campaign workflow storage.

Authentication is deliberately an adapter boundary: callers may construct an
AuthenticatedPrincipal only after validating a request with the configured
identity provider. This module never parses untrusted JWT claims or stores keys.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import sqlite3
import time
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    subject: str
    issuer: str
    access_token: str | None = field(default=None, repr=False, compare=False)

    def __post_init__(self):
        if not isinstance(self.subject, str) or not self.subject.strip():
            raise ValueError('Verified principal subject is required')
        if not isinstance(self.issuer, str) or not self.issuer.startswith('https://'):
            raise ValueError('Verified principal issuer is required')


class CampaignRepository:
    """SQLite adapter for owner-scoped campaign, approval and run records."""

    def __init__(self, path: str | Path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript('''
                PRAGMA foreign_keys=ON;
                CREATE TABLE IF NOT EXISTS campaigns (
                    campaign_id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    body_json TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('pending_human_approval','approved','rejected')),
                    created_at REAL NOT NULL,
                    UNIQUE(campaign_id,owner_id)
                );
                CREATE TABLE IF NOT EXISTS campaign_artifacts (
                    artifact_id TEXT PRIMARY KEY,
                    campaign_id TEXT NOT NULL,
                    owner_id TEXT NOT NULL,
                    storage_path TEXT NOT NULL UNIQUE,
                    media_type TEXT NOT NULL CHECK(media_type IN ('image/svg+xml','image/png','application/zip')),
                    byte_length INTEGER NOT NULL CHECK(byte_length BETWEEN 1 AND 10485760),
                    sha256 TEXT NOT NULL CHECK(length(sha256)=64),
                    created_at REAL NOT NULL,
                    FOREIGN KEY(campaign_id,owner_id) REFERENCES campaigns(campaign_id,owner_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS approval_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    campaign_id TEXT NOT NULL REFERENCES campaigns(campaign_id) ON DELETE RESTRICT,
                    owner_id TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    previous_status TEXT NOT NULL CHECK(previous_status='pending_human_approval'),
                    new_status TEXT NOT NULL CHECK(new_status IN ('approved','rejected')),
                    decided_at REAL NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS approval_history_no_update
                BEFORE UPDATE ON approval_history BEGIN SELECT RAISE(ABORT,'approval history is immutable'); END;
                CREATE TRIGGER IF NOT EXISTS approval_history_no_delete
                BEFORE DELETE ON approval_history BEGIN SELECT RAISE(ABORT,'approval history is immutable'); END;
                CREATE TABLE IF NOT EXISTS execution_authorizations (
                    authorization_id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    campaign_id TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    request_hash TEXT NOT NULL,
                    lyzr_limit INTEGER NOT NULL CHECK(lyzr_limit BETWEEN 0 AND 2),
                    band_limit INTEGER NOT NULL CHECK(band_limit BETWEEN 0 AND 8),
                    revision_limit INTEGER NOT NULL DEFAULT 0 CHECK(revision_limit=0),
                    expires_at REAL NOT NULL,
                    UNIQUE(owner_id,idempotency_key),
                    UNIQUE(authorization_id,campaign_id,owner_id),
                    FOREIGN KEY(campaign_id) REFERENCES campaigns(campaign_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS execution_requests (
                    authorization_id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    campaign_id TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    request_hash TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('pending','result_read_uncertain','succeeded','failed')),
                    lyzr_used INTEGER NOT NULL DEFAULT 0 CHECK(lyzr_used BETWEEN 0 AND lyzr_limit),
                    band_used INTEGER NOT NULL DEFAULT 0 CHECK(band_used BETWEEN 0 AND band_limit),
                    lyzr_limit INTEGER NOT NULL CHECK(lyzr_limit BETWEEN 0 AND 2),
                    band_limit INTEGER NOT NULL CHECK(band_limit BETWEEN 0 AND 8),
                    revision_limit INTEGER NOT NULL CHECK(revision_limit=0),
                    created_at REAL NOT NULL,
                    completed_at REAL,
                    FOREIGN KEY(authorization_id,campaign_id,owner_id)
                      REFERENCES execution_authorizations(authorization_id,campaign_id,owner_id),
                    CHECK((status IN ('succeeded','failed')) = (completed_at IS NOT NULL))
                );
                CREATE TRIGGER IF NOT EXISTS execution_identity_immutable
                BEFORE UPDATE ON execution_requests
                WHEN OLD.authorization_id!=NEW.authorization_id OR OLD.owner_id!=NEW.owner_id
                  OR OLD.campaign_id!=NEW.campaign_id OR OLD.idempotency_key!=NEW.idempotency_key
                  OR OLD.request_hash!=NEW.request_hash OR OLD.lyzr_limit!=NEW.lyzr_limit
                  OR OLD.band_limit!=NEW.band_limit OR OLD.revision_limit!=NEW.revision_limit
                  OR NEW.lyzr_used<OLD.lyzr_used OR NEW.band_used<OLD.band_used
                  OR NOT ((OLD.status='pending' AND NEW.status IN ('pending','result_read_uncertain','succeeded','failed'))
                       OR (OLD.status='result_read_uncertain' AND NEW.status IN ('result_read_uncertain','succeeded','failed')))
                BEGIN SELECT RAISE(ABORT,'invalid execution request mutation'); END;
            ''')

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=5, isolation_level='IMMEDIATE')
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _principal(principal: AuthenticatedPrincipal):
        if not isinstance(principal, AuthenticatedPrincipal):
            raise PermissionError('Verified caller identity required')
        return principal.subject

    def create_campaign(self, principal: AuthenticatedPrincipal, campaign: dict[str, Any]):
        owner_id = self._principal(principal)
        if campaign.get('status') != 'pending_human_approval' or not campaign.get('campaign_id'):
            raise ValueError('Only complete pending campaigns can be persisted')
        body = json.dumps(campaign, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
        with self._db() as db:
            db.execute('INSERT INTO campaigns VALUES(?,?,?,?,?)',
                       (campaign['campaign_id'], owner_id, body, campaign['status'], time.time()))
        return campaign['campaign_id']

    def get_campaign(self, principal: AuthenticatedPrincipal, campaign_id: str):
        owner_id = self._principal(principal)
        with self._db() as db:
            row = db.execute('SELECT body_json FROM campaigns WHERE campaign_id=? AND owner_id=?',
                             (campaign_id, owner_id)).fetchone()
        return json.loads(row['body_json']) if row else None

    def list_campaigns(self, principal: AuthenticatedPrincipal, *, limit: int = 50, offset: int = 0):
        owner_id = self._principal(principal)
        if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or offset < 0:
            raise ValueError('Invalid campaign history page')
        with self._db() as db:
            rows = db.execute('SELECT body_json FROM campaigns WHERE owner_id=? ORDER BY created_at DESC LIMIT ? OFFSET ?',
                              (owner_id, limit, offset)).fetchall()
        return [json.loads(row['body_json']) for row in rows]

    def campaign_count(self, principal: AuthenticatedPrincipal):
        owner_id = self._principal(principal)
        with self._db() as db:
            return db.execute('SELECT count(*) FROM campaigns WHERE owner_id=?', (owner_id,)).fetchone()[0]

    def decide_campaign(self, principal: AuthenticatedPrincipal, campaign_id: str, approve: bool):
        owner_id = self._principal(principal)
        if type(approve) is not bool:
            raise ValueError('Approval must be boolean')
        status = 'approved' if approve else 'rejected'
        with self._db() as db:
            row = db.execute('SELECT body_json,status FROM campaigns WHERE campaign_id=? AND owner_id=?',
                             (campaign_id, owner_id)).fetchone()
            if not row:
                return None
            if row['status'] != 'pending_human_approval':
                raise ValueError('Campaign is not pending review')
            body = json.loads(row['body_json'])
            if body.get('generation_state') not in (None, 'complete'):
                raise ValueError('Campaign generation is not complete')
            body['status'] = status
            body['reviewed_at'] = time.time()
            changed = db.execute('UPDATE campaigns SET status=?,body_json=? WHERE campaign_id=? AND owner_id=? AND status=?',
                                 (status, json.dumps(body, sort_keys=True, separators=(',', ':')), campaign_id, owner_id,
                                  'pending_human_approval')).rowcount
            if changed != 1:
                raise ValueError('Campaign decision raced with another request')
            db.execute('INSERT INTO approval_history(campaign_id,owner_id,actor_id,previous_status,new_status,decided_at) VALUES(?,?,?,?,?,?)',
                       (campaign_id, owner_id, owner_id, 'pending_human_approval', status, body['reviewed_at']))
        return body

    @staticmethod
    def _review_event(body, review_id):
        for entry in reversed(body.get('logs') or []):
            if isinstance(entry, dict) and entry.get('review_id') == review_id:
                return entry
        return None

    def begin_quality_review(self, principal: AuthenticatedPrincipal, campaign_id: str, review_id: str):
        """Persist a review reservation before inference; owner and approval state stay unchanged."""
        owner_id = self._principal(principal)
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT body_json,status FROM campaigns WHERE campaign_id=? AND owner_id=?',
                             (campaign_id, owner_id)).fetchone()
            if not row:
                return None
            body = json.loads(row['body_json'])
            if row['status'] != 'pending_human_approval' or body.get('generation_state') not in (None, 'complete'):
                raise ValueError('Campaign is not awaiting human review')
            same_request = [entry for entry in body.get('logs') or []
                            if isinstance(entry, dict) and entry.get('review_id') == review_id]
            if same_request:
                latest_request_event = same_request[-1]
                if latest_request_event.get('kind') in ('quality_review_completed', 'quality_review_failed'):
                    body['quality_review'] = {key: latest_request_event[key] for key in
                        ('status', 'review_id', 'provider', 'model', 'sdk_version', 'feedback',
                         'query_invocations', 'tool_invocations', 'error_category', 'timestamp')
                        if key in latest_request_event}
                return {'campaign': body, 'started': False}
            prior = next((entry for entry in reversed(body.get('logs') or [])
                          if isinstance(entry, dict) and str(entry.get('kind', '')).startswith('quality_review_')),
                         None)
            if prior and prior.get('kind') == 'quality_review_started':
                raise ValueError('A prior AdaL review has no recorded outcome')
            if body.get('logs') is None:
                body['logs'] = []
            event = {'kind': 'quality_review_started', 'review_id': review_id,
                     'sender': 'AdaL Copy Quality Reviewer', 'recipient': 'human reviewer',
                     'timestamp': datetime.now(timezone.utc).isoformat()}
            body['logs'].append(event)
            body['quality_review'] = {'status': 'in_progress', 'review_id': review_id,
                                      'timestamp': event['timestamp']}
            changed = db.execute('UPDATE campaigns SET body_json=? WHERE campaign_id=? AND owner_id=? '
                                 "AND status='pending_human_approval'",
                                 (json.dumps(body, sort_keys=True, separators=(',', ':'), ensure_ascii=False),
                                  campaign_id, owner_id)).rowcount
            if changed != 1:
                raise ValueError('Campaign review state changed concurrently')
        return {'campaign': body, 'started': True}

    def finish_quality_review(self, principal: AuthenticatedPrincipal, campaign_id: str,
                              review_id: str, outcome: dict[str, Any]):
        """Append reviewer outcome without approving or changing campaign content."""
        owner_id = self._principal(principal)
        if not isinstance(outcome, dict) or outcome.get('status') not in ('completed', 'failed'):
            raise ValueError('AdaL review outcome is invalid')
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT body_json FROM campaigns WHERE campaign_id=? AND owner_id=?',
                             (campaign_id, owner_id)).fetchone()
            if not row:
                return None
            body = json.loads(row['body_json'])
            prior = self._review_event(body, review_id)
            if not prior or prior.get('kind') != 'quality_review_started':
                raise ValueError('AdaL review reservation was not found')
            timestamp = datetime.now(timezone.utc).isoformat()
            if outcome['status'] == 'completed':
                feedback = outcome.get('feedback')
                if (not isinstance(feedback, str) or not feedback.strip() or len(feedback) > 4000
                        or outcome.get('query_invocations') != 1 or outcome.get('tool_invocations') != 0):
                    raise ValueError('AdaL review feedback is invalid')
                review = {'status': 'completed', 'review_id': review_id, 'provider': 'adal_sdk',
                          'model': outcome.get('model'), 'sdk_version': outcome.get('sdk_version'),
                          'feedback': feedback, 'query_invocations': 1, 'tool_invocations': 0,
                          'timestamp': timestamp}
                event = {'kind': 'quality_review_completed', **review,
                         'sender': 'AdaL Copy Quality Reviewer', 'recipient': 'human reviewer'}
                body['quality_review'] = review
            else:
                category = outcome.get('error_category')
                if category not in ('authentication', 'configuration', 'runtime_unavailable', 'timeout',
                                    'provider_failed', 'malformed_response', 'tool_invocation',
                                    'execution_failed', 'persistence_failed'):
                    category = 'execution_failed'
                review = {'status': 'failed', 'review_id': review_id, 'error_category': category,
                          'timestamp': timestamp}
                event = {'kind': 'quality_review_failed', **review,
                         'sender': 'AdaL Copy Quality Reviewer', 'recipient': 'human reviewer'}
                body['quality_review'] = review
            body.setdefault('logs', []).append(event)
            db.execute('UPDATE campaigns SET body_json=? WHERE campaign_id=? AND owner_id=?',
                       (json.dumps(body, sort_keys=True, separators=(',', ':'), ensure_ascii=False),
                        campaign_id, owner_id))
        return body

    def approval_history(self, principal: AuthenticatedPrincipal, campaign_id: str):
        owner_id = self._principal(principal)
        with self._db() as db:
            rows = db.execute('SELECT owner_id,actor_id,previous_status,new_status,decided_at FROM approval_history WHERE campaign_id=? AND owner_id=? ORDER BY id',
                              (campaign_id, owner_id)).fetchall()
        return [dict(row) for row in rows]

    def record_artifact(self, principal: AuthenticatedPrincipal, *, artifact_id: str, campaign_id: str,
                        storage_path: str, media_type: str, byte_length: int, sha256: str):
        owner_id = self._principal(principal)
        suffix_by_type = {'image/svg+xml': '.svg', 'image/png': '.png', 'application/zip': '.zip'}
        if media_type not in suffix_by_type:
            raise ValueError('Unsupported artifact media type')
        if type(byte_length) is not int or not 1 <= byte_length <= 10 * 1024 * 1024:
            raise ValueError('Artifact size exceeds the private storage limit')
        if (not isinstance(sha256, str) or len(sha256) != 64
                or any(ch not in '0123456789abcdef' for ch in sha256)):
            raise ValueError('Artifact SHA-256 must be lowercase hexadecimal')
        expected_path = f'{owner_id}/{campaign_id}/{artifact_id}{suffix_by_type[media_type]}'
        if storage_path != expected_path:
            raise ValueError('Artifact path must be owner and campaign scoped')
        with self._db() as db:
            if not db.execute('SELECT 1 FROM campaigns WHERE campaign_id=? AND owner_id=?',
                              (campaign_id, owner_id)).fetchone():
                raise PermissionError('Campaign owner authorization failed')
            db.execute('INSERT INTO campaign_artifacts VALUES(?,?,?,?,?,?,?,?)',
                       (artifact_id, campaign_id, owner_id, storage_path, media_type,
                        byte_length, sha256, time.time()))

    def get_artifact(self, principal: AuthenticatedPrincipal, artifact_id: str):
        owner_id = self._principal(principal)
        with self._db() as db:
            row = db.execute('''SELECT artifact_id,campaign_id,storage_path,media_type,byte_length,sha256,created_at
                FROM campaign_artifacts WHERE artifact_id=? AND owner_id=?''',
                (artifact_id, owner_id)).fetchone()
        return dict(row) if row else None

    def prepare_live_attempt(self, principal: AuthenticatedPrincipal, *, campaign_id: str,
                             campaign_draft: dict[str, Any], authorization_id: str,
                             idempotency_key: str, request_hash: str, expires_at: float):
        """Atomically persist the draft, bounded authorization and first run record."""
        owner_id = self._principal(principal)
        now = time.time()
        if not now < expires_at <= now + 900:
            raise ValueError('Execution authorization must expire within 15 minutes')
        if len(request_hash) != 64 or any(ch not in '0123456789abcdef' for ch in request_hash):
            raise ValueError('A lowercase SHA-256 request hash is required')
        if campaign_draft.get('campaign_id') != campaign_id or campaign_draft.get('generation_state') != 'in_progress':
            raise ValueError('Invalid live campaign draft')
        draft_json = json.dumps(campaign_draft, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
        with self._db() as db:
            # Acquire the writer reservation before the idempotency and pending
            # checks. SQLite's IMMEDIATE isolation mode begins on first write;
            # without an explicit begin, concurrent readers can both pass the
            # checks before either one persists its attempt.
            db.execute('BEGIN IMMEDIATE')
            existing = db.execute('''SELECT a.authorization_id,a.campaign_id,a.request_hash,r.status
                FROM execution_authorizations a JOIN execution_requests r USING(authorization_id)
                WHERE a.owner_id=? AND a.idempotency_key=?''', (owner_id, idempotency_key)).fetchone()
            if existing:
                if existing['request_hash'] != request_hash:
                    raise ValueError('Idempotency key conflicts with another campaign request')
                campaign_row = db.execute('SELECT body_json FROM campaigns WHERE campaign_id=? AND owner_id=?',
                                           (existing['campaign_id'], owner_id)).fetchone()
                return {'created': False, 'campaign': json.loads(campaign_row['body_json']),
                        'authorization_id': existing['authorization_id'], 'status': existing['status']}
            pending = db.execute("SELECT 1 FROM execution_requests WHERE owner_id=? AND status IN ('pending','result_read_uncertain') LIMIT 1",
                                 (owner_id,)).fetchone()
            if pending:
                raise ValueError('An earlier live attempt requires reconciliation before a new attempt')
            db.execute('INSERT INTO campaigns VALUES(?,?,?,?,?)',
                       (campaign_id, owner_id, draft_json, 'pending_human_approval', now))
            db.execute('''INSERT INTO execution_authorizations
                VALUES(?,?,?,?,?,2,8,0,?)''',
                (authorization_id, owner_id, campaign_id, idempotency_key, request_hash, expires_at))
            db.execute('''INSERT INTO execution_requests
                (authorization_id,owner_id,campaign_id,idempotency_key,request_hash,status,
                 lyzr_limit,band_limit,revision_limit,created_at)
                VALUES(?,?,?,?,?,'pending',2,8,0,?)''',
                (authorization_id, owner_id, campaign_id, idempotency_key, request_hash, now))
        return {'created': True, 'campaign': campaign_draft,
                'authorization_id': authorization_id, 'status': 'pending'}

    def get_campaign_for_idempotency(self, principal: AuthenticatedPrincipal, idempotency_key: str):
        owner_id = self._principal(principal)
        with self._db() as db:
            row = db.execute('''SELECT a.campaign_id,a.request_hash,a.authorization_id,r.*,c.body_json
                FROM execution_authorizations a JOIN execution_requests r USING(authorization_id)
                JOIN campaigns c ON c.campaign_id=a.campaign_id AND c.owner_id=a.owner_id
                WHERE a.owner_id=? AND a.idempotency_key=?''', (owner_id, idempotency_key)).fetchone()
        return dict(row) if row else None

    def get_execution_by_authorization(self, principal: AuthenticatedPrincipal, authorization_id: str):
        owner_id = self._principal(principal)
        with self._db() as db:
            row = db.execute('SELECT * FROM execution_requests WHERE authorization_id=? AND owner_id=?',
                             (authorization_id, owner_id)).fetchone()
        return dict(row) if row else None

    def complete_live_campaign(self, principal: AuthenticatedPrincipal, campaign: dict[str, Any]):
        owner_id = self._principal(principal)
        campaign_id = campaign.get('campaign_id')
        if campaign.get('status') != 'pending_human_approval':
            raise ValueError('Only completed pending campaigns can be saved')
        saved = dict(campaign, generation_state='complete')
        with self._db() as db:
            changed = db.execute('''UPDATE campaigns SET body_json=? WHERE campaign_id=? AND owner_id=?
                AND status='pending_human_approval' AND json_extract(body_json,'$.generation_state')='in_progress' ''',
                (json.dumps(saved, sort_keys=True, separators=(',', ':'), ensure_ascii=False), campaign_id, owner_id)).rowcount
            if changed != 1:
                raise ValueError('Live campaign draft not found or no longer writable')
        return saved

    def fail_live_campaign(self, principal: AuthenticatedPrincipal, campaign_id: str, *, error_type: str):
        owner_id = self._principal(principal)
        with self._db() as db:
            row = db.execute('SELECT body_json FROM campaigns WHERE campaign_id=? AND owner_id=?',
                             (campaign_id, owner_id)).fetchone()
            if not row:
                return
            body = json.loads(row['body_json'])
            body['generation_state'] = 'failed'
            body['error_type'] = ''.join(ch for ch in str(error_type) if ch.isalnum() or ch in '._-')[:80]
            db.execute('UPDATE campaigns SET body_json=? WHERE campaign_id=? AND owner_id=?',
                       (json.dumps(body, sort_keys=True, separators=(',', ':')), campaign_id, owner_id))

    def authorize_execution(self, principal: AuthenticatedPrincipal, *, authorization_id: str,
                            campaign_id: str, idempotency_key: str, request_hash: str,
                            lyzr_limit: int, band_limit: int, expires_at: float):
        owner_id = self._principal(principal)
        if type(lyzr_limit) is not int or not 0 <= lyzr_limit <= 2:
            raise ValueError('Lyzr execution limit must be between 0 and 2')
        if type(band_limit) is not int or not 0 <= band_limit <= 8:
            raise ValueError('BAND execution limit must be between 0 and 8')
        if not isinstance(request_hash, str) or len(request_hash) != 64:
            raise ValueError('A SHA-256 request hash is required')
        now = time.time()
        if not now < expires_at <= now + 900:
            raise ValueError('Execution authorization must expire within 15 minutes')
        with self._db() as db:
            if not db.execute('SELECT 1 FROM campaigns WHERE campaign_id=? AND owner_id=?',
                              (campaign_id, owner_id)).fetchone():
                raise PermissionError('Campaign owner authorization failed')
            db.execute('INSERT INTO execution_authorizations VALUES(?,?,?,?,?,?,?,?,?)',
                       (authorization_id, owner_id, campaign_id, idempotency_key, request_hash,
                        lyzr_limit, band_limit, 0, expires_at))

    def begin_execution(self, principal: AuthenticatedPrincipal, *, authorization_id: str,
                        idempotency_key: str, request_hash: str):
        owner_id = self._principal(principal)
        now = time.time()
        with self._db() as db:
            auth = db.execute('SELECT * FROM execution_authorizations WHERE authorization_id=? AND owner_id=?',
                              (authorization_id, owner_id)).fetchone()
            if not auth or auth['expires_at'] <= now or auth['idempotency_key'] != idempotency_key or auth['request_hash'] != request_hash:
                raise PermissionError('Execution authorization is missing, expired or mismatched')
            created = True
            try:
                db.execute('''INSERT INTO execution_requests
                    (authorization_id,owner_id,campaign_id,idempotency_key,request_hash,status,lyzr_limit,band_limit,revision_limit,created_at)
                    VALUES(?,?,?,?,?,'pending',?,?,0,?)''',
                    (authorization_id, owner_id, auth['campaign_id'], idempotency_key, request_hash,
                     auth['lyzr_limit'], auth['band_limit'], now))
            except sqlite3.IntegrityError:
                created = False
                row = db.execute('SELECT request_hash,authorization_id FROM execution_requests WHERE idempotency_key=?',
                                 (idempotency_key,)).fetchone()
                if not row or row['request_hash'] != request_hash or row['authorization_id'] != authorization_id:
                    raise ValueError('Idempotency key conflicts with another request') from None
        with self._db() as db:
            result = dict(db.execute('SELECT * FROM execution_requests WHERE authorization_id=? AND owner_id=?',
                                     (authorization_id, owner_id)).fetchone())
            result['created'] = created
            return result

    def consume_budget(self, principal: AuthenticatedPrincipal, authorization_id: str, *, lyzr: int = 0, band: int = 0):
        owner_id = self._principal(principal)
        if type(lyzr) is not int or type(band) is not int or lyzr < 0 or band < 0 or lyzr + band == 0:
            raise ValueError('Positive integer operation usage required')
        with self._db() as db:
            changed = db.execute('''UPDATE execution_requests SET lyzr_used=lyzr_used+?,band_used=band_used+?
                WHERE authorization_id=? AND owner_id=? AND status='pending'
                  AND lyzr_used+?<=lyzr_limit AND band_used+?<=band_limit''',
                (lyzr, band, authorization_id, owner_id, lyzr, band)).rowcount
            if changed != 1:
                raise ValueError('Execution budget exhausted or request is not pending')

    def finish_execution(self, principal: AuthenticatedPrincipal, authorization_id: str, *, status: str):
        owner_id = self._principal(principal)
        if status not in ('result_read_uncertain', 'succeeded', 'failed'):
            raise ValueError('Unsupported execution result state')
        completed = time.time() if status in ('succeeded', 'failed') else None
        with self._db() as db:
            changed = db.execute("UPDATE execution_requests SET status=?,completed_at=? WHERE authorization_id=? AND owner_id=? AND status IN ('pending','result_read_uncertain')",
                                 (status, completed, authorization_id, owner_id)).rowcount
            if changed != 1:
                raise ValueError('Execution request not found or transition rejected')


class AuthenticatedCampaignWorkflow:
    """Runs provider supplied workflows only after caller verification upstream."""

    def __init__(self, repository: CampaignRepository, execution_factory, communication_factory):
        self.repository = repository
        self.execution_factory = execution_factory
        self.communication_factory = communication_factory

    def create(self, principal: AuthenticatedPrincipal, brief, *, max_revisions: int = 2):
        from .workflow import run_campaign

        self.repository._principal(principal)
        result = run_campaign(brief, self.execution_factory(), self.communication_factory(), max_revisions)
        if result.get('status') != 'pending_human_approval':
            raise RuntimeError('Campaign workflow did not produce a reviewable campaign')
        self.repository.create_campaign(principal, result)
        return result

    def get(self, principal: AuthenticatedPrincipal, campaign_id: str):
        return self.repository.get_campaign(principal, campaign_id)

    def decide(self, principal: AuthenticatedPrincipal, campaign_id: str, approve: bool):
        return self.repository.decide_campaign(principal, campaign_id, approve)

