"""Authenticated, persistent FastAPI surface with fixture and gated live modes."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from dataclasses import asdict
from pathlib import Path
from typing import Callable
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt

from .adal_quality import AdaLQualityReviewer, AdaLReviewError, reviewer_gates_enabled
from .agents import FixtureExecution
from .auth import (AuthenticationConfigurationError, AuthenticationError,
                   SupabaseTokenVerifier)
from .campaign_service import CampaignService, export_campaign
from .models import Brief, now
from .persistence import (AuthenticatedCampaignWorkflow, AuthenticatedPrincipal,
                           CampaignRepository)
from .providers import LocalTestCommunication
from .rendering import PillowRenderer, SVGRenderer
from .sponsor_http import ProviderError
from .supabase_persistence import (SupabaseCampaignRepository, SupabaseDataApi,
                                  SupabasePersistenceError)
from .workflow import run_campaign


logger = logging.getLogger(__name__)
_AUTH_CONFIGURATION_CATEGORIES = {
    'Supabase Auth verification is not configured': 'issuer_missing',
    'Set CAMPAIGN_AUTH_ALGORITHM to the project signing algorithm': 'algorithm_missing',
    'Server-only HS256 signing secret is required': 'hs256_secret_missing',
    'Remove CAMPAIGN_AUTH_HS256_SECRET for asymmetric signing': 'hs256_secret_set_for_es256',
    'Supabase signing keys are unavailable': 'jwks_unavailable',
    'Supabase signing-key endpoint response is invalid': 'jwks_response_invalid',
    'Supabase signing-key set is invalid': 'jwks_key_set_invalid',
    'Configured JWKS JSON is invalid': 'static_jwks_invalid',
    'Configured JWKS must contain public keys only': 'static_jwks_not_public_only',
}


class StrictRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')


class CampaignRequest(StrictRequest):
    brand: str
    product: str
    objective: str
    audience: str
    tone: str
    colors: list[str]
    platforms: list[str]
    duration: StrictInt


class LiveCampaignRequest(CampaignRequest):
    confirm_live_generation: StrictBool


class ReviewRequest(StrictRequest):
    approve: StrictBool


class QualityReviewRequest(StrictRequest):
    confirm_adal_review: StrictBool


def authenticate_request(request: Request, authorization: str | None = Header(default=None)) -> AuthenticatedPrincipal:
    scheme, _, token = (authorization or '').partition(' ')
    if scheme.casefold() != 'bearer' or not token:
        raise HTTPException(401, 'Bearer access token required', headers={'WWW-Authenticate': 'Bearer'})
    try:
        verifier = getattr(request.app.state, 'auth_verifier', None)
        if verifier is None:
            verifier = SupabaseTokenVerifier.from_environment()
            request.app.state.auth_verifier = verifier
        verified = verifier.verify(token)
        # The verified user token is passed only to the persistence adapter for
        # RLS-scoped reads and owner decisions. The principal hides it from repr.
        return AuthenticatedPrincipal(verified.subject, verified.issuer, access_token=token)
    except AuthenticationConfigurationError as exc:
        category = getattr(exc, 'category', None) or _AUTH_CONFIGURATION_CATEGORIES.get(
            str(exc), 'other_verifier_configuration')
        upstream_status = getattr(exc, 'upstream_status', None)
        if isinstance(upstream_status, int) and not isinstance(upstream_status, bool):
            logger.error('Supabase Auth verifier unavailable; category=%s upstream_status=%d',
                         category, upstream_status)
        else:
            logger.error('Supabase Auth verifier unavailable; category=%s', category)
        raise HTTPException(503, 'Authentication verification is not configured') from None
    except AuthenticationError:
        raise HTTPException(401, 'Invalid or expired access token', headers={'WWW-Authenticate': 'Bearer'}) from None


def _brief(request: CampaignRequest) -> Brief:
    try:
        return Brief(**request.model_dump(exclude={'confirm_live_generation'}))
    except ValueError:
        raise HTTPException(422, 'Invalid campaign brief') from None


def _brief_hash(brief: Brief) -> str:
    from dataclasses import asdict
    encoded = json.dumps(asdict(brief), sort_keys=True, separators=(',', ':'), ensure_ascii=True)
    return hashlib.sha256(('campaigncrew-live-v1:' + encoded).encode()).hexdigest()


def create_app(*, repository: CampaignRepository | None = None,
               database_path: str | Path | None = None,
               live_provider_factory: Callable | None = None) -> FastAPI:
    app = FastAPI(title='CampaignCrew AI', version='0.2.0')
    app.state.repository = repository
    app.state.auth_verifier = None
    app.state.database_path = str(database_path or os.environ.get(
        'CAMPAIGN_DB_PATH', Path('artifacts') / 'campaigncrew.sqlite3'))
    app.state.live_provider_factory = live_provider_factory
    app.state.demo_service = CampaignService()
    app.state.quality_reviewer = None

    def repo() -> CampaignRepository:
        if app.state.repository is None:
            persistence_backend = os.environ.get('CAMPAIGN_PERSISTENCE_BACKEND', 'sqlite').strip().casefold()
            if persistence_backend == 'sqlite':
                app.state.repository = CampaignRepository(app.state.database_path)
            elif persistence_backend == 'supabase':
                from .supabase_persistence import SupabaseCampaignRepository
                app.state.repository = SupabaseCampaignRepository.from_environment()
            else:
                raise HTTPException(503, 'Campaign persistence backend is not configured')
        return app.state.repository

    def owned_campaign(principal: AuthenticatedPrincipal, campaign_id: str):
        campaign = repo().get_campaign(principal, campaign_id)
        if campaign is None:
            raise HTTPException(404, 'Campaign not found')
        return campaign

    def live_factory(evidence):
        if app.state.live_provider_factory is not None:
            return app.state.live_provider_factory(evidence)
        from .integrated_smoke import prepare
        return prepare(allow_live=True, evidence=evidence)

    def live_storage_ready():
        backend = os.environ.get('CAMPAIGN_PERSISTENCE_BACKEND', 'sqlite').strip().casefold()
        if backend != 'supabase':
            return False
        try:
            # Validate presence and endpoint shape without opening a network request.
            SupabaseDataApi.from_environment()
            return True
        except (TypeError, ValueError):
            return False

    def quality_reviewer():
        if app.state.quality_reviewer is None:
            app.state.quality_reviewer = AdaLQualityReviewer()
        return app.state.quality_reviewer

    @app.get('/health')
    def health():
        return {'status': 'ok', 'mode': 'local_fixture',
                'live_generation_enabled': (os.environ.get('CAMPAIGN_LIVE_ENABLED', '0') == '1'
                    and os.environ.get('CAMPAIGN_LIVE_GATES_ACCEPTED', '0') == '1'
                    and live_storage_ready())}

    @app.get('/api/live/status')
    def live_status(principal: AuthenticatedPrincipal = Depends(authenticate_request)):
        # Readiness only; credentials and provider configuration are never returned.
        enabled = (os.environ.get('CAMPAIGN_LIVE_ENABLED', '0') == '1'
                   and os.environ.get('CAMPAIGN_LIVE_GATES_ACCEPTED', '0') == '1'
                   and live_storage_ready())
        return {'enabled': enabled, 'limits': {'lyzr_calls': 2, 'band_requests': 8, 'revisions': 0}}

    @app.get('/api/quality-review/status')
    def quality_review_status(principal: AuthenticatedPrincipal = Depends(authenticate_request)):
        # Readiness returns no paths, tokens, account data or credential contents.
        return {'enabled': (reviewer_gates_enabled() and quality_reviewer().configured()),
                'max_queries_per_execution': 1,
                'retries': 0, 'model': 'chatgpt_web-gpt-6-sol',
                'human_approval_required': True}

    @app.post('/api/campaigns/{campaign_id}/quality-review')
    def review_campaign_quality(campaign_id: str, request: QualityReviewRequest,
                                idempotency_key: UUID = Header(alias='Idempotency-Key'),
                                principal: AuthenticatedPrincipal = Depends(authenticate_request)):
        if request.confirm_adal_review is not True:
            raise HTTPException(400, 'Explicit AdaL reviewer confirmation is required')
        reviewer = quality_reviewer()
        repository = repo()
        campaign = repository.get_campaign(principal, campaign_id)
        if campaign is None:
            raise HTTPException(404, 'Campaign not found')
        if (campaign.get('status') != 'pending_human_approval'
                or campaign.get('generation_state') not in (None, 'complete')):
            raise HTTPException(409, 'Campaign must remain pending human review')
        if not reviewer_gates_enabled() or not reviewer.configured():
            raise HTTPException(503, 'AdaL quality review is disabled or unavailable')
        review_id = str(idempotency_key)
        try:
            reserved = repository.begin_quality_review(principal, campaign_id, review_id)
        except PermissionError:
            raise HTTPException(404, 'Campaign not found') from None
        except ValueError:
            raise HTTPException(409, 'Campaign review is unavailable or already in progress') from None
        except SupabasePersistenceError as exc:
            logger.error('quality_review_reservation_failed resource=%s upstream_status=%s upstream_code=%s',
                         exc.resource or 'agent_messages', exc.upstream_status or 'unavailable',
                         exc.upstream_code or 'unavailable')
            raise HTTPException(503, 'AdaL review could not be safely reserved; no review query was sent') from None
        if reserved is None:
            raise HTTPException(404, 'Campaign not found')
        if reserved.get('started') is not True:
            saved = reserved.get('campaign')
            saved_review = saved.get('quality_review') if isinstance(saved, dict) else None
            if isinstance(saved_review, dict) and saved_review.get('status') in ('completed', 'failed'):
                return saved
            raise HTTPException(409, 'The matching AdaL review request is unresolved; it was not retried')
        try:
            result = reviewer.review(campaign)
        except AdaLReviewError as exc:
            outcome = {'status': 'failed', 'error_category': exc.category}
            try:
                repository.finish_quality_review(principal, campaign_id, review_id, outcome)
            except (ValueError, PermissionError, SupabasePersistenceError) as persist_exc:
                if isinstance(persist_exc, SupabasePersistenceError):
                    logger.error('quality_review_failure_record_failed resource=%s upstream_status=%s upstream_code=%s',
                                 persist_exc.resource or 'agent_messages', persist_exc.upstream_status or 'unavailable',
                                 persist_exc.upstream_code or 'unavailable')
                raise HTTPException(503, 'AdaL review did not complete and its failure record could not be confirmed') from None
            raise HTTPException(503, f'AdaL review did not complete ({exc.category}); campaign content and approval are unchanged') from None
        except Exception:
            # Do not expose subprocess output, prompt text, credentials or raw exception data.
            logger.error('quality_review_execution_failed category=unexpected')
            outcome = {'status': 'failed', 'error_category': 'execution_failed'}
            try:
                repository.finish_quality_review(principal, campaign_id, review_id, outcome)
            except Exception:
                raise HTTPException(503, 'AdaL review failed; no successful review result was recorded') from None
            raise HTTPException(503, 'AdaL review failed; campaign content and approval are unchanged') from None
        try:
            completed = repository.finish_quality_review(principal, campaign_id, review_id, result)
        except (ValueError, PermissionError, SupabasePersistenceError) as exc:
            if isinstance(exc, SupabasePersistenceError):
                logger.error('quality_review_result_persistence_failed resource=%s upstream_status=%s upstream_code=%s',
                             exc.resource or 'agent_messages', exc.upstream_status or 'unavailable',
                             exc.upstream_code or 'unavailable')
            raise HTTPException(503, 'AdaL returned feedback, but persistence was not confirmed; review is not marked complete') from None
        if completed is None:
            raise HTTPException(503, 'AdaL returned feedback, but the campaign record is unavailable')
        return completed

    @app.post('/api/demo/campaigns', status_code=201)
    def create_demo_campaign(request: CampaignRequest):
        """Stateless deterministic fixture response; never enters private history."""
        try:
            return run_campaign(_brief(request), FixtureExecution(), LocalTestCommunication())
        except ValueError:
            raise HTTPException(422, 'Invalid campaign brief') from None

    @app.post('/api/campaigns', status_code=201)
    def create_campaign(request: CampaignRequest, principal: AuthenticatedPrincipal = Depends(authenticate_request)):
        try:
            return AuthenticatedCampaignWorkflow(repo(), FixtureExecution, LocalTestCommunication).create(
                principal, _brief(request))
        except ValueError:
            raise HTTPException(422, 'Invalid campaign brief') from None
        except SupabasePersistenceError as exc:
            logger.error('campaign_persistence_failed resource=%s upstream_status=%s upstream_code=%s',
                         exc.resource or 'unknown', exc.upstream_status or 'unavailable',
                         exc.upstream_code or 'unavailable')
            raise HTTPException(500, 'Campaign persistence failed') from None

    @app.get('/api/campaigns')
    def campaign_history(principal: AuthenticatedPrincipal = Depends(authenticate_request),
                         limit: int = Query(default=50, ge=1, le=100),
                         offset: int = Query(default=0, ge=0)):
        return {'items': repo().list_campaigns(principal, limit=limit, offset=offset),
                'total': repo().campaign_count(principal), 'limit': limit, 'offset': offset}

    @app.get('/api/campaigns/{campaign_id}')
    def get_campaign(campaign_id: str, principal: AuthenticatedPrincipal = Depends(authenticate_request)):
        return owned_campaign(principal, campaign_id)

    @app.get('/api/campaigns/{campaign_id}/logs')
    def get_logs(campaign_id: str, principal: AuthenticatedPrincipal = Depends(authenticate_request)):
        return owned_campaign(principal, campaign_id).get('logs', [])

    @app.get('/api/campaigns/{campaign_id}/approvals')
    def get_approval_history(campaign_id: str, principal: AuthenticatedPrincipal = Depends(authenticate_request)):
        owned_campaign(principal, campaign_id)
        return repo().approval_history(principal, campaign_id)

    @app.get('/api/campaigns/{campaign_id}/graphic-preview')
    def preview_campaign_graphic(campaign_id: str, template: str = 'auto',
                                 principal: AuthenticatedPrincipal = Depends(authenticate_request)):
        if template not in ('auto', *SVGRenderer.templates):
            raise HTTPException(422, 'Unsupported creative template')
        campaign = owned_campaign(principal, campaign_id)
        if campaign.get('generation_state') not in (None, 'complete'):
            raise HTTPException(409, 'Campaign generation is not complete')
        try:
            graphic = SVGRenderer().render(campaign['visual_concept'], campaign['copy'],
                                           None if template == 'auto' else template)
        except (KeyError, ValueError):
            raise HTTPException(409, 'Campaign creative is not ready') from None
        resolved = template
        if resolved == 'auto':
            layout = campaign['visual_concept']['layout'].lower()
            resolved = next((name for name in SVGRenderer.templates if name in layout), None)
            if resolved is None:
                resolved = 'analytics' if any(term in layout for term in ('dashboard', 'split', 'analytic')) else 'editorial'
        digest = hashlib.sha256(graphic).hexdigest()
        headers = {
            'X-Content-Type-Options': 'nosniff',
            'X-CampaignCrew-Template': resolved,
            'Cache-Control': 'no-store, no-cache, max-age=0, must-revalidate',
            'Vary': 'template',
            'ETag': f'"{digest}"',
        }
        return Response(graphic, media_type='image/svg+xml', headers=headers)

    @app.post('/api/campaigns/{campaign_id}/approve')
    def review_campaign(campaign_id: str, request: ReviewRequest,
                        principal: AuthenticatedPrincipal = Depends(authenticate_request)):
        try:
            result = AuthenticatedCampaignWorkflow(repo(), FixtureExecution, LocalTestCommunication).decide(
                principal, campaign_id, request.approve)
        except ValueError:
            raise HTTPException(409, 'Campaign is not ready for a decision') from None
        if result is None:
            raise HTTPException(404, 'Campaign not found')
        return result

    @app.get('/api/campaigns/{campaign_id}/export')
    def export_campaign_route(campaign_id: str, graphic: bool = False, format: str = 'png',
                              principal: AuthenticatedPrincipal = Depends(authenticate_request)):
        if format not in ('png', 'svg'):
            raise HTTPException(422, 'Unsupported graphic format')
        repository = repo()
        campaign = repository.get_campaign(principal, campaign_id)
        if campaign is None:
            raise HTTPException(404, 'Campaign not found')
        try:
            data = export_campaign(campaign,
                (SVGRenderer() if format == 'svg' else PillowRenderer()) if graphic else None)
        except ValueError:
            raise HTTPException(409, 'Human approval required before export') from None
        except ImportError:
            raise HTTPException(503, 'Renderer unavailable') from None
        headers = {'Content-Disposition': 'attachment; filename="campaign.zip"',
                   'Cache-Control': 'private, no-store'}
        if isinstance(repository, SupabaseCampaignRepository):
            try:
                artifact_id, data = repository.store_approved_export(principal, campaign_id, data)
            except ValueError:
                raise HTTPException(409, 'Human approval is required before export') from None
            except PermissionError:
                raise HTTPException(404, 'Campaign not found') from None
            except SupabasePersistenceError:
                raise HTTPException(503, 'Private campaign export storage is unavailable') from None
            headers['X-Campaign-Artifact-ID'] = artifact_id
        return Response(data, media_type='application/zip', headers=headers)

    @app.post('/api/live/campaigns', status_code=201)
    def create_live_campaign(request: LiveCampaignRequest,
                             idempotency_key: str | None = Header(default=None, alias='Idempotency-Key'),
                             principal: AuthenticatedPrincipal = Depends(authenticate_request)):
        if (os.environ.get('CAMPAIGN_LIVE_ENABLED', '0') != '1'
                or os.environ.get('CAMPAIGN_LIVE_GATES_ACCEPTED', '0') != '1'
                or not live_storage_ready()):
            raise HTTPException(503, 'Live generation is disabled')
        if request.confirm_live_generation is not True:
            raise HTTPException(400, 'Explicit live-generation confirmation is required')
        try:
            idempotency_key = str(UUID(idempotency_key or ''))
        except (ValueError, TypeError, AttributeError):
            raise HTTPException(400, 'A UUID Idempotency-Key header is required') from None

        brief = _brief(request)
        request_hash = _brief_hash(brief)
        campaign_id = str(uuid4())
        draft = {
            'campaign_id': campaign_id,
            'status': 'pending_human_approval',
            'generation_state': 'in_progress',
            'mode': 'lyzr_api+band_rest',
            'created_at': now(),
            'brief': asdict(brief),
            'execution_provider': 'lyzr_api',
            'communication_provider': 'band_rest',
            'revision_count': 0,
            'alignment_resolved': False,
            'strategy': {'objective': brief.objective, 'duration_days': brief.duration,
                         'audience': brief.audience},
        }
        try:
            repo_obj = repo()
            attempt = repo_obj.prepare_live_attempt(
                principal, campaign_id=campaign_id, campaign_draft=draft,
                authorization_id=str(uuid4()), idempotency_key=idempotency_key,
                request_hash=request_hash, expires_at=time.time() + 900)
        except HTTPException:
            raise
        except (ValueError, PermissionError):
            raise HTTPException(409, 'Live request authorization or idempotency conflict') from None
        except SupabasePersistenceError:
            raise HTTPException(503, 'Live execution state could not be safely persisted; provider calls were not started') from None
        if not attempt['created']:
            saved = repo_obj.get_campaign(principal, attempt['campaign']['campaign_id'])
            if attempt['status'] == 'succeeded' and saved and saved.get('generation_state') == 'complete':
                return saved
            raise HTTPException(409, 'This live request already exists; provider calls will not be repeated')

        authorization_id = attempt['authorization_id']
        def reserve_operation(event):
            if event.get('event') != 'request_started':
                return
            provider = event.get('provider')
            if provider == 'lyzr':
                repo_obj.consume_budget(principal, authorization_id, lyzr=1)
            elif provider == 'band':
                repo_obj.consume_budget(principal, authorization_id, band=1)
            else:
                raise ProviderError('Unrecognized live provider operation')

        lyzr = band = None
        try:
            lyzr, band = live_factory(reserve_operation)
            from .integrated_smoke import verify_pair
            verify_pair(lyzr, band)
            campaign = run_campaign(brief, lyzr, band, max_revisions=0,
                                    evidence=lambda event: None, campaign_id=campaign_id)
            if campaign.get('status') != 'pending_human_approval':
                raise ProviderError('Live campaign did not complete validation')
            if (getattr(lyzr, 'operation_count', None) != 2
                    or getattr(band, 'operation_count', None) != 8
                    or campaign.get('revision_count') != 0):
                raise ProviderError('Live execution did not match its persisted 2/8/0 limits')
            secrets = [getattr(lyzr, 'key', ''), getattr(lyzr, 'user_id', '')]
            secrets.extend(getattr(band, 'keys', {}).values())
            serialized = json.dumps(campaign, ensure_ascii=False)
            if any(secret and len(secret) >= 8 and secret in serialized for secret in secrets):
                raise ProviderError('Protected provider configuration appeared in generated data')
            saved = repo_obj.complete_live_campaign(principal, campaign)
            repo_obj.finish_execution(principal, authorization_id, status='succeeded')
            return saved
        except Exception as exc:
            try:
                state = repo_obj.get_execution_by_authorization(principal, authorization_id)
            except Exception:
                # If durable state cannot be read, conservatively block replay.
                state = None
            if state is None or state['lyzr_used'] > 0 or state['band_used'] > 0:
                outcome = 'result_read_uncertain'
            else:
                outcome = 'failed'
            try:
                repo_obj.fail_live_campaign(principal, campaign_id, error_type=type(exc).__name__)
                repo_obj.finish_execution(principal, authorization_id, status=outcome)
            except Exception:
                pass
            raise HTTPException(502, 'Live campaign failed; inspect saved owner history before any new request') from None

    return app


app = create_app()
