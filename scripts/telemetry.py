#!/usr/bin/env python3
"""Render telemetry.svg for the profile README from live GitHub data.

Run by .github/workflows/telemetry.yml every day. Uses only the standard library.

    GITHUB_TOKEN=... python3 scripts/telemetry.py --user <login> --out telemetry.svg
    python3 scripts/telemetry.py --placeholder --out telemetry.svg
"""
import argparse
import datetime as dt
import json
import os
import urllib.request

BG, LINE, LINE2, DIM = "#0a0a0a", "#1f1f1f", "#333333", "#1b1b1b"
ACC, TXT, MUT, MUT2 = "#ff5b1f", "#ededed", "#7c7c7c", "#4a4a4a"
MONO = "ui-monospace,SFMono-Regular,Menlo,Consolas,'Liberation Mono',monospace"
LANG_SHADES = [ACC, "#ededed", "#a8a8a8", "#6a6a6a", "#444444", "#2c2c2c"]

FONT = {
    "0": ["01110", "10001", "10011", "10101", "11001", "10001", "01110"],
    "1": ["00100", "01100", "00100", "00100", "00100", "00100", "01110"],
    "2": ["01110", "10001", "00001", "00010", "00100", "01000", "11111"],
    "3": ["11110", "00001", "00001", "01110", "00001", "00001", "11110"],
    "4": ["00010", "00110", "01010", "10010", "11111", "00010", "00010"],
    "5": ["11111", "10000", "11110", "00001", "00001", "10001", "01110"],
    "6": ["00110", "01000", "10000", "11110", "10001", "10001", "01110"],
    "7": ["11111", "00001", "00010", "00100", "01000", "01000", "01000"],
    "8": ["01110", "10001", "10001", "01110", "10001", "10001", "01110"],
    "9": ["01110", "10001", "10001", "01111", "00001", "00010", "01100"],
    "-": ["00000", "00000", "00000", "11111", "00000", "00000", "00000"],
}

QUERY = """
query($login: String!, $after: String) {
  user(login: $login) {
    followers { totalCount }
    repositories(ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC, first: 100, after: $after) {
      totalCount
      pageInfo { hasNextPage endCursor }
      nodes {
        stargazerCount
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges { size node { name } }
        }
      }
    }
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks { contributionDays { contributionCount date } }
      }
    }
  }
}
"""


