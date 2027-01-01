-- a pull request or issue; layout is null until a summary of it is finished
CREATE TABLE IF NOT EXISTS threads (
  repo TEXT NOT NULL,
  pr INTEGER NOT NULL,
  closed INTEGER NOT NULL DEFAULT 0,
  layout INTEGER,
  tier_day TEXT,
  builds_sha TEXT,
  builds_url TEXT,
  commits_sha TEXT,
  commits_rules INTEGER,
  PRIMARY KEY (repo, pr)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS threads_builds ON threads (builds_sha) WHERE builds_sha IS NOT NULL;
-- the bot's comments people can react to; finding is the comment a stands reply is about
CREATE TABLE IF NOT EXISTS comments (
  id INTEGER PRIMARY KEY,
  node TEXT NOT NULL,
  repo TEXT NOT NULL,
  pr INTEGER NOT NULL,
  posted TEXT NOT NULL,
  finding INTEGER
);
CREATE INDEX IF NOT EXISTS comments_posted ON comments (posted);
CREATE INDEX IF NOT EXISTS comments_thread ON comments (repo, pr);
CREATE TABLE IF NOT EXISTS seen (
  comment INTEGER NOT NULL,
  reaction TEXT NOT NULL,
  login TEXT NOT NULL,
  PRIMARY KEY (comment, reaction, login)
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
-- pull requests merged with code no review had read; found is null until one reads it
CREATE TABLE IF NOT EXISTS merges (
  repo TEXT NOT NULL,
  pr INTEGER NOT NULL,
  at TEXT NOT NULL,
  head TEXT NOT NULL,
  author TEXT NOT NULL,
  merger TEXT,
  started INTEGER NOT NULL DEFAULT 0,
  found TEXT,
  PRIMARY KEY (repo, pr)
);
CREATE INDEX IF NOT EXISTS merges_due ON merges (at) WHERE started = 0;
CREATE TABLE IF NOT EXISTS closes (
  comment INTEGER PRIMARY KEY,
  repo TEXT NOT NULL,
  pr INTEGER NOT NULL,
  due TEXT NOT NULL
);
-- replies to findings that wait for the same person's others, to be answered in one run
CREATE TABLE IF NOT EXISTS replies (
  comment INTEGER PRIMARY KEY,
  repo TEXT NOT NULL,
  pr INTEGER NOT NULL,
  login TEXT NOT NULL,
  at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS backports (
  repo TEXT NOT NULL,
  pr INTEGER NOT NULL,
  master INTEGER NOT NULL,
  due INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (repo, pr, master)
);
CREATE INDEX IF NOT EXISTS backports_due ON backports (repo, pr) WHERE due = 1;
CREATE TABLE IF NOT EXISTS ignored (
  login TEXT PRIMARY KEY,
  told INTEGER NOT NULL DEFAULT 0
);
-- people whose reviews and answers only start when someone with write access asks
CREATE TABLE IF NOT EXISTS only_asked (
  id INTEGER PRIMARY KEY,
  login TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plan (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
