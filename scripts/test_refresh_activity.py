import unittest
from datetime import date,timedelta
from pathlib import Path
from collections import Counter
import refresh_activity as a

TODAY=date(2026,12,28)
def blank():
    return {**{k:[] for k in a.GROUPS},"repositoryContributions":{"pageInfo":{"hasNextPage":False},"nodes":[]}}

def item(n=8,restricted=False):
    return {"occurredAt":"2026-12-28T07:12:00Z","isRestricted":restricted,"commitCount":n}

def group(visibility,items):
    return {"repository":{"visibility":visibility},"contributions":{"pageInfo":{"hasNextPage":False},"nodes":items}}

class TestPublicActivity(unittest.TestCase):
    def test_strict_public_only(self):
        c=blank()
        for key in a.GROUPS:
            c[key]=[group("PRIVATE",[item(900)]),group("INTERNAL",[item(900)]),group("PUBLIC",[item(),item(900,True)])]
        c["repositoryContributions"]["nodes"]=[dict(item(),repository={"visibility":"PUBLIC"}),dict(item(900),repository={"visibility":"PRIVATE"})]
        c["contributionCalendar"]={"totalContributions":99999}
        c["restrictedContributionsCount"]=99999
        self.assertEqual(a.extract(c,TODAY,TODAY),Counter({TODAY:12}))
    def test_truncated_fails_closed(self):
        c=blank(); c[a.GROUPS[0]]=[group("PUBLIC",[item()])]
        c[a.GROUPS[0]][0]["contributions"]["pageInfo"]["hasNextPage"]=True
        with self.assertRaises(ValueError): a.extract(c,TODAY,TODAY)
        c=blank();c[a.GROUPS[0]]=[group("PUBLIC",[])]*a.LIMIT
        with self.assertRaises(ValueError): a.extract(c,TODAY,TODAY)
    def test_window(self):
        periods=[]
        def fetch(token,start,end):
            periods.append((start,end)); return blank()
        a.gather("fixture",TODAY,fetch)
        self.assertEqual(periods[0][0],TODAY-timedelta(days=365))
        self.assertEqual(periods[-1][1],TODAY)
        self.assertTrue(all(next_start==end+timedelta(days=1) for (_,end),(next_start,_) in zip(periods,periods[1:])))
        self.assertEqual(sum((end-start).days+1 for start,end in periods),366)
    def test_54_week_span_fits_chart(self):
        template=Path("assets/github-activity.svg").read_text(encoding="utf-8")
        # Sunday day following a Saturday start (54 columns).
        for k in range(7):
            end=TODAY+timedelta(days=k)
            output=a.render(template,{},end)
            self.assertTrue(all(float(a.re.search(r'x="([0-9.]+)"',r)[1])+12<947 for r in a.GRID.findall(output)))
    def test_render_preserves_design_and_rolls(self):
        template=Path("assets/github-activity.svg").read_text(encoding="utf-8")
        output=a.render(template,{TODAY:9,TODAY-timedelta(days=1):1},TODAY)
        self.assertIn("СНИМОК НА 28.12.2026",output)
        self.assertIn(".pulse{animation:sweep 6s linear 3;opacity:0}",output)
        self.assertEqual(len(a.GRID.findall(output)),366)
        self.assertEqual(sum("#8de9d7" in s for s in a.GRID.findall(output)),1)
        self.assertEqual(sum("#43b7a5" in s for s in a.GRID.findall(output)),1)
        self.assertEqual(a.render(output,{TODAY:9,TODAY-timedelta(days=1):1},TODAY),output)
        self.assertEqual(a.render(template,{},TODAY).count('fill="#1c2b3b"'),366)

if __name__=="__main__":unittest.main()
