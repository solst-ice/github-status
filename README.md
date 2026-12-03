# GitHub uptime record

**Live page: <https://solst-ice.github.io/github-status/>**

A single static page that charts GitHub's reliability from its own status page:

- **Incidents declared** per month, by severity (back to 2010)
- **Hours with an open incident** per month, by severity (back to 2010)
- **Uptime by service** (Actions, Git Operations, API Requests, …) using GitHub's own formula (from 2020)

The trend charts cover the last 12 months, 5 years, 10 years or all time, and mark the day
Microsoft completed its acquisition of GitHub (26 October 2018).

Unofficial, not affiliated with GitHub. All numbers are self-reported by GitHub on
[githubstatus.com](https://www.githubstatus.com/history).

## Files

| File | What it is |
|---|---|
| `index.html` | The whole page: markup, styles and chart code. No build step, no dependencies. |
| `data.json` | The dataset the page loads. Generated, one record per line so diffs stay readable. |
| `scripts/fetch_data.py` | Builds `data.json` from githubstatus.com. Python 3 standard library only. |
| `.github/workflows/pages.yml` | Refreshes `data.json` daily and keeps GitHub Pages up to date. |

## Hosting on GitHub Pages

In the repository: **Settings → Pages → Build and deployment**, then pick either source.

- **Deploy from a branch** (`main`, `/ (root)`): the simplest. GitHub serves `index.html`
  and `data.json` straight from the branch, and the page is live a minute after you save.
- **GitHub Actions**: the workflow's deploy job publishes just `index.html` and `data.json`.
  After switching it on, run the workflow once from the **Actions** tab to publish.

Either way the workflow refreshes `data.json` once a day and commits it, so the page stays
current. `.nojekyll` tells Pages to serve the files as they are.

## Running locally

The page fetches `data.json`, so it needs a web server rather than a `file://` URL:

```bash
python3 -m http.server 8000
```

Then open <http://localhost:8000>.

## Refreshing the data

```bash
python3 scripts/fetch_data.py          # re-fetch the last 6 months and merge (about 25 requests)
python3 scripts/fetch_data.py --full   # rebuild everything since 2010 (about 450 requests, a few minutes)
```

The script reads two public JSON endpoints that back the status page:

- `/history.json?page=N` — the incident list, three months per page
- `/uptime/<component id>.json?page=N` — per-service daily partial and major outage seconds

## How the numbers are computed

- **Incidents** are counted in the period they started. Scheduled maintenance is excluded.
- **Hours with an open incident** is the union of incident windows (first post to resolution),
  so overlapping incidents are not double counted. Each minute is attributed to the highest
  severity open at that moment.
- **Uptime by service** is `1 − (major outage + 0.3 × partial outage) / elapsed time`, the
  formula Statuspage uses for the figures on githubstatus.com/uptime. Degraded performance
  does not count against it.

Known limits:

- Incidents before 2019 were imported from GitHub's earlier status site without an end time;
  their length is taken from the first and last update in the incident log.
- Incidents GitHub posted retroactively have no length and add to counts only.
- Service tags come from GitHub. Roughly a third of incidents since 2020 name no service, so
  they appear under "All of GitHub" but under no individual service.
