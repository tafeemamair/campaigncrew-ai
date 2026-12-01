create schema private;
revoke all on schema private from public, anon, authenticated;
grant usage on schema public to authenticated, service_role;

-- Deferred optional ACL review: leave public.rls_auto_enable() and ensure_rls
-- unchanged. No direct-invocation privilege correction is included until it
-- can be independently validated and separately approved.

create table public.campaigns (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references auth.users(id) on delete cascade,
  mode text not null check (mode in ('demo', 'live')),
  status text not null default 'pending_human_approval'
    check (status in ('pending_human_approval', 'approved', 'rejected')),
  brief jsonb not null check (jsonb_typeof(brief) = 'object' and pg_column_size(brief) <= 65536),
  visual_concept jsonb check (visual_concept is null or
    (jsonb_typeof(visual_concept) = 'object' and pg_column_size(visual_concept) <= 131072)),
  copy_content jsonb check (copy_content is null or
    (jsonb_typeof(copy_content) = 'object' and pg_column_size(copy_content) <= 131072)),
  content_calendar jsonb check (content_calendar is null or
    (jsonb_typeof(content_calendar) = 'array' and pg_column_size(content_calendar) <= 131072)),
  canonical_evidence_sha256 text check (
    canonical_evidence_sha256 is null or canonical_evidence_sha256 ~ '^[0-9a-f]{64}$'
  ),
  created_at timestamptz not null default now(),
  unique (id, owner_id)
);

create table public.agent_messages (
  id uuid primary key default gen_random_uuid(),
  campaign_id uuid not null,
  owner_id uuid not null references auth.users(id) on delete cascade,
  sequence bigint not null check (sequence > 0),
  sender text not null check (length(sender) between 1 and 80),
  recipient text not null check (length(recipient) between 1 and 80),
  message_type text not null check (length(message_type) between 1 and 80),
  payload jsonb not null check (jsonb_typeof(payload) = 'object' and pg_column_size(payload) <= 65536),
  created_at timestamptz not null default now(),
  foreign key (campaign_id, owner_id) references public.campaigns(id, owner_id) on delete cascade,
  unique (campaign_id, sequence)
);

create table public.campaign_artifacts (
  id uuid primary key default gen_random_uuid(),
  campaign_id uuid not null,
  owner_id uuid not null references auth.users(id) on delete cascade,
  storage_path text not null unique,
  media_type text not null check (media_type in ('image/svg+xml', 'image/png', 'application/zip')),
  byte_length bigint not null check (byte_length between 1 and 10485760),
  sha256 text not null check (sha256 ~ '^[0-9a-f]{64}$'),
  created_at timestamptz not null default now(),
  foreign key (campaign_id, owner_id) references public.campaigns(id, owner_id) on delete cascade,
  check (storage_path ~ ('^' || owner_id::text || '/' || campaign_id::text || '/' || id::text || '[.](svg|png|zip)$'))
);

create table public.campaign_approval_history (
  id uuid primary key default gen_random_uuid(),
  campaign_id uuid not null,
  owner_id uuid not null references auth.users(id) on delete restrict,
  actor_id uuid not null references auth.users(id) on delete restrict,
  previous_status text not null check (previous_status = 'pending_human_approval'),
  new_status text not null check (new_status in ('approved', 'rejected')),
  reason text check (reason is null or length(reason) <= 2000),
  decided_at timestamptz not null default now(),
  foreign key (campaign_id, owner_id) references public.campaigns(id, owner_id) on delete restrict
);

create table public.execution_authorizations (
  id uuid primary key default gen_random_uuid(),
  campaign_id uuid not null,
  owner_id uuid not null references auth.users(id) on delete cascade,
  idempotency_key uuid not null,
  brief_sha256 text not null check (brief_sha256 ~ '^[0-9a-f]{64}$'),
  lyzr_call_limit smallint not null check (lyzr_call_limit between 0 and 2),
  band_request_limit smallint not null check (band_request_limit between 0 and 8),
  revision_limit smallint not null default 0 check (revision_limit = 0),
  authorized_at timestamptz not null default now(),
  expires_at timestamptz not null check (expires_at > authorized_at and expires_at <= authorized_at + interval '15 minutes'),
  foreign key (campaign_id, owner_id) references public.campaigns(id, owner_id) on delete cascade,
  unique (owner_id, idempotency_key),
  unique (id, campaign_id, owner_id, idempotency_key, lyzr_call_limit, band_request_limit, revision_limit)
);

