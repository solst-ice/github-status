#!/usr/bin/env python3
"""Build data.json for the GitHub uptime page from githubstatus.com.

Two public JSON endpoints behind the status page are used (no auth, stdlib only):

  /history.json?page=N        incidents, three months per page, back to 2010
  /uptime/<id>.json?page=N    per-service daily partial/major outage seconds

Usage:
  python3 scripts/fetch_data.py            # refresh the most recent months, merge into data.json
  python3 scripts/fetch_data.py --full     # rebuild everything from scratch (~500 requests)
"""

import argparse
import calendar
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

BASE = "https://www.githubstatus.com"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data.json")
USER_AGENT = "github-uptime-chart/1.0 (static data refresh)"
DELAY = 0.35            # seconds between requests
FIRST_YEAR = 2010       # the incident history starts in February 2010
UPTIME_FIRST_YEAR = 2018  # no service has recorded outage time before 2018
RECENT_PAGES = 2        # pages re-fetched on an incremental run (2 pages = 6 months)

MONTHS = {name: i for i, name in enumerate(calendar.month_name) if name}
MON3 = {name[:3]: i for name, i in MONTHS.items()}
TAG = re.compile(r"<[^>]+>")
STAMP = re.compile(
    r"^(\w{3}) (\d+), (\d+):(\d+)(?: - (?:(\w{3}) (\d+), )?(\d+):(\d+))? UTC$"
)
UPDATE_TIME = re.compile(r"<strong>(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)</strong>")

_last_request = 0.0


def get(path):
    """GET a JSON document, politely: fixed spacing, backoff on 429 / 5xx."""
    global _last_request
    url = BASE + path
    for attempt in range(6):
        wait = DELAY - (time.time() - _last_request)
        if wait > 0:
            time.sleep(wait)
        _last_request = time.time()
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as err:
            if err.code not in (420, 429, 500, 502, 503, 504):
                raise
            retry_after = err.headers.get("Retry-After", "")
            pause = int(retry_after) if retry_after.isdigit() else 5 * 2 ** attempt
        except (urllib.error.URLError, TimeoutError):
            pause = 5 * 2 ** attempt
        print(f"  retrying {path} in {pause}s", file=sys.stderr)
        time.sleep(min(pause, 300))
    raise RuntimeError(f"gave up on {url}")


