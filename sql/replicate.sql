-- Ask the same question without the revenue proof. Use one tag per issuer, the same tag in both
-- years, exactly as someone pulling a single series would. This covers issuers the proof leaves out.
DROP TABLE IF EXISTS replication;
DROP TABLE IF EXISTS replication_errors;

CREATE TEMP TABLE tag_year AS
SELECT eid, tag, accn, filed, start, "end", MAX(val) AS val
FROM facts
WHERE form IN ('10-K', '10-K/A', '10-KT') AND days BETWEEN 350 AND 380
  AND tag IN ('Revenues', 'RevenuesNetOfInterestExpense', 'RegulatedAndUnregulatedOperatingRevenue',
              'RevenueFromContractWithCustomerExcludingAssessedTax',
              'RevenueFromContractWithCustomerIncludingAssessedTax', 'SalesRevenueNet')
GROUP BY eid, tag, accn, filed, start, "end"
HAVING COUNT(DISTINCT val) = 1;
CREATE INDEX temp.ix_tag_year ON tag_year(eid, tag, accn);

CREATE TEMP TABLE tag_latest AS
SELECT eid, tag, start, "end", val FROM (
  SELECT *, ROW_NUMBER() OVER (PARTITION BY eid, tag, start, "end" ORDER BY filed DESC, accn DESC) AS rn
  FROM tag_year)
WHERE rn = 1;
CREATE INDEX temp.ix_tag_latest ON tag_latest(eid, tag, start, "end");

CREATE TEMP TABLE tag_growth AS
SELECT p.eid, p.tag, p."end", cur.val AS latest_val,
       cur.val / pri.val - 1 AS g_overwrite, p.val / p.prior_val - 1 AS g_same_filing
FROM (
  SELECT c.eid, c.tag, c.start, c."end", b.start AS prior_start, b."end" AS prior_end, c.val, b.val AS prior_val,
         -- one row per fiscal year, even where a report tags the same year with two start dates
         ROW_NUMBER() OVER (PARTITION BY c.eid, c.tag, c."end" ORDER BY c.filed DESC, c.accn DESC, c.start, b.start) AS rn
  FROM tag_year AS c
  JOIN tag_year AS b ON b.eid = c.eid AND b.tag = c.tag AND b.accn = c.accn
   AND julianday(c.start) - julianday(b."end") BETWEEN 1 AND 8
  WHERE b.val > 0) AS p
JOIN tag_latest AS cur ON cur.eid = p.eid AND cur.tag = p.tag AND cur.start = p.start       AND cur."end" = p."end"
JOIN tag_latest AS pri ON pri.eid = p.eid AND pri.tag = p.tag AND pri.start = p.prior_start AND pri."end" = p.prior_end
WHERE p.rn = 1 AND pri.val > 0;

-- One tag per issuer: the one with the most comparable years, then the largest amount.
CREATE TABLE replication AS
SELECT eid, tag, pairs, material_pairs, flipped_pairs FROM (
  SELECT eid, tag, COUNT(*) AS pairs,
         SUM(ABS(g_overwrite - g_same_filing) >= 0.01) AS material_pairs,
         SUM(ABS(g_overwrite - g_same_filing) >= 0.01 AND g_overwrite * g_same_filing < 0) AS flipped_pairs,
         ROW_NUMBER() OVER (PARTITION BY eid ORDER BY COUNT(*) DESC, MAX(latest_val) DESC, tag) AS rn
  FROM tag_growth GROUP BY eid, tag)
WHERE rn = 1;

-- The years behind those counts, so a company the main test cannot see still gets a warning.
CREATE TABLE replication_errors AS
SELECT t.eid, t."end", t.g_overwrite, t.g_same_filing
FROM tag_growth AS t JOIN replication AS r USING (eid, tag)
WHERE ABS(t.g_overwrite - t.g_same_filing) >= 0.01;

DROP TABLE temp.tag_growth;
DROP TABLE temp.tag_latest;
DROP TABLE temp.tag_year;
