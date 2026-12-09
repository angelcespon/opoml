-- Makes POST /practices idempotent. The client generates a UUID
-- (client_request_id) and sends the same one when it retries after a network
-- error or a timeout; the server then returns the test it already created
-- instead of creating (and reserving the daily limit for) a second one.
-- request_hash is the fingerprint of the request body, so the same id with a
-- different body can be told apart and refused.
--
-- Both columns are NULL for tests created without an id (scripts), and both
-- are set together. The unique index also covers the race of two requests
-- with the same id: the second insert fails and its transaction, reservation
-- included, rolls back.

ALTER TABLE public.practices
    ADD COLUMN client_request_id UUID,
    ADD COLUMN request_hash TEXT,
    ADD CONSTRAINT practices_request_pair_check
        CHECK (
            (client_request_id IS NULL AND request_hash IS NULL)
            OR (
                client_request_id IS NOT NULL
                AND request_hash IS NOT NULL
                AND request_hash ~ '^[0-9a-f]{64}$'
            )
        );

-- Partial: tests without an id do not take part. The key starts with user_id,
-- so one user's ids never clash with another's.
CREATE UNIQUE INDEX practices_user_request_key
    ON public.practices (user_id, client_request_id)
    WHERE client_request_id IS NOT NULL;
