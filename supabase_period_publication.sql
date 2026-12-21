-- Run after supabase_production_upgrade.sql in the school's dedicated project.
-- Period publication and permission changes invalidate in-flight entry writes.
begin;

create or replace function public.nobles_put_document(p_key text, p_payload jsonb, p_expected bigint)
returns bigint language plpgsql security invoker set search_path = public, pg_temp as $$
declare
    result bigint;
    policy jsonb;
    policy_revision bigint;
    publication jsonb;
    publication_revision bigint;
    entry_data jsonb;
    publication_key text;
    expiry text;
begin
    if (p_key like 'score:%' or p_key like 'rating:%' or p_key like 'draft:%')
       and p_payload->>'kind' in ('scores', 'ratings', 'entry_draft') then
        select revision, payload into policy_revision, policy
        from public.nobles_sync_documents where key = 'governance' for share;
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
        if coalesce(p_payload->>'access_revision', '') !~ '^[0-9]+$'
           or (p_payload->>'access_revision')::bigint is distinct from policy_revision then
            raise exception 'School access changed; reload before editing';
        end if;
        entry_data := case when p_payload->>'kind' = 'entry_draft' then p_payload->'data' else p_payload end;
        if coalesce(entry_data->>'session', '') !~ '^[0-9]{4}/[0-9]{4}$'
           or coalesce(entry_data->>'term', '') not in ('First Term', 'Second Term', 'Third Term')
           or coalesce(entry_data->>'report_type', '') not in ('Term Report', 'Mid-term Report') then
            raise exception 'Invalid academic period';
        end if;
        publication_key := 'catalog_period:' || replace(entry_data->>'session', '/', '-') || '-' ||
            lower(replace(entry_data->>'term', ' ', '-')) || '-' || lower(replace(entry_data->>'report_type', ' ', '-'));
        select revision, payload into publication_revision, publication
        from public.nobles_sync_documents where key = publication_key for share;
        if publication->>'kind' is distinct from 'period_catalog'
           or coalesce(p_payload->>'publication_revision', '') !~ '^[0-9]+$'
           or (p_payload->>'publication_revision')::bigint is distinct from publication_revision then
            raise exception 'This period was removed or republished; reload before editing';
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

create or replace function public.nobles_sync_protocol()
returns integer language sql stable security invoker set search_path = public, pg_temp
as $$ select 3 $$;
revoke all on function public.nobles_sync_protocol() from public, anon, authenticated;
grant execute on function public.nobles_sync_protocol() to service_role;
commit;
