"""IntentRadar: Local-first Buying-Intent & Pain-Point Finder (CLI + Web UI)."""

from __future__ import annotations

import argparse
import csv
import html
import json
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HN_BASE = "https://hacker-news.firebaseio.com/v0"
GH_API = "https://api.github.com/search/issues"

INTENT_RULES: list[tuple[str, re.Pattern[str], int]] = [
    ("willing_to_pay", re.compile(r"\b(willing to pay|would pay|happy to pay|budget|pricing|paid tool)\b", re.I), 35),
    ("looking_for_tool", re.compile(r"\b(looking for a tool|any tool for|recommend a|recommendation for|need a tool|looking for an? app)\b", re.I), 25),
    ("alternative_to", re.compile(r"\b(alternative to|cheaper than|replacing|migrate from|switched from)\b", re.I), 22),
    ("pain_point", re.compile(r"\b(frustrated with|hate using|pain point|waste of time|tedious|manual work|broken)\b", re.I), 18),
    ("hire_build", re.compile(r"\b(looking for someone to build|freelancer|need a script|need automation|hire a dev)\b", re.I), 30),
]


@dataclass
class IntentLead:
    id: str
    source: str
    title: str
    url: str
    score: int
    matched_signals: list[str]
    engagement: int
    snippet: str
    created_utc: str