create table public.execution_requests (
  id uuid primary key default gen_random_uuid(),
  authorization_id uuid not null,
  campaign_id uuid not null,
  owner_id uuid not null references auth.users(id) on delete cascade,
  idempotency_key uuid not null,
  lyzr_call_limit smallint not null check (lyzr_call_limit between 0 and 2),
  band_request_limit smallint not null check (band_request_limit between 0 and 8),
  revision_limit smallint not null check (revision_limit = 0),
  request_sha256 text not null check (request_sha256 ~ '^[0-9a-f]{64}$'),
  status text not null check (status in ('pending', 'result_read_uncertain', 'succeeded', 'failed')),
  lyzr_calls_used smallint not null default 0 check (lyzr_calls_used between 0 and lyzr_call_limit),
  band_requests_used smallint not null default 0 check (band_requests_used between 0 and band_request_limit),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  completed_at timestamptz,
  foreign key (authorization_id, campaign_id, owner_id, idempotency_key,
               lyzr_call_limit, band_request_limit, revision_limit)
    references public.execution_authorizations(id, campaign_id, owner_id, idempotency_key,
               lyzr_call_limit, band_request_limit, revision_limit),
  unique (owner_id, idempotency_key),
  unique (authorization_id),
  check ((status in ('succeeded', 'failed')) = (completed_at is not null))
);

create index agent_messages_owner_campaign_idx on public.agent_messages(owner_id, campaign_id, sequence);
create index campaign_artifacts_owner_campaign_idx on public.campaign_artifacts(owner_id, campaign_id);
create index approval_history_owner_campaign_idx on public.campaign_approval_history(owner_id, campaign_id, decided_at);
create index execution_authorizations_owner_campaign_idx on public.execution_authorizations(owner_id, campaign_id, expires_at);
create index execution_requests_owner_campaign_idx on public.execution_requests(owner_id, campaign_id, created_at);

-- Prevent mutation of idempotency identity and prevent an uncertain/terminal request
-- from being reset into a state that could issue a second external operation.
create function private.guard_execution_request()
returns trigger
language plpgsql
security invoker
set search_path = ''
as $function$
begin
  if (new.authorization_id, new.campaign_id, new.owner_id, new.idempotency_key,
      new.lyzr_call_limit, new.band_request_limit, new.revision_limit, new.request_sha256)
     is distinct from
     (old.authorization_id, old.campaign_id, old.owner_id, old.idempotency_key,
      old.lyzr_call_limit, old.band_request_limit, old.revision_limit, old.request_sha256) then
    raise exception 'execution request identity is immutable';
  end if;
  if old.lyzr_calls_used > new.lyzr_calls_used
     or old.band_requests_used > new.band_requests_used then
    raise exception 'execution usage counters cannot decrease';
  end if;
  if not (
    (old.status = 'pending' and new.status in ('pending', 'result_read_uncertain', 'succeeded', 'failed'))
    or (old.status = 'result_read_uncertain' and new.status in ('result_read_uncertain', 'succeeded', 'failed'))
  ) then
    raise exception 'invalid execution state transition';
  end if;
  return new;
end;
$function$;
revoke all on function private.guard_execution_request() from public, anon, authenticated;
create trigger guard_execution_request_update
  before update on public.execution_requests
  for each row execute function private.guard_execution_request();

alter table public.campaigns enable row level security;
alter table public.agent_messages enable row level security;
alter table public.campaign_artifacts enable row level security;
alter table public.campaign_approval_history enable row level security;
alter table public.execution_authorizations enable row level security;
alter table public.execution_requests enable row level security;

-- Explicit, minimal role privileges; RLS separately scopes user-visible rows.
revoke all on public.campaigns, public.agent_messages, public.campaign_artifacts,
  public.campaign_approval_history, public.execution_authorizations, public.execution_requests
  from public, anon, authenticated, service_role;
grant select on public.campaigns, public.agent_messages, public.campaign_artifacts,
  public.campaign_approval_history, public.execution_authorizations, public.execution_requests
  to authenticated;
grant update (status) on public.campaigns to authenticated;

