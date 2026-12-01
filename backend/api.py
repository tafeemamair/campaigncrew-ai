"""Authenticated, persistent FastAPI surface with fixture and gated live modes."""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Callable
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt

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
from .workflow import run_campaign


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


def authenticate_request(request: Request, authorization: str | None = Header(default=None)) -> AuthenticatedPrincipal:
    scheme, _, token = (authorization or '').partition(' ')
    if scheme.casefold() != 'bearer' or not token:
        raise HTTPException(401, 'Bearer access token required', headers={'WWW-Authenticate': 'Bearer'})
    try:
        verifier = getattr(request.app.state, 'auth_verifier', None)
        if verifier is None:
            verifier = SupabaseTokenVerifier.from_environment()
            request.app.state.auth_verifier = verifier
        return verifier.verify(token)
    except AuthenticationConfigurationError:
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

    def repo() -> CampaignRepository:
        if app.state.repository is None:
            app.state.repository = CampaignRepository(app.state.database_path)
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

    @app.get('/health')
    def health():
        return {'status': 'ok', 'mode': 'local_fixture',
                'live_generation_enabled': os.environ.get('CAMPAIGN_LIVE_ENABLED', '0') == '1'}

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
        campaign = owned_campaign(principal, campaign_id)
        try:
            data = export_campaign(campaign,
                (SVGRenderer() if format == 'svg' else PillowRenderer()) if graphic else None)
        except ValueError:
            raise HTTPException(409, 'Human approval required before export') from None
        except ImportError:
            raise HTTPException(503, 'Renderer unavailable') from None
        return Response(data, media_type='application/zip',
                        headers={'Content-Disposition': 'attachment; filename="campaign.zip"',
                                 'Cache-Control': 'private, no-store'})

    @app.post('/api/live/campaigns', status_code=201)
    def create_live_campaign(request: LiveCampaignRequest,
                             idempotency_key: str | None = Header(default=None, alias='Idempotency-Key'),
                             principal: AuthenticatedPrincipal = Depends(authenticate_request)):
        if os.environ.get('CAMPAIGN_LIVE_ENABLED', '0') != '1':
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
            'brief': request.model_dump(exclude={'confirm_live_generation'}),
        }
        repo_obj = repo()
        try:
            attempt = repo_obj.prepare_live_attempt(
                principal, campaign_id=campaign_id, campaign_draft=draft,
                authorization_id=str(uuid4()), idempotency_key=idempotency_key,
                request_hash=request_hash, expires_at=time.time() + 900)
        except (ValueError, PermissionError):
            raise HTTPException(409, 'Live request authorization or idempotency conflict') from None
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
            state = repo_obj.get_execution_by_authorization(principal, authorization_id)
            if state and (state['lyzr_used'] > 0 or state['band_used'] > 0):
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