def minutes(when):
    """datetime (UTC, naive) -> minutes since the Unix epoch."""
    return int(calendar.timegm(when.timetuple()) // 60)


def parse_incident(raw, year):
    """One entry of history.json -> (start_minute, duration_minutes or None if ongoing)."""
    stamp = TAG.sub("", raw["timestamp"]).strip()
    match = STAMP.match(stamp)
    if not match:
        raise ValueError(f"unrecognised timestamp {stamp!r} on incident {raw['code']}")
    mon, day, hour, minute, end_mon, end_day, end_hour, end_minute = match.groups()
    start = dt.datetime(year, MON3[mon], int(day), int(hour), int(minute))
    if end_hour is None:
        return minutes(start), None  # still open
    if end_mon:
        end_year = year + 1 if MON3[end_mon] < MON3[mon] else year
        end = dt.datetime(end_year, MON3[end_mon], int(end_day), int(end_hour), int(end_minute))
    else:
        end = dt.datetime(year, MON3[mon], int(day), int(end_hour), int(end_minute))
    duration = minutes(end) - minutes(start)
    if duration <= 0:
        # Incidents imported from GitHub's pre-2019 status site carry no end time,
        # but their update log does: use first update -> last update.
        stamps = UPDATE_TIME.findall(raw.get("message") or "")
        if len(stamps) > 1:
            times = [dt.datetime.strptime(s, "%Y-%m-%d %H:%M:%S") for s in stamps]
            duration = minutes(max(times)) - minutes(min(times))
    return minutes(start), max(duration, 0)


def fetch_history(pages):
    """Return {id: incident} from the newest `pages` history pages (None = all, back to 2010)."""
    incidents = {}
    page = 0
    while pages is None or page < pages:
        page += 1
        doc = get(f"/history.json?page={page}")
        years = []
        for month in doc["months"]:
            years.append(month["year"])
            for raw in month["incidents"]:
                start, duration = parse_incident(raw, month["year"])
                incidents[raw["code"]] = {
                    "id": raw["code"],
                    "name": " ".join(raw["name"].split()),
                    "impact": raw["impact"],
                    "start": start,
                    "minutes": duration,
                }
        print(f"history page {page}: {doc['months'][-1]['name']} {years[-1]} "
              f"({len(incidents)} incidents so far)")
        if not years or min(years) < FIRST_YEAR:
            break
    return incidents


def fetch_components():
    doc = get("/api/v2/components.json")
    out = []
    for comp in sorted(doc["components"], key=lambda c: c["position"]):
        if comp.get("group") or comp["name"].startswith("Visit www.githubstatus.com"):
            continue
        out.append({"id": comp["id"], "name": comp["name"], "since": comp.get("start_date")})
    return out


def fetch_uptime(component, pages):
    """Return ({day: [partial_s, major_s]}, {incident_id, ...}, covered_month_prefixes)."""
    days, incident_ids, covered = {}, set(), set()
    page = 0
    while pages is None or page < pages:
        page += 1
        doc = get(f"/uptime/{component['id']}.json?page={page}")
        years = []
        for month in doc["months"]:
            years.append(month["year"])
            covered.add(f"{month['year']}-{MONTHS[month['name']]:02d}")
            for day in month["days"]:
                if "date" not in day:
                    continue  # future days of the current month
                for event in day.get("events", []):
                    incident_ids.add(event["code"])
                partial, major = int(day.get("p", 0)), int(day.get("m", 0))
                if partial or major:
                    days[day["date"][:10]] = [partial, major]
        if not years or min(years) <= UPTIME_FIRST_YEAR:
            break
        since = component.get("since")
        if since and f"{min(years)}-01" <= since[:7]:
            break
    print(f"uptime {component['name']}: {page} pages, {len(days)} days with outage time")
    return days, incident_ids, covered


def dump(data):
    """Write data.json with one record per line so daily diffs stay readable."""
    compact = lambda value: json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    lines = ["{"]
    lines.append(f'"generated_at":{compact(data["generated_at"])},')
    lines.append(f'"source":{compact(data["source"])},')
    lines.append('"components":[')
    lines.append(",\n".join(compact(c) for c in data["components"]))
    lines.append("],")
    lines.append('"uptime":{')
    lines.append(",\n".join(
        f"{compact(name)}:{compact(dict(sorted(days.items())))}"
        for name, days in data["uptime"].items()))
    lines.append("},")
    lines.append('"incidents":[')
    lines.append(",\n".join(compact(i) for i in data["incidents"]))
    lines.append("]")
    lines.append("}")
    with open(OUT, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--full", action="store_true", help="rebuild all history from scratch")
    args = parser.parse_args()

    previous = None
    if not args.full and os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as handle:
            previous = json.load(handle)
    full = previous is None
    pages = None if full else RECENT_PAGES
    print("full rebuild" if full else f"incremental refresh ({RECENT_PAGES} pages per endpoint)")

    components = fetch_components()
    names = [c["name"] for c in components]

    incidents = {} if full else {i["id"]: i for i in previous["incidents"]}
    fresh = fetch_history(pages)
    if not full:
        # Drop previously stored incidents from the re-fetched window that no longer exist.
        window_start = min((i["start"] for i in fresh.values()), default=None)
        if window_start is not None:
            incidents = {k: v for k, v in incidents.items()
                         if v["start"] < window_start or k in fresh}
    for key, incident in fresh.items():
        incident["services"] = incidents.get(key, {}).get("services", [])
        incidents[key] = incident

    uptime = {} if full else dict(previous["uptime"])
    for component in components:
        days, ids, covered = fetch_uptime(component, pages)
        kept = {day: v for day, v in uptime.get(component["name"], {}).items()
                if day[:7] not in covered}
        kept.update(days)
        uptime[component["name"]] = kept
        for incident_id in ids:
            incident = incidents.get(incident_id)
            if incident is not None and component["name"] not in incident["services"]:
                incident["services"].append(component["name"])

    ordered = sorted(incidents.values(), key=lambda i: (i["start"], i["id"]))
    for incident in ordered:
        incident["services"] = sorted(incident["services"], key=names.index)

    dump({
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": BASE,
        "components": [{"name": c["name"], "since": c["since"]} for c in components],
        "uptime": {name: uptime.get(name, {}) for name in names},
        "incidents": ordered,
    })
    print(f"wrote {OUT}: {len(ordered)} incidents, {len(names)} services")


if __name__ == "__main__":
    main()