-- service_role bypasses RLS. Trusted server routes must validate the caller JWT,
-- campaign authorization, and owner_id before using these narrow table grants.
-- Never put a service/secret key in browser code, logs, or client configuration.
grant select, insert on public.campaigns to service_role;
grant update (visual_concept, copy_content, content_calendar) on public.campaigns to service_role;
grant select, insert on public.agent_messages to service_role;
grant select, insert on public.campaign_artifacts to service_role;
grant select on public.campaign_approval_history to service_role;
grant select, insert on public.execution_authorizations to service_role;
grant select, insert on public.execution_requests to service_role;
grant update (status, lyzr_calls_used, band_requests_used, updated_at, completed_at)
  on public.execution_requests to service_role;
-- All application primary keys use gen_random_uuid(); this migration creates no
-- sequences, so no sequence grants are needed. Do not grant blanket sequence access.

create policy campaigns_owner_read on public.campaigns for select to authenticated
  using ((select auth.uid()) = owner_id);
create policy campaigns_owner_decide on public.campaigns for update to authenticated
  using ((select auth.uid()) = owner_id and status = 'pending_human_approval')
  with check ((select auth.uid()) = owner_id and status in ('approved', 'rejected'));

create policy messages_owner_read on public.agent_messages for select to authenticated
  using ((select auth.uid()) = owner_id);
create policy artifacts_owner_read on public.campaign_artifacts for select to authenticated
  using ((select auth.uid()) = owner_id);
create policy approval_history_owner_read on public.campaign_approval_history for select to authenticated
  using ((select auth.uid()) = owner_id);
create policy execution_authorizations_owner_read on public.execution_authorizations for select to authenticated
  using ((select auth.uid()) = owner_id);
create policy execution_requests_owner_read on public.execution_requests for select to authenticated
  using ((select auth.uid()) = owner_id);

-- Only a human-authenticated owner can transition a pending campaign. The trigger
-- creates the immutable audit row in the same transaction; clients cannot insert,
-- update, or delete approval history directly.
create function private.audit_campaign_decision()
returns trigger
language plpgsql
security definer
set search_path = ''
as $function$
begin
  if old.status is distinct from new.status then
    if old.status <> 'pending_human_approval'
       or new.status not in ('approved', 'rejected')
       or (select auth.uid()) is distinct from old.owner_id
       or new.owner_id is distinct from old.owner_id then
      raise exception 'invalid campaign decision';
    end if;
    insert into public.campaign_approval_history
      (campaign_id, owner_id, actor_id, previous_status, new_status)
    values (old.id, old.owner_id, (select auth.uid()), old.status, new.status);
  end if;
  return new;
end;
$function$;
revoke all on function private.audit_campaign_decision() from public, anon, authenticated;
create trigger campaign_decision_audit
  after update of status on public.campaigns
  for each row execute function private.audit_campaign_decision();

-- These invoker functions keep multi-row live-attempt creation atomic and
-- budget reservation race-safe. PostgREST exposes them only to the trusted
-- backend's service_role; caller identity and one-use authorization are still
-- verified by FastAPI before they are called.
create function public.prepare_live_attempt(
  p_campaign_id uuid,
  p_owner_id uuid,
  p_authorization_id uuid,
  p_idempotency_key uuid,
  p_request_sha256 text,
  p_expires_at timestamptz,
  p_brief jsonb
)
returns jsonb
language plpgsql
security invoker
set search_path = ''
as $function$
declare
  existing record;
