-- The same problem inside one year. Three quarters should add up to the nine months printed beside them.
-- When a business leaves in the third quarter, the first two are still on file with it and the nine months without it.
DROP TABLE IF EXISTS quarter_check;

CREATE TEMP TABLE nine_months AS   -- the first 10-Q to print them, read with the revenue line the last annual report proved
SELECT * FROM (
  SELECT f.*, ROW_NUMBER() OVER (PARTITION BY f.eid, f."end" ORDER BY f.filed, f.accn) AS rn,
         COUNT(*) OVER (PARTITION BY f.eid, f."end", f.filed) AS copies
  FROM facts AS f
  WHERE f.form IN ('10-Q', '10-Q/A') AND f.days BETWEEN 260 AND 285
    AND julianday(f.filed) - julianday(f."end") < 120  -- the current year, not next year's comparison column
    AND f.tag = (SELECT a.tag FROM anchors AS a
                 WHERE a.eid = f.eid AND a.status = 'VERIFIED' AND a.rule <> 'FACE' AND a.filed <= f.filed
                 ORDER BY a.filed DESC, a.accn DESC LIMIT 1))
WHERE rn = 1 AND copies = 1;

CREATE TEMP TABLE quarter AS       -- each quarter at its latest value on the day that 10-Q arrived
SELECT * FROM (
  SELECT y.eid, y."end" AS year_to, q.start, q."end", q.val, q.filed,
         ROW_NUMBER() OVER (PARTITION BY y.eid, y."end", q.start, q."end" ORDER BY q.filed DESC, q.accn DESC) AS rn
  FROM nine_months AS y
  JOIN facts AS q ON q.eid = y.eid AND q.tag = y.tag AND q.filed <= y.filed AND q.start >= y.start AND q."end" <= y."end"
  WHERE q.form IN ('10-Q', '10-Q/A') AND q.days BETWEEN 80 AND 100)
WHERE rn = 1;
CREATE INDEX temp.ix_quarter ON quarter(eid, year_to, start);

CREATE TABLE quarter_check AS
SELECT y.eid, y."end", y.accn, y.filed, a.val AS q1, b.val AS q2, c.val AS q3, y.val AS nine_months,
       -- the six months printed beside the second quarter: if they disagree, the change came with that report
       (SELECT h.val FROM facts AS h WHERE h.eid = y.eid AND h.tag = y.tag AND h.start = y.start AND h."end" = b."end" AND h.filed = b.filed
         AND h.days BETWEEN 170 AND 190 LIMIT 1) AS six_months,
       a.val + b.val + c.val - y.val AS off_by,
       ABS(a.val + b.val + c.val - y.val) > MAX(2000000, ABS(y.val) * 0.0005) AS broken
FROM nine_months AS y
JOIN quarter AS a ON a.eid = y.eid AND a.year_to = y."end" AND a.start = y.start
JOIN quarter AS b ON b.eid = y.eid AND b.year_to = y."end" AND julianday(b.start) - julianday(a."end") = 1
JOIN quarter AS c ON c.eid = y.eid AND c.year_to = y."end" AND julianday(c.start) - julianday(b."end") = 1 AND c."end" = y."end";

DROP TABLE temp.quarter;
DROP TABLE temp.nine_months;

-- Did the warning mean anything? Pair each check with the annual report that followed it, 60 to 120 days after the nine months end.
DROP TABLE IF EXISTS early_warning;
CREATE TABLE early_warning AS
SELECT n.eid, n."end", n.filed, n.broken, a.accn AS report_accn, a.filed AS report_filed, a.status = 'VERIFIED' AS report_proven,
       EXISTS (SELECT 1 FROM exceptions AS e WHERE e.eid = n.eid AND e.last_accn = a.accn AND e.material) AS error_followed
FROM quarter_check AS n
LEFT JOIN anchors AS a ON a.eid = n.eid AND julianday(a.fy_end) - julianday(n."end") BETWEEN 60 AND 120;
