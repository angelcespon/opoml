#!/bin/bash
# Run by the PostgreSQL image when it creates the throwaway test database. It
# repeats the manual setup of the README: a role without superuser rights that
# owns opoml_test, with pgvector in the extensions schema.
#
# A single psql call and no "set" lines: the image sources this file when it is
# not executable. \getenv keeps the password out of the command line.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv password TEST_DB_PASSWORD
CREATE ROLE opoml_test_user LOGIN PASSWORD :'password';
CREATE DATABASE opoml_test OWNER opoml_test_user;
\connect opoml_test
CREATE SCHEMA extensions AUTHORIZATION opoml_test_user;
CREATE EXTENSION vector WITH SCHEMA extensions;
GRANT USAGE ON SCHEMA extensions TO opoml_test_user;
SQL
