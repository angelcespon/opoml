-- Questions, their options and sources, what was shown in each practice,
-- per-user statistics and reports.

CREATE TABLE public.questions (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    user_id UUID NOT NULL
        REFERENCES auth.users (id) ON DELETE CASCADE,

    document_id INTEGER NOT NULL,

    statement TEXT NOT NULL
        CHECK (char_length(btrim(statement)) > 0),

    explanation TEXT NOT NULL
        CHECK (char_length(btrim(explanation)) > 0),

    -- Empty after the document is deleted (the question itself is kept).
    embedding extensions.vector(1536),

    is_active BOOLEAN NOT NULL DEFAULT TRUE,

    generation_model TEXT NOT NULL
        CHECK (char_length(btrim(generation_model)) > 0),

    prompt_version TEXT NOT NULL
        CHECK (char_length(btrim(prompt_version)) > 0),

    job_id INTEGER NOT NULL,

    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT questions_id_user_key UNIQUE (id, user_id),

    -- No cascade: documents are deleted logically, never physically.
    CONSTRAINT questions_document_fk
        FOREIGN KEY (document_id, user_id)
        REFERENCES public.documents (id, user_id),

    CONSTRAINT questions_job_fk
        FOREIGN KEY (job_id, user_id)
        REFERENCES public.jobs (id, user_id)
);

CREATE TABLE public.question_options (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    -- No user_id on this table: CASCADE lets deleting a user (which cascades
    -- to questions) remove the options too.
    question_id INTEGER NOT NULL
        REFERENCES public.questions (id) ON DELETE CASCADE,

    position INTEGER NOT NULL
        CHECK (position > 0),

    content TEXT NOT NULL
        CHECK (char_length(btrim(content)) > 0),

    is_correct BOOLEAN NOT NULL,

    distractor_rank INTEGER,

    CONSTRAINT question_options_id_question_key UNIQUE (id, question_id),

    CONSTRAINT question_options_question_position_key
        UNIQUE (question_id, position),

    -- One rank per question (NULLs are distinct, so the correct option,
    -- which has no rank, does not collide).
    CONSTRAINT question_options_question_rank_key
        UNIQUE (question_id, distractor_rank),

    -- Wrong options carry a rank from 1 to 4; the correct one has none.
    -- The explicit IS NOT NULL matters: NULL BETWEEN 1 AND 4 is NULL, and a
    -- CHECK accepts NULL, so a wrong option without rank would slip through.
    CONSTRAINT question_options_rank_check
        CHECK (
            (is_correct AND distractor_rank IS NULL)
            OR (
                NOT is_correct
                AND distractor_rank IS NOT NULL
                AND distractor_rank BETWEEN 1 AND 4
            )
        )
);

-- At most one correct option per question.
CREATE UNIQUE INDEX question_options_one_correct_key
    ON public.question_options (question_id)
    WHERE is_correct;

CREATE TABLE public.question_sources (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    -- No user_id on this table: CASCADE, same reason as question_options.
    question_id INTEGER NOT NULL
        REFERENCES public.questions (id) ON DELETE CASCADE,

    -- Chunks are deleted with their document; the copied pages and quote stay.
    chunk_id INTEGER
        REFERENCES public.document_chunks (id) ON DELETE SET NULL,

    page_numbers INTEGER[] NOT NULL
        CHECK (
            cardinality(page_numbers) > 0
            AND (0 < ALL (page_numbers)) IS TRUE
        ),

    quote TEXT NOT NULL
        CHECK (char_length(btrim(quote)) > 0)
);

