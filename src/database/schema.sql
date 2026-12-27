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
