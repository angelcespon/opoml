-- Library: user profiles, topics (folders), documents and chunks.
-- Every object is schema-qualified so the migration behaves the same on
-- Supabase and on a local database whose search_path lacks `extensions`.

CREATE SCHEMA IF NOT EXISTS extensions;

CREATE EXTENSION IF NOT EXISTS vector
    WITH SCHEMA extensions;

CREATE TABLE public.user_profiles (
    user_id UUID PRIMARY KEY
        REFERENCES auth.users (id) ON DELETE CASCADE,

    plan TEXT NOT NULL DEFAULT 'free'
        CHECK (plan IN ('free', 'pro', 'max')),

    default_option_count INTEGER NOT NULL DEFAULT 3
        CHECK (default_option_count IN (3, 4, 5)),

    default_correction_mode TEXT NOT NULL DEFAULT 'end'
        CHECK (default_correction_mode IN (
            'end', 'immediate', 'immediate_explained'
        )),

    default_penalty_mode TEXT NOT NULL DEFAULT 'standard'
        CHECK (default_penalty_mode IN ('none', 'standard', 'custom')),

    default_time_limit_seconds INTEGER
        CHECK (default_time_limit_seconds BETWEEN 1 AND 10800),

    default_view TEXT NOT NULL DEFAULT 'one_by_one'
        CHECK (default_view IN ('one_by_one', 'list')),

    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE public.topics (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    user_id UUID NOT NULL
        REFERENCES auth.users (id) ON DELETE CASCADE,

    parent_id INTEGER,

    name TEXT NOT NULL
        CHECK (char_length(btrim(name)) > 0),

    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT topics_id_user_key UNIQUE (id, user_id),

    -- A folder cannot be its own parent. Longer cycles are checked by the
    -- backend (the composite foreign key cannot prevent them).
    CONSTRAINT topics_parent_not_self_check CHECK (parent_id <> id),

    CONSTRAINT topics_user_parent_name_key
        UNIQUE NULLS NOT DISTINCT (user_id, parent_id, name),

    CONSTRAINT topics_parent_fk
        FOREIGN KEY (parent_id, user_id)
        REFERENCES public.topics (id, user_id) ON DELETE CASCADE
);

CREATE TABLE public.documents (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    user_id UUID NOT NULL
        REFERENCES auth.users (id) ON DELETE CASCADE,

    filename TEXT NOT NULL
        CHECK (char_length(btrim(filename)) > 0),

    file_sha256 TEXT NOT NULL
        CHECK (file_sha256 ~ '^[0-9a-f]{64}$'),

    -- Unknown until the PDF has been read, so it may be empty while the
    -- document is processing or failed; a ready document always has it.
    page_count INTEGER
        CHECK (page_count > 0),

    chunking_method TEXT NOT NULL
        CHECK (chunking_method = 'token_window'),

    chunk_size INTEGER NOT NULL
        CHECK (chunk_size > 0),

    chunk_overlap INTEGER NOT NULL
        CHECK (chunk_overlap >= 0 AND chunk_overlap < chunk_size),

    embedding_model TEXT NOT NULL
        CHECK (char_length(btrim(embedding_model)) > 0),

    embedding_dimensions INTEGER NOT NULL
        CHECK (embedding_dimensions = 1536),

    status TEXT NOT NULL DEFAULT 'processing'
        CHECK (status IN ('processing', 'ready', 'failed')),

    error_message TEXT,

    storage_path TEXT,

    deleted_at TIMESTAMPTZ,

    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT documents_id_user_key UNIQUE (id, user_id),

    CONSTRAINT documents_ready_page_count_check
        CHECK (status <> 'ready' OR page_count IS NOT NULL)
);

-- One live copy of the same file per user; a soft-deleted one can be re-uploaded.
CREATE UNIQUE INDEX documents_user_sha256_live_key
    ON public.documents (user_id, file_sha256)
    WHERE deleted_at IS NULL;

CREATE TABLE public.document_topics (
    user_id UUID NOT NULL
        REFERENCES auth.users (id) ON DELETE CASCADE,

    document_id INTEGER NOT NULL,

    topic_id INTEGER NOT NULL,

    CONSTRAINT document_topics_pkey PRIMARY KEY (document_id, topic_id),

    CONSTRAINT document_topics_document_fk
        FOREIGN KEY (document_id, user_id)
        REFERENCES public.documents (id, user_id) ON DELETE CASCADE,

    CONSTRAINT document_topics_topic_fk
        FOREIGN KEY (topic_id, user_id)
        REFERENCES public.topics (id, user_id) ON DELETE CASCADE
);

CREATE TABLE public.document_chunks (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    -- This table has no user_id: it belongs to its document. CASCADE lets
    -- deleting a user (which cascades to documents) remove the chunks too.
    document_id INTEGER NOT NULL
        REFERENCES public.documents (id) ON DELETE CASCADE,

    chunk_number INTEGER NOT NULL
        CHECK (chunk_number > 0),

    -- `(0 < ALL (...)) IS TRUE` also rejects NULL elements: ALL over an array
    -- with a NULL and no failing element yields NULL, which IS TRUE turns
    -- into false.
    page_numbers INTEGER[] NOT NULL
        CHECK (
            cardinality(page_numbers) > 0
            AND (0 < ALL (page_numbers)) IS TRUE
        ),

    content TEXT NOT NULL
        CHECK (char_length(btrim(content)) > 0),

    embedding extensions.vector(1536) NOT NULL,

    token_count INTEGER NOT NULL
        CHECK (token_count > 0),

    CONSTRAINT document_chunks_document_number_key
        UNIQUE (document_id, chunk_number)
);
