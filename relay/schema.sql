CREATE TABLE IF NOT EXISTS findings (
  node TEXT PRIMARY KEY,
  comment INTEGER NOT NULL,
  repo TEXT NOT NULL,
  pr INTEGER NOT NULL,
  closed INTEGER NOT NULL DEFAULT 0,
  finding INTEGER
);
CREATE INDEX IF NOT EXISTS findings_open ON findings (closed) WHERE closed = 0;
CREATE TABLE IF NOT EXISTS reviewed (
  repo TEXT NOT NULL,
  pr INTEGER NOT NULL,
  PRIMARY KEY (repo, pr)
);
CREATE TABLE IF NOT EXISTS builds (
  repo TEXT NOT NULL,
  pr INTEGER NOT NULL,
  sha TEXT NOT NULL,
  PRIMARY KEY (repo, pr)
);
CREATE TABLE IF NOT EXISTS waiting (
  repo TEXT NOT NULL,
  pr INTEGER NOT NULL,
  due TEXT NOT NULL,
  starts INTEGER NOT NULL DEFAULT 0,
  latest TEXT,
  head TEXT,
  PRIMARY KEY (repo, pr)
);
CREATE TABLE IF NOT EXISTS seen (
  comment INTEGER NOT NULL,
  reaction TEXT NOT NULL,
  login TEXT NOT NULL,
  PRIMARY KEY (comment, reaction, login)
);
CREATE TABLE IF NOT EXISTS backports (
  repo TEXT NOT NULL,
  pr INTEGER NOT NULL,
  master INTEGER NOT NULL,
  due INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (repo, pr, master)
);
CREATE TABLE IF NOT EXISTS tiers (
  repo TEXT NOT NULL,
  pr INTEGER NOT NULL,
  day TEXT NOT NULL,
  PRIMARY KEY (repo, pr)
);
CREATE TABLE IF NOT EXISTS checked (
  repo TEXT NOT NULL,
  pr INTEGER NOT NULL,
  kind TEXT NOT NULL,
  head TEXT NOT NULL,
  rules INTEGER NOT NULL,
  PRIMARY KEY (repo, pr, kind)
);
