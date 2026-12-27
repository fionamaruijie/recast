CREATE TABLE IF NOT EXISTS issuers(
  eid INTEGER PRIMARY KEY,
  ticker TEXT NOT NULL,
  name TEXT NOT NULL,
  sic TEXT,
  float_usd REAL,
  assets_usd REAL,
  scale_fixed INTEGER NOT NULL DEFAULT 0,
  source TEXT NOT NULL CHECK (source IN ('POOL','ADDED'))
);

CREATE TABLE IF NOT EXISTS facts(
  eid INTEGER NOT NULL,
  cik INTEGER NOT NULL,
  tag TEXT NOT NULL,
  start TEXT NOT NULL,
  "end" TEXT NOT NULL,
  days INTEGER NOT NULL,
  val REAL NOT NULL,
  accn TEXT NOT NULL,
  form TEXT NOT NULL,
  filed TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_facts ON facts(eid, accn, tag);

CREATE TABLE IF NOT EXISTS anchors(
  eid INTEGER NOT NULL,
  accn TEXT NOT NULL,
  form TEXT NOT NULL,
  filed TEXT NOT NULL,
  fy_end TEXT NOT NULL,
  tag TEXT,
  val REAL,
  status TEXT NOT NULL,
  rule TEXT,
  basis TEXT,
  PRIMARY KEY (eid, accn)
);

-- All eligible issuers, before applying the ranking cutoff.
CREATE TABLE IF NOT EXISTS pool_audit(
  eid INTEGER PRIMARY KEY, scale_fixed INTEGER NOT NULL
);

-- Filing-level arithmetic proof, independent of later manual overrides.
CREATE TABLE IF NOT EXISTS annual_proofs(
  eid INTEGER NOT NULL, accn TEXT NOT NULL, residual_usd REAL NOT NULL,
  closure TEXT NOT NULL CHECK (closure IN ('EXACT','TOLERANCE')),
  matched_tags TEXT NOT NULL,
  PRIMARY KEY (eid, accn)
);

-- A comparison year may have a different total-revenue concept from the filing year.
CREATE TABLE IF NOT EXISTS period_anchors(
  eid INTEGER NOT NULL, accn TEXT NOT NULL, start TEXT NOT NULL, "end" TEXT NOT NULL,
  tag TEXT, status TEXT NOT NULL,
  PRIMARY KEY (eid, accn, start, "end")
);

-- What the SEC's own public "frames" API returns: the last-filed fact per company, tag and year.
CREATE TABLE IF NOT EXISTS sec_latest(
  eid INTEGER NOT NULL, cik INTEGER NOT NULL, tag TEXT NOT NULL, start TEXT NOT NULL, "end" TEXT NOT NULL,
  val REAL NOT NULL, accn TEXT NOT NULL,
  PRIMARY KEY (eid, cik, tag, start, "end")
);

-- Filings that report a nonzero result from discontinued operations for a given year.
CREATE TABLE IF NOT EXISTS discontinued(
  eid INTEGER NOT NULL, accn TEXT NOT NULL, start TEXT NOT NULL, "end" TEXT NOT NULL,
  PRIMARY KEY (eid, accn, start, "end")
);