begin
  if p_campaign_id is null or p_owner_id is null or p_authorization_id is null
     or p_idempotency_key is null or p_expires_at is null or p_brief is null
     or p_request_sha256 is null or p_request_sha256 !~ '^[0-9a-f]{64}$'
     or p_expires_at <= pg_catalog.now()
     or p_expires_at > pg_catalog.now() + interval '15 minutes'
     or pg_catalog.jsonb_typeof(p_brief) <> 'object' then
    raise exception 'invalid live attempt request';
  end if;

  -- Serialize owner-level pending-attempt checks. This prevents two distinct
  -- idempotency keys racing past the no-overlap check.
  perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(p_owner_id::text, 0));

  select a.id, a.campaign_id, a.brief_sha256, r.request_sha256, r.status
    into existing
    from public.execution_authorizations a
    join public.execution_requests r on r.authorization_id = a.id
   where a.owner_id = p_owner_id and a.idempotency_key = p_idempotency_key;
  if found then
    if existing.brief_sha256 <> p_request_sha256
       or existing.request_sha256 <> p_request_sha256 then
      raise exception 'idempotency key conflicts with a different request';
    end if;
    return pg_catalog.jsonb_build_object(
      'created', false, 'campaign_id', existing.campaign_id,
      'authorization_id', existing.id, 'status', existing.status);
  end if;

  if exists (
    select 1 from public.execution_requests r
     where r.owner_id = p_owner_id
       and r.status in ('pending', 'result_read_uncertain')
  ) then
    raise exception 'an earlier live attempt requires reconciliation';
  end if;

  insert into public.campaigns (id, owner_id, mode, status, brief)
  values (p_campaign_id, p_owner_id, 'live',
          'pending_human_approval', p_brief);
  insert into public.execution_authorizations
    (id, campaign_id, owner_id, idempotency_key, brief_sha256,
     lyzr_call_limit, band_request_limit, revision_limit, authorized_at, expires_at)
  values (p_authorization_id, p_campaign_id, p_owner_id, p_idempotency_key,
          p_request_sha256, 2, 8, 0, pg_catalog.now(), p_expires_at);
  insert into public.execution_requests
    (authorization_id, campaign_id, owner_id, idempotency_key, request_sha256,
     status, lyzr_calls_used, band_requests_used, lyzr_call_limit,
     band_request_limit, revision_limit, created_at, updated_at)
  values (p_authorization_id, p_campaign_id, p_owner_id, p_idempotency_key,
          p_request_sha256, 'pending', 0, 0, 2, 8, 0,
          pg_catalog.now(), pg_catalog.now());
  return pg_catalog.jsonb_build_object(
    'created', true, 'campaign_id', p_campaign_id,
    'authorization_id', p_authorization_id, 'status', 'pending');
end;
$function$;

create function public.reserve_execution_budget(
  p_authorization_id uuid,
  p_owner_id uuid,
  p_lyzr smallint,
  p_band smallint
)
returns jsonb
language plpgsql
security invoker
set search_path = ''
as $function$
declare
  reserved public.execution_requests;
begin
  if p_authorization_id is null or p_owner_id is null
     or p_lyzr is null or p_band is null
     or p_lyzr < 0 or p_band < 0 or p_lyzr + p_band < 1 then
    raise exception 'invalid budget increment';
  end if;
  update public.execution_requests r
     set lyzr_calls_used = r.lyzr_calls_used + p_lyzr,
         band_requests_used = r.band_requests_used + p_band,
         updated_at = pg_catalog.now()
   where r.authorization_id = p_authorization_id
     and r.owner_id = p_owner_id
     and r.status = 'pending'
     and exists (
       select 1 from public.execution_authorizations a
        where a.id = r.authorization_id and a.owner_id = r.owner_id
          and a.expires_at > pg_catalog.now()
          and r.lyzr_calls_used + p_lyzr <= a.lyzr_call_limit
          and r.band_requests_used + p_band <= a.band_request_limit
     )
  returning r.* into reserved;
  if not found then
    raise exception 'execution budget exhausted or authorization unavailable';
  end if;
  return pg_catalog.jsonb_build_object(
    'lyzr_calls_used', reserved.lyzr_calls_used,
    'band_requests_used', reserved.band_requests_used);
end;
$function$;

revoke all on function public.prepare_live_attempt(uuid, uuid, uuid, uuid, text, timestamptz, jsonb)
  from public, anon, authenticated;
revoke all on function public.reserve_execution_budget(uuid, uuid, smallint, smallint)
  from public, anon, authenticated;
grant execute on function public.prepare_live_attempt(uuid, uuid, uuid, uuid, text, timestamptz, jsonb)
  to service_role;
grant execute on function public.reserve_execution_budget(uuid, uuid, smallint, smallint)
  to service_role;

-- Ensure an existing ID collision fails loudly. Preflight must confirm no unrelated bucket/data.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('campaign-artifacts', 'campaign-artifacts', false, 10485760,
        array['image/svg+xml', 'image/png', 'application/zip']);

create policy campaign_artifacts_owner_download on storage.objects
  for select to authenticated
  using (
    bucket_id = 'campaign-artifacts'
    and (storage.foldername(name))[1] = (select auth.uid())::text
    and exists (
      select 1 from public.campaign_artifacts a
      where a.storage_path = storage.objects.name
        and a.owner_id = (select auth.uid())
    )
  );
-- No browser upload/update/delete policy: only the trusted server may write files,
-- after independently checking caller ownership and approved application path.