-- Practices (tests), the documents they use, background jobs and daily usage.
-- jobs.report_id gets its foreign key in the questions migration, because
-- question_reports does not exist yet (questions -> jobs -> question_reports
-- -> practice_questions -> questions would otherwise be circular).

CREATE TABLE public.practices (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    user_id UUID NOT NULL
        REFERENCES auth.users (id) ON DELETE CASCADE,

    status TEXT NOT NULL DEFAULT 'generating'
        CHECK (status IN (
            'generating', 'ready', 'in_progress', 'submitted', 'failed'
        )),

    requested_question_count INTEGER NOT NULL
        CHECK (requested_question_count BETWEEN 1 AND 100),

    option_count INTEGER NOT NULL
        CHECK (option_count IN (3, 4, 5)),

    source_mode TEXT NOT NULL
        CHECK (source_mode IN ('generate', 'reuse', 'mix', 'review')),

    new_question_ratio NUMERIC(4, 3)
        CHECK (new_question_ratio BETWEEN 0 AND 1),

    correction_mode TEXT NOT NULL
        CHECK (correction_mode IN (
            'end', 'immediate', 'immediate_explained'
        )),

    penalty_mode TEXT NOT NULL
        CHECK (penalty_mode IN ('none', 'standard', 'custom')),

    penalty_value NUMERIC(5, 4)
        CHECK (penalty_value BETWEEN 0 AND 1),

    time_limit_seconds INTEGER
        CHECK (time_limit_seconds BETWEEN 1 AND 10800),

    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    started_at TIMESTAMPTZ,
    deadline_at TIMESTAMPTZ,
    submitted_at TIMESTAMPTZ,

    submit_reason TEXT
        CHECK (submit_reason IN ('user', 'timeout')),

    correct INTEGER
        CHECK (correct >= 0),

    incorrect INTEGER
        CHECK (incorrect >= 0),

    unanswered INTEGER
        CHECK (unanswered >= 0),

    accuracy_percentage NUMERIC(5, 2)
        CHECK (accuracy_percentage BETWEEN 0 AND 100),

    score NUMERIC(4, 2)
        CHECK (score BETWEEN 0 AND 10),

    origin_topic_id INTEGER,

    repeated_from_practice_id INTEGER,

    error_message TEXT,

    CONSTRAINT practices_id_user_key UNIQUE (id, user_id),

    -- Deleting the origin topic or the original practice keeps this one.
    CONSTRAINT practices_origin_topic_fk
        FOREIGN KEY (origin_topic_id, user_id)
        REFERENCES public.topics (id, user_id)
        ON DELETE SET NULL (origin_topic_id),

    CONSTRAINT practices_repeated_from_fk
        FOREIGN KEY (repeated_from_practice_id, user_id)
        REFERENCES public.practices (id, user_id)
        ON DELETE SET NULL (repeated_from_practice_id),

    -- A submitted practice always carries its full result.
    CONSTRAINT practices_submitted_result_check
        CHECK (
            status <> 'submitted'
            OR (
                submitted_at IS NOT NULL
                AND submit_reason IS NOT NULL
                AND correct IS NOT NULL
                AND incorrect IS NOT NULL
                AND unanswered IS NOT NULL
                AND accuracy_percentage IS NOT NULL
                AND score IS NOT NULL
            )
        ),

    -- The clock only starts when the user presses "Start".
    CONSTRAINT practices_not_started_check
        CHECK (
            status NOT IN ('generating', 'ready')
            OR started_at IS NULL
        ),

    CONSTRAINT practices_deadline_needs_start_check
        CHECK (deadline_at IS NULL OR started_at IS NOT NULL),

    -- penalty_value exists exactly when the penalty is custom.
    CONSTRAINT practices_penalty_custom_check
        CHECK ((penalty_mode = 'custom') = (penalty_value IS NOT NULL)),

    -- new_question_ratio exists exactly when the source is "mix".
    CONSTRAINT practices_ratio_mix_check
        CHECK ((source_mode = 'mix') = (new_question_ratio IS NOT NULL))
);

