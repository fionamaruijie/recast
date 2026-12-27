def test_workpapers(site):
    rows=site['queue']
    assert len(rows)==98
    for r in rows:
        assert r['revenue_delta_usd']==int(r['latest_revenue_usd'])-int(r['revenue_in_report_usd'])
        assert r['report'] in r['old_filing_url'] and r['latest_report'] in r['new_filing_url']
        assert r['latest_prior_report'] in r['denominator_filing_url']
    leads=[r for r in rows if r['note_url']]
    assert len(leads)==8 and all(r['decision']=='HOLD' and not r['historical_display_only'] for r in leads)
    assert sum('Insurance transition' in r['evidence_note'] for r in leads)==5
    fis=next(r for r in leads if r['ticker']=='FIS')
    assert fis['gross_profit_delta_usd']==-42000000 and fis['pretax_delta_usd']==''
    assert all(not r['historical_display_only'] for r in rows if r['at_least_one_point']=='yes')
