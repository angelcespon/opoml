-- V2 starts with a clean database. Remove every V0/V1 table.
-- The `extensions` schema and the `vector` extension are NOT touched.
-- Children first; CASCADE also removes any leftover foreign keys.

DROP TABLE IF EXISTS public.attempt_answers CASCADE;
DROP TABLE IF EXISTS public.practice_attempts CASCADE;
DROP TABLE IF EXISTS public.question_sources CASCADE;
DROP TABLE IF EXISTS public.question_imports CASCADE;
DROP TABLE IF EXISTS public.question_options CASCADE;
DROP TABLE IF EXISTS public.questions CASCADE;
DROP TABLE IF EXISTS public.document_chunks CASCADE;
DROP TABLE IF EXISTS public.documents CASCADE;
DROP TABLE IF EXISTS public.topics CASCADE;