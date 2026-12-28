"""Print the one-time SQL for a new PostgreSQL project. No secrets are embedded."""

from .db import SCHEMA

# Only run as project administrator, never from a web request. The unguarded
# CREATE statements intentionally abort if a role or schema already exists.
SETUP = f"""BEGIN;
CREATE ROLE nexa_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
CREATE SCHEMA nexa_v2;
REVOKE ALL ON SCHEMA nexa_v2 FROM PUBLIC;
SET LOCAL search_path TO nexa_v2;
{SCHEMA}
REVOKE ALL ON ALL TABLES IN SCHEMA nexa_v2 FROM PUBLIC;
GRANT USAGE ON SCHEMA nexa_v2 TO nexa_app;
GRANT SELECT, INSERT ON people, subjects, members, lectures, marks TO nexa_app;
GRANT UPDATE (face, voice, face_gate) ON people TO nexa_app;
GRANT UPDATE (approved), DELETE ON members TO nexa_app;
-- PostgreSQL requires an UPDATE privilege on at least one column for FOR UPDATE.
GRANT UPDATE (name) ON subjects TO nexa_app;
COMMIT;"""


if __name__ == "__main__":
    print(SETUP)
