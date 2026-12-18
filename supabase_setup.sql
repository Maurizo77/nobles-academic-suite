-- Run once in the dedicated Nobles Supabase project's SQL editor.
create table if not exists public.nobles_sync_documents (
    key text primary key check (length(key) between 1 and 160),
    payload jsonb not null,
    revision bigint not null default 1 check (revision > 0),
    updated_at timestamptz not null default now()
);
alter table public.nobles_sync_documents enable row level security;
revoke all on public.nobles_sync_documents from public, anon, authenticated;
grant select, insert, update on public.nobles_sync_documents to service_role;

create or replace function public.nobles_put_document(p_key text, p_payload jsonb, p_expected bigint)
returns bigint language plpgsql security invoker set search_path = public, pg_temp as $$
declare result bigint;
begin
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
