-- Run once in the dedicated school's Supabase SQL Editor after supabase_setup.sql.
-- This upgrade does not change existing records.
create or replace function public.nobles_sync_protocol()
returns integer language sql stable security invoker set search_path = public, pg_temp
as $$ select 2 $$;
revoke all on function public.nobles_sync_protocol() from public, anon, authenticated;
grant execute on function public.nobles_sync_protocol() to service_role;

create or replace function public.nobles_put_document(p_key text, p_payload jsonb, p_expected bigint)
returns bigint language plpgsql security invoker set search_path = public, pg_temp as $$
declare
    result bigint;
    policy jsonb;
    expiry text;
begin
    -- Lock the policy while writing. Pausing the school waits for in-flight writes.
    if (p_key like 'score:%' or p_key like 'rating:%' or p_key like 'draft:%')
       and p_payload->>'kind' in ('scores', 'ratings', 'entry_draft') then
        select payload into policy from public.nobles_sync_documents
        where key = 'governance' for share;
        if policy is null or coalesce((policy->>'maintenance')::boolean, false) then
            raise exception 'Academic entry is paused or school setup is incomplete';
        end if;
        if coalesce(policy->'license'->>'status', '') not in ('pilot', 'active', 'trial') then
            raise exception 'School licence does not allow academic entry';
        end if;
        expiry := policy->'license'->>'valid_until';
        if coalesce(expiry, '') <> '' and expiry::date < current_date then
            raise exception 'School licence has expired';
        end if;
    end if;
    if p_expected = 0 then
        insert into public.nobles_sync_documents(key, payload) values (p_key, p_payload)
        on conflict (key) do nothing returning revision into result;
    elsif p_expected > 0 then
        update public.nobles_sync_documents
        set payload = p_payload, revision = revision + 1, updated_at = now()
        where key = p_key and revision = p_expected returning revision into result;
    end if;
    return result;
end;
$$;
revoke all on function public.nobles_put_document(text, jsonb, bigint) from public, anon, authenticated;
grant execute on function public.nobles_put_document(text, jsonb, bigint) to service_role;

-- Shared sign-in throttling across hosted app sessions. Buckets expire automatically.
create table if not exists public.nobles_login_buckets (
    account_hash text primary key,
    attempts integer not null,
    window_start timestamptz not null,
    touched_at timestamptz not null
);
create index if not exists nobles_login_buckets_touched on public.nobles_login_buckets(touched_at);
alter table public.nobles_login_buckets enable row level security;
revoke all on public.nobles_login_buckets from public, anon, authenticated;
grant select, insert, update, delete on public.nobles_login_buckets to service_role;

create or replace function public.nobles_login_guard(p_account_hash text, p_success boolean)
returns integer language plpgsql security invoker set search_path = public, pg_temp as $$
declare
    moment timestamptz := clock_timestamp();
    bucket public.nobles_login_buckets%rowtype;
begin
    if p_account_hash !~ '^[0-9a-f]{64}$' then
        raise exception 'Invalid account identifier';
    end if;
    perform pg_advisory_xact_lock(785134291);
    if p_success then
        delete from public.nobles_login_buckets where account_hash = p_account_hash;
        return 0;
    end if;
    delete from public.nobles_login_buckets where touched_at < moment - interval '10 minutes';
    insert into public.nobles_login_buckets values ('*', 0, moment, moment) on conflict do nothing;
    select * into bucket from public.nobles_login_buckets where account_hash = '*';
    if bucket.window_start <= moment - interval '1 minute' then
        update public.nobles_login_buckets set attempts = 0, window_start = moment where account_hash = '*';
        bucket.attempts := 0;
    end if;
    if bucket.attempts >= 600 then
        return greatest(1, ceil(extract(epoch from bucket.window_start + interval '1 minute' - moment))::integer);
    end if;
    update public.nobles_login_buckets set attempts = attempts + 1, touched_at = moment where account_hash = '*';
    insert into public.nobles_login_buckets values (p_account_hash, 0, moment, moment) on conflict do nothing;
    select * into bucket from public.nobles_login_buckets where account_hash = p_account_hash;
    if bucket.window_start <= moment - interval '5 minutes' then
        update public.nobles_login_buckets set attempts = 0, window_start = moment where account_hash = p_account_hash;
        bucket.attempts := 0;
    end if;
    if bucket.attempts >= 6 then
        return greatest(1, ceil(extract(epoch from bucket.window_start + interval '5 minutes' - moment))::integer);
    end if;
    update public.nobles_login_buckets set attempts = attempts + 1, touched_at = moment where account_hash = p_account_hash;
    return 0;
end;
$$;
revoke all on function public.nobles_login_guard(text, boolean) from public, anon, authenticated;
grant execute on function public.nobles_login_guard(text, boolean) to service_role;

-- Unsubmitted drafts expire after seven days of inactivity. Queued submissions
-- remain until the laptop has committed them, regardless of age.
create index if not exists nobles_draft_expiry on public.nobles_sync_documents(updated_at)
where payload->>'kind' = 'entry_draft';
create or replace function public.nobles_expire_drafts()
returns integer language plpgsql security invoker set search_path = public, pg_temp as $$
declare removed integer;
begin
    with expired as (
        select key from public.nobles_sync_documents
        where payload->>'kind' = 'entry_draft' and updated_at < now() - interval '7 days'
        order by updated_at limit 1000 for update skip locked
    )
    update public.nobles_sync_documents d
    set payload = '{"kind":"draft_expired"}'::jsonb, revision = d.revision + 1, updated_at = now()
    from expired where d.key = expired.key;
    get diagnostics removed = row_count;
    return removed;
end;
$$;
revoke all on function public.nobles_expire_drafts() from public, anon, authenticated;
grant execute on function public.nobles_expire_drafts() to service_role;
