-- Compare every fiscal year's revenue across all the annual filings that print it.
DROP VIEW IF EXISTS exceptions;
DROP TABLE IF EXISTS review_queue;
DROP TABLE IF EXISTS decision;
DROP VIEW IF EXISTS hold_rule;
DROP TABLE IF EXISTS growth;
DROP TABLE IF EXISTS revision;
DROP VIEW IF EXISTS same_filing_pair;
DROP VIEW IF EXISTS vintage;
DROP VIEW IF EXISTS v;

-- One proven revenue figure per filing and year. GE and ICE (rule FACE) were matched to the
-- statement page instead of proven, so they are kept here and left out of every count.
CREATE VIEW v AS
SELECT f.eid, f.start, f."end", f.accn, f.filed, f.tag, MAX(f.val) AS val
FROM facts f
JOIN anchors a USING (eid, accn)
LEFT JOIN period_anchors p USING (eid, accn, start, "end")
WHERE a.status = 'VERIFIED' AND f.days BETWEEN 350 AND 380
  AND f.tag = CASE WHEN a.rule='FACE' THEN a.tag ELSE p.tag END
GROUP BY f.eid, f.start, f."end", f.accn, f.filed, f.tag
HAVING COUNT(DISTINCT f.val) = 1;

CREATE VIEW vintage AS
SELECT v.*,
       ROW_NUMBER() OVER (PARTITION BY eid, start, "end" ORDER BY filed, accn)           AS rn_first,
       ROW_NUMBER() OVER (PARTITION BY eid, start, "end" ORDER BY filed DESC, accn DESC) AS rn_last
FROM v;

CREATE TABLE revision AS
SELECT f.eid, f.start, f."end",
       f.val AS first_val, f.filed AS first_filed, f.accn AS first_accn,
       l.val AS last_val,  l.filed AS last_filed,  l.accn AS last_accn,
       f.tag <> l.tag AS tag_switch
FROM vintage AS f
JOIN vintage AS l USING (eid, start, "end")
WHERE f.rn_first = 1 AND l.rn_last = 1;

CREATE VIEW same_filing_pair AS
SELECT c.eid, c.start, c."end", c.accn, c.filed, p.start AS prior_start, p."end" AS prior_end,
       c.val, p.val AS prior_val, c.val / p.val - 1 AS growth,
       ROW_NUMBER() OVER (PARTITION BY c.eid, c."end" ORDER BY c.filed DESC, c.accn DESC, c.start, p.start) AS rn,
       ROW_NUMBER() OVER (PARTITION BY c.eid, c."end" ORDER BY c.filed, c.accn, c.start, p.start)           AS rn_early
FROM v AS c
JOIN v AS p
  ON p.eid = c.eid AND p.accn = c.accn
 AND julianday(c.start) - julianday(p."end") BETWEEN 1 AND 8
WHERE p.val > 0;

CREATE TABLE growth AS
SELECT s.eid, s.start, s."end", s.prior_start, s.prior_end, s.accn AS same_filing_accn,
       cur.last_val / pri.last_val - 1                        AS g_overwrite,
       s.growth                                               AS g_same_filing,
       (cur.last_val / pri.last_val - 1 - s.growth) * 10000   AS gap_bps,
       (cur.last_val / pri.last_val - 1) * s.growth < 0       AS sign_flip,
       NOT EXISTS (SELECT 1 FROM same_filing_pair AS z
                   WHERE z.eid = s.eid AND z.start = s.start AND z."end" = s."end"
                     AND z.prior_start = s.prior_start AND z.prior_end = s.prior_end
                     AND ABS(z.growth - (cur.last_val / pri.last_val - 1)) <= 0.00005) AS never_reported
FROM same_filing_pair AS s
JOIN revision AS cur ON cur.eid = s.eid AND cur.start = s.start       AND cur."end" = s."end"
JOIN revision AS pri ON pri.eid = s.eid AND pri.start = s.prior_start AND pri."end" = s.prior_end
WHERE s.rn = 1 AND pri.last_val > 0;

