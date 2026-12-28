import unittest
from datetime import date,timedelta
from pathlib import Path
from collections import Counter
import refresh_activity as a

TODAY=date(2026,12,28)

def calendar(start,end,counts=None,restricted=0):
    counts=counts or {}
    days=[start+timedelta(days=i) for i in range((end-start).days+1)]
    return dict(contributionCalendar=dict(totalContributions=sum(counts.values()), weeks=[dict(contributionDays=[dict(date=d.isoformat(),contributionCount=counts.get(d,0)) for d in days])]),restrictedContributionsCount=restricted)

class AggregateCalendarTest(unittest.TestCase):
    def test_only_aggregate_data(self):
        c=calendar(TODAY,TODAY,{TODAY:8},restricted=6)
        c["commitContributionsByRepository"]=[{"repository":{"name":"PRIVATE_FIXTURE_SECRET"}}]
        values,private=a.extract(c,TODAY,TODAY)
        self.assertEqual(values,{TODAY:8})
        self.assertEqual(private,6)
        self.assertNotIn("PRIVATE_FIXTURE_SECRET",str(values))
        self.assertNotIn("repository",a.QUERY)
        self.assertNotIn("commitContributions",a.QUERY)
    def test_incomplete_or_duplicate_invalid(self):
        c=calendar(TODAY,TODAY)
        c["contributionCalendar"]["weeks"][0]["contributionDays"].clear()
        with self.assertRaises(ValueError): a.extract(c,TODAY,TODAY)
        c=calendar(TODAY,TODAY)
        c["contributionCalendar"]["weeks"]*=2
        with self.assertRaises(ValueError): a.extract(c,TODAY,TODAY)
        c=calendar(TODAY,TODAY,{TODAY:2},restricted=8)
        with self.assertRaises(ValueError): a.extract(c,TODAY,TODAY)
    def test_rolling_year(self):
        periods=[]
        def fetch(token,start,end):
            periods.append((start,end))
            return calendar(start,end,{TODAY:8} if end==TODAY else {},6 if end==TODAY else 0)
        counts,restricted=a.gather("fixture",TODAY,fetch)
        self.assertEqual(periods[0][0],TODAY-timedelta(days=365))
        self.assertEqual(periods[-1][1],TODAY)
        self.assertTrue(all(next_start==end+timedelta(days=1) for (_,end),(next_start,_) in zip(periods,periods[1:])))
        self.assertEqual(len(counts),366)
        self.assertEqual(sum(counts.values()),8)
        self.assertEqual(restricted,6)
    def test_54_week_span_fits_chart(self):
        template=Path("assets/github-activity.svg").read_text(encoding="utf-8")
        for k in range(7):
            end=TODAY+timedelta(days=k)
            output=a.render(template,{},end)
            self.assertTrue(all(float(a.re.search(r'x="([0-9.]+)"',r)[1])+12<947 for r in a.GRID.findall(output)))
    def test_render_preserves_design_and_scopes_label(self):
        template=Path("assets/github-activity.svg").read_text(encoding="utf-8")
        sample={TODAY:9,TODAY-timedelta(days=1):1}
        output=a.render(template,sample,TODAY,includes_private=True)
        self.assertIn("СНИМОК НА 28.12.2026",output)
        self.assertIn("ВКЛАДЫ (ВКЛ. ПРИВАТНЫЕ)",output)
        self.assertIn(".pulse{animation:sweep 6s linear 3;opacity:0}",output)
        self.assertEqual(len(a.GRID.findall(output)),366)
        self.assertEqual(sum("#8de9d7" in s for s in a.GRID.findall(output)),1)
        self.assertEqual(sum("#43b7a5" in s for s in a.GRID.findall(output)),1)
        self.assertEqual(a.render(output,sample,TODAY,includes_private=True),output)
        self.assertIn("ВКЛАДЫ GITHUB",a.render(output,{},TODAY))
        self.assertEqual(a.render(template,{},TODAY).count('fill="#1c2b3b"'),366)

if __name__=="__main__":unittest.main()