CREATE TABLE public.practice_documents (
    user_id UUID NOT NULL
        REFERENCES auth.users (id) ON DELETE CASCADE,

    practice_id INTEGER NOT NULL,

    document_id INTEGER NOT NULL,

    CONSTRAINT practice_documents_pkey PRIMARY KEY (practice_id, document_id),

    CONSTRAINT practice_documents_practice_fk
        FOREIGN KEY (practice_id, user_id)
        REFERENCES public.practices (id, user_id) ON DELETE CASCADE,

    CONSTRAINT practice_documents_document_fk
        FOREIGN KEY (document_id, user_id)
        REFERENCES public.documents (id, user_id)
);

CREATE TABLE public.jobs (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    user_id UUID NOT NULL
        REFERENCES auth.users (id) ON DELETE CASCADE,

    kind TEXT NOT NULL
        CHECK (kind IN (
            'process_document', 'generate_questions', 'review_report'
        )),

    status TEXT NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),

    practice_id INTEGER,

    document_id INTEGER,

    report_id INTEGER,

    attempts INTEGER NOT NULL DEFAULT 0
        CHECK (attempts >= 0),

    max_attempts INTEGER NOT NULL DEFAULT 3
        CHECK (max_attempts > 0),

    heartbeat_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,

    error TEXT,

    reserved_count INTEGER NOT NULL DEFAULT 0
        CHECK (reserved_count >= 0),

    reservation_day DATE,

    reservation_status TEXT NOT NULL DEFAULT 'none'
        CHECK (reservation_status IN (
            'none', 'held', 'finalized', 'released'
        )),

    candidates_generated INTEGER NOT NULL DEFAULT 0
        CHECK (candidates_generated >= 0),

    accepted_count INTEGER NOT NULL DEFAULT 0
        CHECK (accepted_count >= 0),

    tokens_in BIGINT NOT NULL DEFAULT 0
        CHECK (tokens_in >= 0),

    tokens_out BIGINT NOT NULL DEFAULT 0
        CHECK (tokens_out >= 0),

    cost_usd NUMERIC(12, 6) NOT NULL DEFAULT 0
        CHECK (cost_usd >= 0),

    CONSTRAINT jobs_id_user_key UNIQUE (id, user_id),

    -- Deleting a test keeps the job, so its cost metrics survive.
    CONSTRAINT jobs_practice_fk
        FOREIGN KEY (practice_id, user_id)
        REFERENCES public.practices (id, user_id)
        ON DELETE SET NULL (practice_id),

    CONSTRAINT jobs_document_fk
        FOREIGN KEY (document_id, user_id)
        REFERENCES public.documents (id, user_id),

    -- A job points only at the target of its kind. generate_questions may
    -- have an empty practice_id: it becomes empty when the test is deleted.
    CONSTRAINT jobs_target_check
        CHECK (
            (
                kind = 'process_document'
                AND document_id IS NOT NULL
                AND practice_id IS NULL
                AND report_id IS NULL
            )
            OR (
                kind = 'generate_questions'
                AND document_id IS NULL
                AND report_id IS NULL
            )
            OR (
                kind = 'review_report'
                AND report_id IS NOT NULL
                AND document_id IS NULL
                AND practice_id IS NULL
            )
        ),

    -- A reservation exists exactly when it has a day: none <-> no day.
    CONSTRAINT jobs_reservation_day_check
        CHECK ((reservation_status = 'none') = (reservation_day IS NULL))
);

CREATE TABLE public.daily_usage (
    user_id UUID NOT NULL
        REFERENCES auth.users (id) ON DELETE CASCADE,

    day DATE NOT NULL,

    reserved INTEGER NOT NULL DEFAULT 0,

    consumed INTEGER NOT NULL DEFAULT 0,

    CONSTRAINT daily_usage_pkey PRIMARY KEY (user_id, day),

    CONSTRAINT daily_usage_non_negative_check
        CHECK (reserved >= 0 AND consumed >= 0)
);