CREATE TABLE public.practice_questions (
    user_id UUID NOT NULL
        REFERENCES auth.users (id) ON DELETE CASCADE,

    practice_id INTEGER NOT NULL,

    question_id INTEGER NOT NULL,

    position INTEGER NOT NULL
        CHECK (position > 0),

    -- Ids of the options shown for this question (3 to 5). That they belong
    -- to the question is validated by the backend.
    shown_option_ids INTEGER[] NOT NULL
        CONSTRAINT practice_questions_shown_option_ids_check
        CHECK (cardinality(shown_option_ids) BETWEEN 3 AND 5),

    selected_option_id INTEGER,

    is_correct BOOLEAN,

    answered_at TIMESTAMPTZ,

    locked_at TIMESTAMPTZ,

    is_flagged BOOLEAN NOT NULL DEFAULT FALSE,

    CONSTRAINT practice_questions_pkey PRIMARY KEY (practice_id, question_id),

    CONSTRAINT practice_questions_practice_position_key
        UNIQUE (practice_id, position),

    CONSTRAINT practice_questions_practice_fk
        FOREIGN KEY (practice_id, user_id)
        REFERENCES public.practices (id, user_id) ON DELETE CASCADE,

    CONSTRAINT practice_questions_question_fk
        FOREIGN KEY (question_id, user_id)
        REFERENCES public.questions (id, user_id),

    -- The chosen option must belong to this very question. An empty
    -- selection (NULL) skips the check, so "no answer" is valid.
    CONSTRAINT practice_questions_selected_option_fk
        FOREIGN KEY (selected_option_id, question_id)
        REFERENCES public.question_options (id, question_id)
);

CREATE TABLE public.user_question_stats (
    user_id UUID NOT NULL
        REFERENCES auth.users (id) ON DELETE CASCADE,

    question_id INTEGER NOT NULL,

    times_presented INTEGER NOT NULL DEFAULT 0
        CHECK (times_presented >= 0),

    times_answered INTEGER NOT NULL DEFAULT 0
        CHECK (times_answered >= 0),

    times_correct INTEGER NOT NULL DEFAULT 0
        CHECK (times_correct >= 0),

    times_incorrect INTEGER NOT NULL DEFAULT 0
        CHECK (times_incorrect >= 0),

    times_blank INTEGER NOT NULL DEFAULT 0
        CHECK (times_blank >= 0),

    correct_streak INTEGER NOT NULL DEFAULT 0
        CHECK (correct_streak >= 0),

    -- Empty until the first presentation.
    last_result TEXT
        CONSTRAINT user_question_stats_last_result_check
        CHECK (last_result IN ('correct', 'incorrect', 'blank')),

    last_presented_at TIMESTAMPTZ,

    CONSTRAINT user_question_stats_pkey PRIMARY KEY (user_id, question_id),

    CONSTRAINT user_question_stats_question_fk
        FOREIGN KEY (question_id, user_id)
        REFERENCES public.questions (id, user_id),

    CONSTRAINT user_question_stats_presented_check
        CHECK (
            times_presented
            = times_correct + times_incorrect + times_blank
        ),

    CONSTRAINT user_question_stats_answered_check
        CHECK (times_answered = times_correct + times_incorrect)
);

CREATE TABLE public.question_reports (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    user_id UUID NOT NULL
        REFERENCES auth.users (id) ON DELETE CASCADE,

    question_id INTEGER NOT NULL,

    practice_id INTEGER NOT NULL,

    reason TEXT NOT NULL
        CHECK (reason IN (
            'wrong_answer', 'ambiguous', 'not_in_source',
            'outdated', 'explanation', 'other'
        )),

    comment TEXT
        CHECK (char_length(comment) <= 1000),

    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'confirmed', 'rejected')),

    llm_verdict TEXT,

    resolved_at TIMESTAMPTZ,

    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT question_reports_id_user_key UNIQUE (id, user_id),

    -- Only what the user has seen in that practice can be reported.
    CONSTRAINT question_reports_practice_question_fk
        FOREIGN KEY (practice_id, question_id)
        REFERENCES public.practice_questions (practice_id, question_id),

    CONSTRAINT question_reports_practice_fk
        FOREIGN KEY (practice_id, user_id)
        REFERENCES public.practices (id, user_id),

    -- With reason "other" the comment is mandatory and needs at least one
    -- non-whitespace character. The explicit IS NOT NULL matters: a CHECK
    -- accepts NULL. `\S` (unlike btrim) also treats tabs and newlines as
    -- whitespace.
    CONSTRAINT question_reports_other_comment_check
        CHECK (
            reason <> 'other'
            OR (comment IS NOT NULL AND comment ~ '\S')
        ),

    -- An open report is unresolved; a confirmed or rejected one is resolved.
    CONSTRAINT question_reports_resolved_check
        CHECK ((status = 'open') = (resolved_at IS NULL))
);

-- Now that question_reports exists, close the circular reference.
ALTER TABLE public.jobs
    ADD CONSTRAINT jobs_report_fk
    FOREIGN KEY (report_id, user_id)
    REFERENCES public.question_reports (id, user_id);