def score_text(title: str, body: str = "", engagement: int = 0) -> tuple[int, list[str]]:
    """Compute a 0-100 buying-intent score and list of matched signal labels."""
    blob = f"{title}\n{body}".strip()
    total = 0
    matched: list[str] = []
    for label, pattern, weight in INTENT_RULES:
        if pattern.search(blob):
            total += weight
            matched.append(label)
    if engagement >= 5:
        total += min(15, engagement // 2)
    return min(100, total), matched


def fetch_json(url: str, timeout: int = 10) -> dict | list:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "IntentRadar/1.0",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def scan_hacker_news(keywords: list[str], limit: int = 40, min_score: int = 15) -> list[IntentLead]:
    leads: list[IntentLead] = []
    kw_re = re.compile("|".join(re.escape(k) for k in keywords), re.I) if keywords else None
    story_ids: list[int] = []
    for feed in ("askstories", "showstories", "newstories"):
        try:
            ids = fetch_json(f"{HN_BASE}/{feed}.json")
            if isinstance(ids, list):
                story_ids.extend(ids[:limit])
        except Exception:
            continue

    for sid in dict.fromkeys(story_ids):
        try:
            item = fetch_json(f"{HN_BASE}/item/{sid}.json", timeout=6)
            if not isinstance(item, dict) or item.get("deleted") or item.get("dead"):
                continue
            title = item.get("title", "") or ""
            raw_text = re.sub(r"<[^>]+>", " ", item.get("text", "") or "")
            if kw_re and not kw_re.search(f"{title} {raw_text}"):
                continue
            eng = int(item.get("score", 0) or 0) + int(item.get("descendants", 0) or 0)
            sc, signals = score_text(title, raw_text, eng)
            if sc < min_score and not signals:
                continue
            ts = datetime.fromtimestamp(item.get("time", 0), tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            leads.append(
                IntentLead(
                    id=f"hn:{sid}",
                    source="HackerNews",
                    title=title,
                    url=f"https://news.ycombinator.com/item?id={sid}",
                    score=sc,
                    matched_signals=signals,
                    engagement=eng,
                    snippet=raw_text[:220].strip(),
                    created_utc=ts,
                )
            )
        except Exception:
            continue
    return leads


def scan_github_issues(keywords: list[str], limit: int = 20, min_score: int = 15) -> list[IntentLead]:
    leads: list[IntentLead] = []
    q_terms = " OR ".join(keywords[:4]) if keywords else "automation OR tool"
    q = urllib.parse.quote(f"({q_terms}) is:issue is:open")
    url = f"{GH_API}?q={q}&sort=updated&order=desc&per_page={min(limit, 30)}"
    try:
        data = fetch_json(url, timeout=12)
        for it in data.get("items", []):
            title = it.get("title", "") or ""
            body = (it.get("body") or "")[:600]
            eng = int(it.get("comments", 0) or 0)
            sc, signals = score_text(title, body, eng)
            if sc < min_score and not signals:
                continue
            leads.append(
                IntentLead(
                    id=f"gh:{it.get('id')}",
                    source="GitHub",
                    title=title,
                    url=it.get("html_url", ""),
                    score=sc,
                    matched_signals=signals,
                    engagement=eng,
                    snippet=body[:220].replace("\n", " ").strip(),
                    created_utc=it.get("updated_at", ""),
                )
            )
    except Exception:
        pass
    return leads


def export_reports(leads: list[IntentLead], out_dir: Path) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    ordered = sorted(leads, key=lambda x: (x.score, x.engagement), reverse=True)

    json_path = out_dir / "leads.json"
    json_path.write_text(json.dumps([asdict(x) for x in ordered], indent=2), encoding="utf-8")

    csv_path = out_dir / "leads.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["score", "source", "signals", "engagement", "title", "url", "created_utc", "snippet"])
        for x in ordered:
            writer.writerow([x.score, x.source, ",".join(x.matched_signals), x.engagement, x.title, x.url, x.created_utc, x.snippet])

    md_path = out_dir / "leads.md"
    lines = ["# IntentRadar Report\n", f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}\n", f"Total leads: {len(ordered)}\n"]
    for x in ordered:
        sig = ", ".join(x.matched_signals) if x.matched_signals else "keyword_match"
        lines.append(f"- **[{x.score}/100 | {x.source}]** [{x.title}]({x.url}) — `{sig}` (eng: {x.engagement})")
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    html_path = out_dir / "dashboard.html"
    html_path.write_text(render_html(ordered), encoding="utf-8")
    return {"json": json_path, "csv": csv_path, "md": md_path, "html": html_path}


def render_html(leads: list[IntentLead]) -> str:
    rows = []
    for x in leads:
        sig = ", ".join(html.escape(s) for s in x.matched_signals) or "keyword"
        rows.append(
            f"<tr data-source='{html.escape(x.source)}' data-signals='{sig}'>"
            f"<td><span class='badge'>{x.score}</span></td>"
            f"<td>{html.escape(x.source)}</td>"
            f"<td><a href='{html.escape(x.url)}' target='_blank'>{html.escape(x.title)}</a>"
            f"<div class='snip'>{html.escape(x.snippet)}</div></td>"
            f"<td>{sig}</td><td>{x.engagement}</td></tr>"
        )
    table_body = "\n".join(rows) or "<tr><td colspan='5'>No leads matched yet.</td></tr>"
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>IntentRadar — Local Buying-Intent Dashboard</title>
<style>
  body {{ font-family: system-ui, sans-serif; background: #0f172a; color: #e2e8f0; margin: 0; padding: 24px; }}
  h1 {{ margin: 0 0 8px; color: #22d3ee; }}
  p.sub {{ color: #94a3b8; margin-top: 0; }}
  .controls {{ display: flex; gap: 10px; flex-wrap: wrap; margin: 16px 0; }}
  input, select, button {{ background: #1e293b; color: #e2e8f0; border: 1px solid #334155; border-radius: 6px; padding: 8px 12px; font-size: 14px; }}
  button {{ background: #0891b2; border-color: #0891b2; font-weight: 600; cursor: pointer; }}
  table {{ width: 100%; border-collapse: collapse; background: #1e293b; border-radius: 8px; overflow: hidden; }}
  th, td {{ padding: 12px; text-align: left; border-bottom: 1px solid #334155; vertical-align: top; }}
  th {{ background: #0b1120; color: #94a3b8; font-size: 12px; text-transform: uppercase; }}
  a {{ color: #38bdf8; text-decoration: none; font-weight: 600; }}
  a:hover {{ text-decoration: underline; }}
  .badge {{ background: #0891b2; color: #fff; padding: 3px 8px; border-radius: 999px; font-weight: 700; font-size: 12px; }}
  .snip {{ color: #94a3b8; font-size: 12px; margin-top: 4px; }}
</style>
</head>
<body>
  <h1>IntentRadar</h1>
  <p class="sub">Local-first Buying-Intent &amp; Pain-Point Radar (<span id="count">{len(leads)}</span> leads)</p>
  <div class="controls">
    <input id="q" type="search" placeholder="Filter by keyword or signal..." oninput="filterRows()">
    <select id="src" onchange="filterRows()">
      <option value="">All Sources</option>
      <option value="HackerNews">HackerNews</option>
      <option value="GitHub">GitHub</option>
    </select>
    <button onclick="exportCsv()">Export Visible CSV</button>
  </div>
  <table>
    <thead><tr><th>Score</th><th>Source</th><th>Thread / Issue</th><th>Signals</th><th>Eng</th></tr></thead>
    <tbody id="tbody">{table_body}</tbody>
  </table>
<script>
function filterRows() {{
  const q = document.getElementById('q').value.toLowerCase();
  const src = document.getElementById('src').value;
  let visible = 0;
  document.querySelectorAll('#tbody tr[data-source]').forEach(tr => {{
    const txt = tr.innerText.toLowerCase();
    const ok = (!q || txt.includes(q)) && (!src || tr.dataset.source === src);
    tr.style.display = ok ? '' : 'none';
    if (ok) visible++;
  }});
  document.getElementById('count').textContent = visible;
}}
function exportCsv() {{
  const rows = [['Score','Source','Title','URL','Signals','Engagement']];
  document.querySelectorAll('#tbody tr[data-source]').forEach(tr => {{
    if (tr.style.display === 'none') return;
    const tds = tr.querySelectorAll('td');
    const a = tds[2].querySelector('a');
    rows.push([tds[0].innerText, tds[1].innerText, a ? a.innerText : '', a ? a.href : '', tds[3].innerText, tds[4].innerText]);
  }});
  const csv = rows.map(r => r.map(v => '"' + String(v).replace(/"/g,'""') + '"').join(',')).join('\\n');
  const blob = new Blob([csv], {{type: 'text/csv'}});
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a'); a.href = url; a.download = 'intentradar_filtered.csv'; a.click();
}}
</script>
</body>
</html>"""


def serve_dashboard(html_file: Path, port: int = 8787) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            content = html_file.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, format, *args):
            return

    HTTPServer(("127.0.0.1", port), Handler).serve_forever()


def main() -> int:
    parser = argparse.ArgumentParser(description="IntentRadar: Local-first Buying-Intent Finder")
    parser.add_argument("--keywords", nargs="*", default=["ai", "automation", "saas", "tool", "script", "android"])
    parser.add_argument("--min-score", type=int, default=15)
    parser.add_argument("--strict", action="store_true", help="Keep only leads matching at least one buying-intent signal")
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent / "out"))
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--port", type=int, default=8787)
    args = parser.parse_args()

    hn = scan_hacker_news(args.keywords, limit=35, min_score=args.min_score)
    gh = scan_github_issues(args.keywords, limit=20, min_score=args.min_score)
    all_leads = hn + gh
    if args.strict:
        all_leads = [x for x in all_leads if x.matched_signals]
    paths = export_reports(all_leads, Path(args.out))
    print(f"INTENTRADAR_OK hn={len(hn)} gh={len(gh)} total={len(all_leads)} strict={args.strict} out={paths['html']}")
    if args.serve:
        serve_dashboard(paths["html"], args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
