-- DocuStruct schema: documents, their text chunks and pgvector embeddings.
create extension if not exists vector with schema extensions;

create table if not exists public.docustruct_documents (
  id          uuid primary key default gen_random_uuid(),
  owner       text not null,                     -- browser id, or 'public' for the sample
  filename    text not null,
  status      text not null default 'processing' check (status in ('processing', 'ready', 'failed')),
  error       text,
  page_count  int,
  extracted   jsonb,                             -- summary, entities, relationships, tables
  created_at  timestamptz not null default now()
);
create index if not exists docustruct_documents_owner_idx on public.docustruct_documents (owner, created_at desc);

create table if not exists public.docustruct_chunks (
  id           bigint generated always as identity primary key,
  document_id  uuid not null references public.docustruct_documents (id) on delete cascade,
  chunk_index  int not null,
  page_number  int not null,
  section      text not null,
  content      text not null,
  embedding    vector(768) not null
);
create index if not exists docustruct_chunks_doc_idx on public.docustruct_chunks (document_id, chunk_index);
create index if not exists docustruct_chunks_embedding_idx
  on public.docustruct_chunks using hnsw (embedding vector_cosine_ops);

-- Only the server (service role) may touch these tables.
alter table public.docustruct_documents enable row level security;
alter table public.docustruct_chunks enable row level security;

create or replace function public.match_docustruct_chunks(
  query_embedding vector(768), p_document_id uuid, match_count int default 5)
returns table (id bigint, chunk_index int, page_number int, section text, content text, similarity float)
language sql stable
set search_path = public, extensions
as $$
  select c.id, c.chunk_index, c.page_number, c.section, c.content,
         1 - (c.embedding <=> query_embedding) as similarity
  from public.docustruct_chunks c
  where c.document_id = p_document_id
  order by c.embedding <=> query_embedding
  limit match_count;
$$;
revoke execute on function public.match_docustruct_chunks from public, anon, authenticated;
