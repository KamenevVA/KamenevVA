"""Refresh the rolling year of explicitly public GitHub contributions."""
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
LIMIT = 25
# Explicitly grouped contributions. Never read aggregate contributionCalendar:
# anonymized private contributions can appear there even for a public viewer.
GROUPS = (
    "commitContributionsByRepository", "issueContributionsByRepository",
    "pullRequestContributionsByRepository", "pullRequestReviewContributionsByRepository",
)
QUERY = """
query($login:String!, $from:DateTime!, $to:DateTime!) {
 user(login:$login) { login contributionsCollection(from:$from,to:$to) {
  commitContributionsByRepository(maxRepositories:25) {
   repository { visibility }
   contributions(first:100) { pageInfo { hasNextPage } nodes { occurredAt isRestricted commitCount } }
  }
  issueContributionsByRepository(maxRepositories:25) {
   repository { visibility }
   contributions(first:100) { pageInfo { hasNextPage } nodes { occurredAt isRestricted } }
  }
  pullRequestContributionsByRepository(maxRepositories:25) {
   repository { visibility }
   contributions(first:100) { pageInfo { hasNextPage } nodes { occurredAt isRestricted } }
  }
  pullRequestReviewContributionsByRepository(maxRepositories:25) {
   repository { visibility }
   contributions(first:100) { pageInfo { hasNextPage } nodes { occurredAt isRestricted } }
  }
  repositoryContributions(first:100) {
   pageInfo { hasNextPage }
   nodes { occurredAt isRestricted repository { visibility } }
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


def nodes(connection):
    if connection["pageInfo"]["hasNextPage"] is not False:
        raise ValueError("truncated contributions; previous SVG preserved")
    return connection["nodes"]


def public(repo):
    return repo is not None and repo.get("visibility") == "PUBLIC"


def add(result, item, start, end, commit=False):
    if item.get("isRestricted") is not False:
        return
    stamp = datetime.fromisoformat(item["occurredAt"].replace("Z","+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("missing timezone")
    day = stamp.astimezone(timezone.utc).date()
    if not start <= day <= end:
        raise ValueError("contribution outside query window")
    amount = item["commitCount"] if commit else 1
    if type(amount) is not int or amount < 0:
        raise ValueError("invalid contribution count")
    result[day] += amount


def extract(collection, start, end):
    """Return counts only for explicit PUBLIC repository records."""
    result = Counter()
    for key in GROUPS:
        groups = collection[key]
        if len(groups) >= LIMIT:
            raise ValueError("repository limit reached; previous SVG preserved")
        for group in groups:
            if not public(group.get("repository")):
                continue
            for item in nodes(group["contributions"]):
                add(result, item, start, end, commit=key==GROUPS[0])
    for item in nodes(collection["repositoryContributions"]):
        if public(item.get("repository")):
            add(result, item, start, end)
    return result


def gather(token, today, fetch=query_period):
    start = today - timedelta(days=365)
    result = Counter()
    # Bounded disjoint 31-day periods prevent daily commit lists truncating.
    while start <= today:
        end = min(start + timedelta(days=30), today)
        result.update(extract(fetch(token,start,end),start,end))
        start = end + timedelta(days=1)
    return result


def fmt(number):
    return f"{number:.2f}".rstrip("0").rstrip(".")


def render(template, counts, today):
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
    ET.fromstring(output)
    if len(GRID.findall(output))!=366:
        raise ValueError("incorrect number of dates")
    return output


def main():
    today=datetime.now(timezone.utc).date()
    path=Path("assets/github-activity.svg")
    old=path.read_text(encoding="utf-8")
    new=render(old,gather(os.environ["GH_TOKEN"],today),today)
    if "--check" not in sys.argv and new!=old:
        tmp=path.with_suffix(".svg.tmp")
        tmp.write_text(new,encoding="utf-8")
        tmp.replace(path)
    print("Validated rolling-year public contribution SVG (366 dates).")


if __name__=="__main__":
    try:
        main()
    except Exception:
        sys.exit("Refresh failed; existing image retained. No partial data published.")
