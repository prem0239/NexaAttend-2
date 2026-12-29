-- NexaAttend 2. Run the complete file once, only in a NEW empty Supabase project.
-- The final result is a private Streamlit Secrets line. Never share it in chat or Git.
-- This admin-only setup is atomic. Existing schema or role names stop the transaction.
-- No administrator credentials are needed by the app.
CREATE OR REPLACE FUNCTION pg_temp.setup_nexa_attend()
RETURNS text LANGUAGE plpgsql SECURITY INVOKER
SET search_path = nexa_v2, pg_temp
AS $setup$
DECLARE
  app_password text := replace(gen_random_uuid()::text || gen_random_uuid()::text, '-', '');
BEGIN
  EXECUTE format('CREATE ROLE nexa_app LOGIN NOINHERIT PASSWORD %L', app_password);
  CREATE SCHEMA nexa_v2;
  REVOKE ALL ON SCHEMA nexa_v2 FROM PUBLIC;

-- BEGIN SHARED TABLES
CREATE TABLE IF NOT EXISTS people (
  id TEXT PRIMARY KEY,
  role TEXT NOT NULL CHECK(role IN ('student','teacher')),
  name TEXT NOT NULL,
  email TEXT UNIQUE NOT NULL,
  face TEXT,
  voice TEXT,
  face_gate INTEGER NOT NULL DEFAULT 0 CHECK(face_gate IN (0,1)),
  CHECK(face_gate=0 OR face IS NOT NULL)
);
CREATE TABLE IF NOT EXISTS subjects (
  id TEXT PRIMARY KEY,
  teacher TEXT NOT NULL REFERENCES people(id),
  name TEXT NOT NULL, code TEXT NOT NULL, section TEXT NOT NULL,
  invite TEXT NOT NULL UNIQUE,
  UNIQUE(teacher,code,section)
);
CREATE TABLE IF NOT EXISTS members (
  subject TEXT NOT NULL REFERENCES subjects(id),
  student TEXT NOT NULL REFERENCES people(id),
  approved INTEGER NOT NULL DEFAULT 0 CHECK(approved IN (0,1)),
  PRIMARY KEY(subject,student)
);
CREATE TABLE IF NOT EXISTS lectures (
  subject TEXT NOT NULL REFERENCES subjects(id),
  day TEXT NOT NULL,
  period INTEGER NOT NULL CHECK(period BETWEEN 1 AND 24),
  saved_at TEXT NOT NULL,
  PRIMARY KEY(subject,day,period)
);
CREATE TABLE IF NOT EXISTS marks (
  subject TEXT NOT NULL,
  day TEXT NOT NULL,
  period INTEGER NOT NULL,
  student TEXT NOT NULL REFERENCES people(id),
  present INTEGER NOT NULL CHECK(present IN (0,1)),
  PRIMARY KEY(subject,day,period,student),
  FOREIGN KEY(subject,day,period) REFERENCES lectures(subject,day,period)
);
CREATE INDEX IF NOT EXISTS student_history ON marks(student,day);
CREATE INDEX IF NOT EXISTS class_owner ON subjects(teacher);
CREATE INDEX IF NOT EXISTS student_subjects ON members(student,approved);
-- BEGIN RECOVERY
CREATE TABLE IF NOT EXISTS student_credentials (
  student TEXT PRIMARY KEY REFERENCES people(id),
  pass_hash TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS pass_recovery_requests (
  id TEXT PRIMARY KEY,
  subject TEXT NOT NULL,
  student TEXT NOT NULL,
  token_hash TEXT NOT NULL,
  proposed_hash TEXT NOT NULL,
  created_at BIGINT NOT NULL,
  expires_at BIGINT NOT NULL CHECK(expires_at > created_at),
  status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected','claimed')),
  FOREIGN KEY(subject,student) REFERENCES members(subject,student) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS recovery_student ON pass_recovery_requests(student,expires_at);
CREATE INDEX IF NOT EXISTS recovery_subject ON pass_recovery_requests(subject,status,expires_at);
-- END RECOVERY
-- BEGIN CHECKINS
CREATE TABLE checkin_windows (
  subject TEXT NOT NULL REFERENCES subjects(id),
  day TEXT NOT NULL,
  period INTEGER NOT NULL CHECK(period BETWEEN 1 AND 24),
  code TEXT NOT NULL UNIQUE,
  expires_at BIGINT NOT NULL,
  PRIMARY KEY(subject,day,period)
);
CREATE TABLE student_checkins (
  subject TEXT NOT NULL,
  day TEXT NOT NULL,
  period INTEGER NOT NULL,
  student TEXT NOT NULL,
  PRIMARY KEY(subject,day,period,student),
  FOREIGN KEY(subject,day,period) REFERENCES checkin_windows(subject,day,period) ON DELETE CASCADE,
  FOREIGN KEY(subject,student) REFERENCES members(subject,student) ON DELETE CASCADE
);
CREATE INDEX checkins_by_student ON student_checkins(student,day);
-- END CHECKINS
-- BEGIN FACE SIGNIN
CREATE TABLE face_devices (
  student TEXT PRIMARY KEY REFERENCES people(id) ON DELETE CASCADE,
  device_hash TEXT NOT NULL UNIQUE,
  expires_at BIGINT NOT NULL,
  failures INTEGER NOT NULL DEFAULT 0 CHECK(failures BETWEEN 0 AND 3)
);
-- END FACE SIGNIN
-- END SHARED TABLES

  REVOKE ALL ON ALL TABLES IN SCHEMA nexa_v2 FROM PUBLIC;
  GRANT USAGE ON SCHEMA nexa_v2 TO nexa_app;
  GRANT SELECT, INSERT, DELETE, UPDATE(code,expires_at) ON checkin_windows TO nexa_app;
  GRANT SELECT, INSERT ON student_checkins TO nexa_app;
  GRANT SELECT, INSERT, DELETE, UPDATE(failures) ON face_devices TO nexa_app;
  GRANT SELECT, INSERT ON people, subjects, members, lectures, marks TO nexa_app;
  GRANT SELECT, INSERT, UPDATE(pass_hash) ON student_credentials TO nexa_app;
  GRANT SELECT, INSERT, UPDATE(status), DELETE ON pass_recovery_requests TO nexa_app;
  GRANT UPDATE (face, voice, face_gate) ON people TO nexa_app;
  GRANT UPDATE (approved), DELETE ON members TO nexa_app;
  -- PostgreSQL requires an UPDATE privilege on one column for SELECT FOR UPDATE.
  GRANT UPDATE (name) ON subjects TO nexa_app;
  RETURN 'NEXA_DATABASE_PASSWORD = "' || app_password || '"';
END;
$setup$;

SELECT pg_temp.setup_nexa_attend() AS "Copy this line only into Streamlit Secrets";