def query(login, token, after=None):
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": QUERY, "variables": {"login": login, "after": after}}).encode(),
        headers={"Authorization": f"bearer {token}", "Content-Type": "application/json",
                 "User-Agent": "profile-telemetry"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        payload = json.load(r)
    if payload.get("errors"):
        raise SystemExit(f"GitHub API error: {payload['errors']}")
    u = (payload.get("data") or {}).get("user")
    if not u:
        raise SystemExit(f"GitHub user {login!r} not found")
    return u


def fetch(login, token):
    u = query(login, token)
    repos = u["repositories"]
    cal = u["contributionsCollection"]["contributionCalendar"]
    nodes, page = list(repos["nodes"]), repos["pageInfo"]
    while page["hasNextPage"]:          # more than 100 public repos
        more = query(login, token, page["endCursor"])["repositories"]
        nodes += more["nodes"]
        page = more["pageInfo"]

    langs = {}
    for node in nodes:
        for e in node["languages"]["edges"]:
            langs[e["node"]["name"]] = langs.get(e["node"]["name"], 0) + e["size"]
    total = sum(langs.values()) or 1
    ranked = sorted(langs.items(), key=lambda kv: -kv[1])
    top = [(n, s / total * 100) for n, s in ranked[:5]]
    rest = sum(s for _, s in ranked[5:]) / total * 100
    if rest >= .5:
        top.append(("Other", rest))

    today = dt.date.today().isoformat()
    days = [d for w in cal["weeks"] for d in w["contributionDays"] if d["date"] <= today]
    counts = [d["contributionCount"] for d in days]
    best = run = 0
    for c in counts:
        run = run + 1 if c else 0
        best = max(best, run)
    cur, i = 0, len(counts) - 1
    if i >= 0 and counts[i] == 0:   # today may simply not have activity yet
        i -= 1
    while i >= 0 and counts[i]:
        cur, i = cur + 1, i - 1

    weeks = [sum(d["contributionCount"] for d in w["contributionDays"]) for w in cal["weeks"]][-52:]
    return {
        "contributions": cal["totalContributions"],
        "repos": repos["totalCount"],
        "stars": sum(n["stargazerCount"] for n in nodes),
        "followers": u["followers"]["totalCount"],
        "current_streak": cur,
        "best_streak": best,
        "weeks": weeks,
        "languages": top,
        "synced": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"),
    }


def t(x, y, s, size=13, fill=TXT, weight=400, anchor="start", ls=0, extra=""):
    return (f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" font-weight="{weight}" '
            f'text-anchor="{anchor}" letter-spacing="{ls}" {extra}>{s}</text>')


def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def legend_rows(langs, x0, x_max):
    """Lay legend items left to right, wrapping to a new row instead of overflowing."""
    rows, row, x = [], [], x0
    for i, (name, pct) in enumerate(langs):
        label = f"{name} {pct:.0f}%"
        w = 14 + len(label) * 7.5
        if row and x + w > x_max:
            rows.append(row)
            row, x = [], x0
        row.append((i, label, x))
        x += w + 22
    if row:
        rows.append(row)
    return rows


def render(d):
    live = d is not None
    W = 900
    langs = d["languages"] if live else []
    rows = legend_rows(langs, 46, W - 46)
    H = 430 + max(0, len(rows) - 1) * 22
    b = f'<rect x=".5" y=".5" width="{W-1}" height="{H-1}" rx="6" fill="{BG}" stroke="{LINE}"/>'
    for x, y, dx, dy in [(14, 14, 1, 1), (W-14, 14, -1, 1), (14, H-14, 1, -1), (W-14, H-14, -1, -1)]:
        b += f'<path d="M{x} {y+dy*14}V{y}H{x+dx*14}" fill="none" stroke="{MUT2}" stroke-width="1.5"/>'
    b += t(40, 48, f'<tspan fill="{ACC}">04</tspan>  /  TELEMETRY', 12, MUT, 600, ls=2.5)
    status = f"LIVE  ·  SYNCED {d['synced']}" if live else "AWAITING FIRST SYNC"
    b += f'<rect class="blink" x="{W-40-len(status)*9.4-16}" y="40" width="8" height="8" fill="{ACC}"/>'
    b += t(W-40, 48, status, 12, MUT, 400, "end", 2)
    b += f'<path d="M40 66H{W-40}" stroke="{LINE}"/>'

    # dot-matrix contribution count
    num = f"{d['contributions']}" if live else "----"
    cols = len(num) * 6 - 1
    p = min(11, 340 / cols)               # shrink long numbers so they stay left of the divider
    r, x0, y0 = p * .36, 52, 104 + (11 - p) * 3
    b += (f'<defs><pattern id="dm" x="{x0-p/2}" y="{y0-p/2}" width="{p}" height="{p}" patternUnits="userSpaceOnUse">'
          f'<circle cx="{p/2}" cy="{p/2}" r="{r}" fill="{DIM}"/></pattern></defs>'
          f'<rect x="{x0-p/2}" y="{y0-p/2}" width="{cols*p}" height="{7*p}" fill="url(#dm)"/>')
    for i, ch in enumerate(num):
        for row, bits in enumerate(FONT[ch]):
            for k, bit in enumerate(bits):
                if bit == "1":
                    col = i * 6 + k
                    b += (f'<circle class="on" style="animation-delay:{.2 + col*.04:.2f}s" cx="{x0 + col*p}" '
                          f'cy="{y0 + row*p}" r="{r}" fill="{TXT if live else MUT2}"/>')
    b += t(46, 208, "CONTRIBUTIONS  ·  LAST 12 MONTHS", 11, MUT, 600, ls=2.5)

    # stat grid
    b += f'<path d="M430 92V214" stroke="{LINE}"/>'
    stats = [("PUBLIC REPOS", "repos"), ("STARS EARNED", "stars"),
             ("CURRENT STREAK", "current_streak"), ("BEST STREAK", "best_streak")]
    for i, (label, key) in enumerate(stats):
        x, y = 466 + (i % 2) * 210, 112 + (i // 2) * 62
        val = d[key] if live else "—"
        unit = (" day" if val == 1 else " days") if live and "streak" in key else ""
        b += (t(x, y, label, 11, MUT, 600, ls=2.5)
              + t(x, y + 30, f'{esc(val)}<tspan fill="{MUT}" font-size="13" font-weight="400">{unit}</tspan>',
                  24, ACC if i == 2 and live else TXT, 700))

    # weekly activity
    b += f'<path d="M40 236H{W-40}" stroke="{LINE}"/>'
    b += t(46, 262, "WEEKLY ACTIVITY  ·  52 WEEKS", 11, MUT, 600, ls=2.5)
    weeks = (d["weeks"] if live else []) or [0] * 52
    peak = max(weeks) or 1
    slot = (W - 92) / len(weeks)
    base = 330
    b += f'<path d="M46 {base+.5}H{W-46}" stroke="{LINE2}"/>'
    for i, v in enumerate(weeks):
        h = max(2, v / peak * 52)
        x = 46 + i * slot + 2
        last = i == len(weeks) - 1
        fill = ACC if last and live else ("#5a5a5a" if live else DIM)
        b += (f'<rect class="grow" style="animation-delay:{.3 + i*.015:.2f}s" x="{x:.1f}" y="{base-h:.1f}" '
              f'width="{slot-4:.1f}" height="{h:.1f}" fill="{fill}"/>')
    b += (f'<rect x="46" y="{base-56}" width="{slot:.1f}" height="56" fill="{ACC}" opacity=".08">'
          f'<animate attributeName="x" from="46" to="{W-46-slot:.1f}" dur="8s" repeatCount="indefinite"/></rect>')
    if live:
        b += t(W-46, 262, f"peak {peak} / week", 11, MUT2, 400, "end")

    # languages
    b += t(46, 368, "LANGUAGES  ·  BY CODE SIZE", 11, MUT, 600, ls=2.5)
    x, bw = 46.0, W - 92
    if langs:
        for i, (_, pct) in enumerate(langs):
            w = bw * pct / 100
            b += f'<rect x="{x:.1f}" y="380" width="{max(w-2, 1):.1f}" height="8" fill="{LANG_SHADES[i]}"/>'
            x += w
        for r_i, row in enumerate(rows):
            y = 408 + r_i * 22
            for i, label, lx in row:
                b += (f'<rect x="{lx:.0f}" y="{y-8}" width="8" height="8" fill="{LANG_SHADES[i]}"/>'
                      + t(f"{lx+14:.0f}", y, esc(label), 12, TXT))
    else:
        b += f'<rect x="46" y="380" width="{bw}" height="8" fill="{DIM}"/>'
        b += t(46, 408, "no public code yet" if live else "updates daily via GitHub Actions", 12, MUT2)

    label = ("Live GitHub telemetry: " + (
        f"{d['contributions']} contributions in the last 12 months, {d['repos']} public repos, "
        f"{d['stars']} stars, current streak {d['current_streak']} days, best streak {d['best_streak']} days. "
        "Top languages: " + ", ".join(f"{n} {p:.0f}%" for n, p in d["languages"]) + "."
        if live else "awaiting first sync."))
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-label="{esc(label)}">
<title>{esc(label)}</title>
<style>
text{{font-family:{MONO}}}
.on{{opacity:0;animation:on .3s ease-out forwards}}
.grow{{transform-box:fill-box;transform-origin:bottom;transform:scaleY(0);animation:grow .5s ease-out forwards}}
.blink{{animation:blink 1.1s steps(1) infinite}}
@keyframes on{{to{{opacity:1}}}}
@keyframes grow{{to{{transform:scaleY(1)}}}}
@keyframes blink{{50%{{opacity:0}}}}
@media (prefers-reduced-motion:reduce){{*{{animation:none!important;opacity:1!important;transform:none!important}}}}
</style>
{b}
</svg>
'''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--user", default=os.environ.get("GITHUB_REPOSITORY_OWNER"))
    ap.add_argument("--out", default="telemetry.svg")
    ap.add_argument("--placeholder", action="store_true", help="render the empty pre-sync state")
    ap.add_argument("--data", help="render from a saved JSON file instead of the API (for local previews)")
    a = ap.parse_args()
    if a.placeholder:
        data = None
    elif a.data:
        with open(a.data) as f:
            data = json.load(f)
    else:
        token = os.environ.get("GITHUB_TOKEN")
        if not (a.user and token):
            raise SystemExit("need --user and GITHUB_TOKEN")
        data = fetch(a.user, token)
    with open(a.out, "w") as f:
        f.write(render(data))
    print("wrote", a.out)


if __name__ == "__main__":
    main()
