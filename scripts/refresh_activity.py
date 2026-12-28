"""Refresh the rolling GitHub activity calendar, including anonymous private totals."""
from datetime import date, datetime, timedelta, timezone
from collections import Counter
import json
import os
from pathlib import Path
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET

LOGIN = "KamenevVA"
# Request only the official aggregate calendar and anonymous restricted total.
# Never ask GitHub for repository names, commits, organizations or private details.
QUERY = """
query($login:String!, $from:DateTime!, $to:DateTime!) {
 user(login:$login) { login contributionsCollection(from:$from,to:$to) {
  restrictedContributionsCount
  contributionCalendar {
   totalContributions
   weeks { contributionDays { date contributionCount } }
  }
 }}
}
"""
PALETTE = ("#1c2b3b", "#43b7a5", "#8de9d7")
GRID = re.compile(r'<rect x="[^"]+" y="[^"]+" width="12" height="11" rx="2" fill="#[0-9a-f]{6}"/>')
DATE_LABEL = re.compile(r"СНИМОК НА \d{2}\.\d{2}\.\d{4}")
AXIS_LABEL = re.compile(r'(<text x="(?:70|283|505|727|946)" y="217"(?: text-anchor="end")?>)[^<]*(</text>)')
MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()


def query_period(token, start, end):
    end_time = datetime.combine(end, datetime.max.time().replace(microsecond=0), tzinfo=timezone.utc)
    end_time = min(end_time, datetime.now(timezone.utc).replace(microsecond=0))
    variables = {"login": LOGIN, "from": start.isoformat()+"T00:00:00Z",
                 "to": end_time.isoformat().replace("+00:00","Z")}
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": QUERY, "variables": variables}).encode(),
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json",
                 "Accept": "application/vnd.github+json", "User-Agent": "profile-public-activity"},
    )
    try:
        # Do not log headers, bodies, contribution records or API errors.
        with urllib.request.urlopen(req, timeout=30) as reply:
            result = json.load(reply)
        if result.get("errors"):
            raise ValueError("GraphQL returned errors")
        user = result["data"]["user"]
        if user["login"].casefold() != LOGIN.casefold():
            raise ValueError("wrong account")
        return user["contributionsCollection"]
    except Exception:
        raise RuntimeError("GitHub contribution query failed; previous SVG preserved") from None


def extract(collection, start, end):
    """Validate a complete window of counts from the official aggregate calendar."""
    calendar = collection["contributionCalendar"]
    restricted = collection["restrictedContributionsCount"]
    total = calendar["totalContributions"]
    if any(type(n) is not int or n < 0 for n in (restricted,total)) or restricted > total:
        raise ValueError("invalid totals")
    result = Counter()
    seen = set()
    for week in calendar["weeks"]:
        for item in week["contributionDays"]:
            day = date.fromisoformat(item["date"])
            if not start <= day <= end:
                continue
            if day in seen:
                raise ValueError("duplicate date")
            seen.add(day)
            n = item["contributionCount"]
            if type(n) is not int or n < 0:
                raise ValueError("invalid daily count")
            result[day] = n
    expected = {start+timedelta(days=i) for i in range((end-start).days+1)}
    if seen != expected or sum(result.values()) != total:
        raise ValueError("incomplete or inconsistent calendar")
    return result,restricted


def gather(token, today, fetch=query_period):
    start = today - timedelta(days=365)
    result = Counter()
    total_restricted = 0
    # Bounded disjoint 31-day periods prevent range truncation.
    while start <= today:
        end = min(start + timedelta(days=30), today)
        counts, restricted = extract(fetch(token,start,end),start,end)
        result.update(counts)
        total_restricted += restricted
        start = end + timedelta(days=1)
    return result,total_restricted


def fmt(number):
    return f"{number:.2f}".rstrip("0").rstrip(".")


def render(template, counts, today, includes_private=False):
    start = today - timedelta(days=365)
    original = list(GRID.finditer(template))
    if not original:
        raise ValueError("unexpected template")
    # Keep the entire original palette, dimensions, type, CSS and pulse.
    # A Sunday-first rolling grid may span 53 or 54 weeks; preserve width.
    first_week = start - timedelta(days=(start.weekday()+1)%7)
    last_col = (today-first_week).days//7
    step = (929.8-64)/last_col
    rects = []
    for i in range(366):
        day = start + timedelta(days=i)
        col,row = divmod((day-first_week).days,7)
        n = counts.get(day,0)
        color = PALETTE[min(n,2)]
        rects.append(f'<rect x="{fmt(64+step*col)}" y="{87+14*row}" width="12" height="11" rx="2" fill="{color}"/>')
    # Preserve all surrounding SVG bytes. The old grid consists of rects only.
    old_block = template[original[0].start():original[-1].end()]
    if GRID.sub("",old_block).strip():
        raise ValueError("unexpected grid content")
    output = template[:original[0].start()]+"\n".join(rects)+template[original[-1].end():]
    output,n = DATE_LABEL.subn("СНИМОК НА "+today.strftime("%d.%m.%Y"),output)
    if n != 1:
        raise ValueError("missing date label")
    labels = [start + timedelta(days=round(i*365/4)) for i in range(5)]
    i = iter(range(5))
    def axis(m):
        j=next(i)
        d=labels[j]; name=MONTHS[d.month-1]
        if j in (0,4):name+=f" ’{d.year%100:02d}"
        return m[1]+name+m[2]
    output,n=AXIS_LABEL.subn(axis,output)
    if n!=5:
        raise ValueError("missing axis labels")
    # Replace labels, not the artwork; do not identify any private repository.
    output=output.replace('<title id="t">Публичная активность GitHub</title>', '<title id="t">Активность GitHub</title>')
    output=output.replace('над сеткой публичных вкладов.', 'над сеткой вкладов GitHub, включая анонимные приватные итоги, если они доступны.')
    output,n=re.subn(r'ПУБЛИЧНЫЕ ВКЛАДЫ|ВКЛАДЫ \(ВКЛ\. ПРИВАТНЫЕ\)|ВКЛАДЫ GITHUB', 'ВКЛАДЫ (ВКЛ. ПРИВАТНЫЕ)' if includes_private else 'ВКЛАДЫ GITHUB', output)
    if n!=1:
        raise ValueError("missing contribution label")
    ET.fromstring(output)
    if len(GRID.findall(output))!=366:
        raise ValueError("incorrect number of dates")
    return output


def main():
    today=datetime.now(timezone.utc).date()
    path=Path("assets/github-activity.svg")
    old=path.read_text(encoding="utf-8")
    counts,restricted=gather(os.environ["GH_TOKEN"],today)
    new=render(old,counts,today,includes_private=restricted>0)
    if "--check" in sys.argv and restricted==0:
        raise ValueError("No anonymous private totals available for verification")
    if "--check" not in sys.argv and new!=old:
        tmp=path.with_suffix(".svg.tmp")
        tmp.write_text(new,encoding="utf-8")
        tmp.replace(path)
    print("Validated aggregate activity SVG (366 dates); anonymous private totals included: "+("yes" if restricted>0 else "no"))


if __name__=="__main__":
    try:
        main()
    except Exception:
        sys.exit("Refresh failed; existing image retained. No partial data published.")
