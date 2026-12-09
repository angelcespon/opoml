-- Indexes from the design and row level security.

CREATE INDEX practice_questions_user_question_idx
    ON public.practice_questions (user_id, question_id);

CREATE INDEX questions_user_document_active_idx
    ON public.questions (user_id, document_id)
    WHERE is_active;

CREATE INDEX practices_user_status_created_idx
    ON public.practices (user_id, status, created_at);

CREATE INDEX jobs_status_heartbeat_idx
    ON public.jobs (status, heartbeat_at);

-- Approximate nearest-neighbour search by cosine distance.
CREATE INDEX document_chunks_embedding_hnsw_idx
    ON public.document_chunks
    USING hnsw (embedding extensions.vector_cosine_ops);

CREATE INDEX questions_embedding_hnsw_idx
    ON public.questions
    USING hnsw (embedding extensions.vector_cosine_ops);

-- RLS on and no policies: the browser (Supabase anon/authenticated roles)
-- cannot read or write anything. The backend connects directly to PostgreSQL
-- and filters by user_id itself.
ALTER TABLE public.user_profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.topics ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.document_topics ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.document_chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.practices ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.practice_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.daily_usage ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.questions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.question_options ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.question_sources ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.practice_questions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.user_question_stats ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.question_reports ENABLE ROW LEVEL SECURITY;