-- The rule. A newer filing changed this year's revenue and does not print the year before, so the
-- two latest values come from two versions of the company. It needs the old value and both filings.
CREATE VIEW hold_rule AS
SELECT g.eid, g.start, g."end", g.gap_bps, g.never_reported
FROM growth AS g
JOIN revision AS cur ON cur.eid = g.eid AND cur.start = g.start       AND cur."end" = g."end"
JOIN revision AS pri ON pri.eid = g.eid AND pri.start = g.prior_start AND pri."end" = g.prior_end
JOIN v AS seen ON seen.eid = g.eid AND seen.accn = g.same_filing_accn AND seen.start = g.start AND seen."end" = g."end"
WHERE cur.last_filed > pri.last_filed AND cur.last_val <> seen.val;

-- The only place that decides. The pages, the command line, the six questions and the download all read it.
--   HOLD     no annual report prints this rate
--   RELEASE  the rule fired, but the rate still equals one a report prints, to half a basis point. Rounding.
--   PUBLISH  the rule did not fire
CREATE TABLE decision AS
SELECT g.eid, g.start, g."end",
       CASE WHEN g.never_reported THEN 'HOLD' WHEN h.eid IS NOT NULL THEN 'RELEASE' ELSE 'PUBLISH' END AS verdict
FROM growth AS g
LEFT JOIN hold_rule AS h ON h.eid = g.eid AND h.start = g.start AND h."end" = g."end";

-- Everything the rule stopped, with what a reviewer needs first.
CREATE TABLE review_queue AS
SELECT d.verdict, g.eid, g.start, g."end", g.prior_start, g.prior_end,
       s.val AS paired_val, s.prior_val AS paired_prior_val, s.accn AS paired_accn, s.filed AS paired_filed,
       cur.last_val, cur.last_accn, cur.last_filed,
       pri.last_val AS prior_last_val, pri.last_accn AS prior_last_accn, pri.last_filed AS prior_last_filed,
       g.g_overwrite, g.g_same_filing, g.gap_bps, g.sign_flip,
       ABS(g.gap_bps) >= 100 AS material,
       EXISTS (SELECT 1 FROM sec_latest AS a
               JOIN sec_latest AS b ON b.eid = a.eid AND b.tag = a.tag
               WHERE a.eid = g.eid AND a.start = g.start AND a."end" = g."end"
                 AND b.start = g.prior_start AND b."end" = g.prior_end AND b.val > 0
                 AND ABS(a.val / b.val - 1 - g.g_overwrite) <= 0.00005) AS sec_api_match,
       EXISTS (SELECT 1 FROM discontinued AS x WHERE x.eid = g.eid AND x.accn = cur.last_accn
                 AND x.start = g.start AND x."end" = g."end") AS discontinued_tag
FROM decision AS d
JOIN growth AS g ON g.eid = d.eid AND g.start = d.start AND g."end" = d."end"
JOIN same_filing_pair AS s ON s.eid = g.eid AND s."end" = g."end" AND s.rn = 1
JOIN revision AS cur ON cur.eid = g.eid AND cur.start = g.start       AND cur."end" = g."end"
JOIN revision AS pri ON pri.eid = g.eid AND pri.start = g.prior_start AND pri."end" = g.prior_end
WHERE d.verdict <> 'PUBLISH' AND g.eid NOT IN (SELECT eid FROM anchors WHERE rule = 'FACE');

-- A business that left takes revenue with it. A tag on a year that went up is not the reason it went up.
CREATE VIEW exceptions AS
SELECT *, CASE WHEN discontinued_tag AND last_val < paired_val THEN 'DISCONTINUED_OPERATIONS' ELSE 'OTHER_CHANGE' END AS lead
FROM review_queue WHERE verdict = 'HOLD';
