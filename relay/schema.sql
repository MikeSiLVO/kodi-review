CREATE TABLE IF NOT EXISTS findings (
  node TEXT PRIMARY KEY,
  comment INTEGER NOT NULL,
  repo TEXT NOT NULL,
  pr INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS waiting (
  repo TEXT NOT NULL,
  pr INTEGER NOT NULL,
  due TEXT NOT NULL,
  PRIMARY KEY (repo, pr)
);
CREATE TABLE IF NOT EXISTS seen (
  comment INTEGER NOT NULL,
  reaction TEXT NOT NULL,
  login TEXT NOT NULL,
  PRIMARY KEY (comment, reaction, login)
);
