#!/usr/bin/env python3
"""
build_digest.py: render the Agentic Ops Digest from vault markdown into static
pages on takeheed.ai, in the site's Hallmark "Dusk" look.

Input :  ~/vault/100 - Projects/Heed/Newsletter Drafts/*.md  (YYYY-MM-DD.md)
Output:  digest/<date>.html, digest/index.html, digest/rss.xml, digest/digest.css

The drafts are machine-written, so this script also edits them into a
newsletter that stands on its own (see `edit_issue`):
  - "Heed angle" paragraphs become a neutral "Why it matters", keeping only
    sentences that don't promote Heed; self-promotion elsewhere is removed.
  - Items whose only sources are bare news-site homepages (likely invented
    citations) are dropped.
  - Issues left with fewer than MIN_ITEMS sourced items are not published.
The editorial rules for future drafts live in the vault note
"Digest Style Guide". A person should still read each issue before it ships.

Usage: python3 build_digest.py [--vault PATH] [--out PATH] [--report]
"""
import argparse
import html as htmllib
import os
import re
import sys
from datetime import datetime, timezone
from email.utils import format_datetime
from urllib.parse import urlparse

try:
    import markdown
except ImportError:
    sys.exit("pip install markdown")

SITE = "https://takeheed.ai"
DEFAULT_VAULT = os.path.expanduser("~/vault/100 - Projects/Heed/Newsletter Drafts")
MIN_ITEMS = 3
NAME = "Agentic Ops Digest"
TAGLINE = "The week in AI agent oversight: incidents, new tools, research and rules, in about five minutes."

# ── editing ────────────────────────────────────────────────────────────────

FRONTMATTER_RE = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)
PROMO = re.compile(r"\b(heed|heed\.run|takeheed|xandgate|telegram|plugin-enforced|grade [ab]\b|critical_denylist|"
                   r"shlex|hookedevent|brownfield|we|we're|we've|we'll|we'd|our|ours|ourselves)\b", re.I)
PROMO_US = re.compile(r"\bus\b")  # lowercase only, so "US" survives
META = re.compile(r"\b(I|I'm|I'll|I've|I'd|Let me|Let's|my)\b|search results|web extraction|draft the newsletter")
ANGLE_RE = re.compile(r"^\*\*(heed angle|heed take|heed's take|why heed|relevance to heed|the heed angle|"
                      r"enforcement (angle|question|read)|why it matters)[^*]*\*\*:?\s*", re.I)
NEWS_DOMAINS = {"reuters.com", "techcrunch.com", "cnbc.com", "forbes.com", "helpnetsecurity.com", "bloomberg.com",
                "wsj.com", "nytimes.com", "theverge.com", "axios.com", "wired.com", "ft.com", "zdnet.com", "cio.com",
                "venturebeat.com", "theregister.com", "arstechnica.com", "bbc.com", "bbc.co.uk", "theguardian.com",
                "washingtonpost.com", "politico.com", "politico.eu", "euractiv.com", "securityweek.com",
                "darkreading.com", "therecord.media", "siliconangle.com", "businessinsider.com", "fortune.com"}
CLOSING_RE = re.compile(r"^(closing|the takeaway|takeaway|bottom line|what to watch|context to watch|watch next week|looking ahead|"
                        r"what's next|one more thing)", re.I)
GENERIC_HEAD_RE = re.compile(r"^(this week('s)? (hook|in agent governance|news.*)|the headline( this week)?|"
                             r"the week in agent governance|this week:?|what matters this week|the hook|hook)\s*$", re.I)
LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF☀-➿\U0001F1E6-\U0001F1FF️]+")


def fake_citation(url):
    u = urlparse(url)
    host = u.netloc.lower().removeprefix("www.")
    return host in NEWS_DOMAINS and u.path.strip("/") == ""


def clean_text(text):
    """Drop promotional clauses and sentences; keep the rest."""
    text = re.sub(r"\s*[—–]\s*(which|and that|that)[^.;]*?\b(Heed|we've|we're|our)\b[^.;]*", "", text)
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z*\"“(\[])", text)
    kept, dropped_prev = [], False
    for s in parts:
        plain = LINK_RE.sub(r"\1", s)
        drop = bool(PROMO.search(plain) or PROMO_US.search(plain) or META.search(plain))
        if not drop and dropped_prev and re.match(r"^(It|This|That|They|Its|These)\b", s):
            drop = True
        if not drop:
            kept.append(s)
        dropped_prev = drop
    return " ".join(kept).strip()


def clean_block(block):
    b = block.strip()
    if not b or re.fullmatch(r"-{3,}|\*{3,}", b):
        return None
    if re.match(r"^\*[^*].*\*$", b) and PROMO.search(b):  # italic sign-off lines
        return None
    if b.startswith("Source:"):
        return None if all(fake_citation(u) for _, u in LINK_RE.findall(b)) else b
    m = ANGLE_RE.match(b)
    if m:
        rest = clean_text(b[m.end():])
        return f"**Why it matters:** {rest}" if len(rest.split()) >= 10 else None
    links = LINK_RE.findall(b)
    if links and not LINK_RE.sub("", b).strip(" ·|•-\n") and all(fake_citation(u) for _, u in links):
        return None  # a line of bare news homepages
    if re.match(r"^\s*([-*]|\d+\.)\s", b):  # lists: clean item by item
        items = [clean_text(x) for x in re.split(r"\n(?=\s*([-*]|\d+\.)\s)", b) if x and not re.fullmatch(r"[-*]|\d+\.", x.strip())]
        items = [i for i in items if i and not re.fullmatch(r"([-*]|\d+\.)", i.strip())]
        return "\n".join(items) or None
    if b.startswith("|") or b.startswith(">") or b.startswith("```"):
        return None if PROMO.search(b) else b
    out = clean_text(b)
    return out if len(out.split()) >= 4 else None


def normalise_sources(body):
    """Footnote URLs ("[^1]: https://...") and bare URLs become ordinary links."""
    host = lambda u: urlparse(u).netloc.removeprefix("www.")
    body = re.sub(r"^\[\^\w+\]:\s*<?(https?://\S+?)>?\s*$", lambda m: f"Source: [{host(m.group(1))}]({m.group(1)})", body, flags=re.M)
    body = re.sub(r"\[\^\w+\]", "", body)
    body = re.sub(r"\n(?=#{1,4} )", "\n\n", body)  # a heading always starts a new block
    body = re.sub(r"(?<![(\[<])\b(https?://[^\s)>\]]+[^\s)>\].,;:])", lambda m: f"[{host(m.group(1))}]({m.group(1)})", body)
    return body


def edit_issue(body):
    """Return (title, intro_md, items, closing_md, report)."""
    blocks = re.split(r"\n\s*\n", normalise_sources(body).strip())
    h1, sections, intro = None, [], []
    for b in blocks:
        s = b.strip()
        m = re.match(r"^(#{1,4})\s+(.+)$", s.split("\n")[0])
        if m:
            level, text = len(m.group(1)), EMOJI_RE.sub("", m.group(2)).strip()
            rest = s.split("\n", 1)[1] if "\n" in s else ""
            if level == 1 and h1 is None:
                h1 = text
            else:
                sections.append({"head": text, "level": level, "blocks": []})
            if rest.strip():
                (sections[-1]["blocks"] if sections else intro).append(rest)
        elif sections:
            sections[-1]["blocks"].append(s)
        else:
            intro.append(s)

    # A generic first section ("This Week's Hook") is really the intro.
    if sections and GENERIC_HEAD_RE.match(re.sub(r"[:—–].*$", "", sections[0]["head"]).strip()) or (
            sections and not sections[0]["blocks"] == [] and sections[0]["level"] == 2 and len(sections) > 1
            and sections[1]["level"] > sections[0]["level"]):
        first = sections.pop(0)
        intro += first["blocks"]
        if ":" in first["head"] and not GENERIC_HEAD_RE.match(first["head"]):
            h1 = first["head"]

    while sections and re.match(r"(?i)^(the )?hook\s*[:—–-]|^what matters this week", sections[0]["head"]):
        first = sections.pop(0)
        intro += first["blocks"]
        rest = re.split(r"[:—–-]\s*", first["head"], maxsplit=1)
        if len(rest) == 2 and rest[1].strip():
            h1 = rest[1].strip()
    title = None
    if h1:
        t = re.sub(r"^Agentic Ops Digest\s*[—–-]\s*", "", h1).strip()
        if ":" in t and re.match(r"^[A-Z][a-z]+\.? \d", t):  # "Sept 28: Hackers..."
            t = t.split(":", 1)[1].strip()
        t = re.sub(r"^(This Week in Agent Governance|The Week in Agent Governance|This Week)\s*[:—–-]\s*", "", t)
        if not re.match(r"^[A-Z][a-z]+\.? \d+,? ?\d*$", t) and t:
            title = t
    report = {"dropped_items": [], "kept_items": 0}
    items, closing = [], []
    for sec in sections:
        cleaned = [c for c in (clean_block(b) for b in sec["blocks"]) if c]
        head = re.sub(r"^\d+[.)]\s*", "", sec["head"]).strip(" *")
        head = re.sub(r"\s*\*\(.*?\)\*\s*$", "", head)
        if CLOSING_RE.match(head):
            if cleaned:
                closing.append(("What to watch" if re.match(r"(?i)what to watch|context to watch|watch next|looking ahead|what's next", head) else "The takeaway", cleaned))
            continue
        if PROMO.search(head) and not LINK_RE.search(" ".join(cleaned)):
            report["dropped_items"].append(f"{head} (promotional)")
            continue
        links = [u for _, u in LINK_RE.findall(" ".join(cleaned))]
        if not links or all(fake_citation(u) for u in links):
            report["dropped_items"].append(f"{head} (no checkable source)")
            continue
        items.append({"head": head, "blocks": cleaned})
    report["kept_items"] = len(items)
    intro_md = "\n\n".join(c for c in (clean_block(b) for b in intro) if c)
    if not title and items:
        title = items[0]["head"]
    return title, intro_md, items, closing, report


# ── parsing ────────────────────────────────────────────────────────────────

def parse_issue(path):
    raw = open(path, encoding="utf-8").read()
    fm, body = {}, raw
    m = FRONTMATTER_RE.match(raw)
    if m:
        body = raw[m.end():]
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                fm[k.strip()] = v.strip()
    # strip cron-transcript scaffolding so internal prompt text never reaches the site
    if re.search(r"^#\s*Cron Job:", body, re.M):
        resp = re.search(r"^## Response\s*$", body, re.M)
        body = body[resp.end():] if resp else ""
    date_str = fm.get("createdAt") or os.path.splitext(os.path.basename(path))[0]
    try:
        date = datetime.strptime(date_str[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        sys.exit(f"bad date in {path}: {date_str}")
    title, intro_md, items, closing, report = edit_issue(body)
    md = lambda s: markdown.markdown(s, extensions=["extra", "sane_lists", "smarty"])
    if len(intro_md.split()) < 15:
        intro_md = ""
    intro_html = md(intro_md) if intro_md else ""
    first_para = next((b for it in items for b in it["blocks"] if len(b.split()) > 15 and not b.startswith("**Why")), "")
    deck = htmllib.unescape(re.sub(r"<[^>]+>", "", intro_html or md(first_para))).strip()
    deck = (deck[:217].rsplit(" ", 1)[0] + "…") if len(deck) > 220 else deck
    items_html = []
    for n, it in enumerate(items, 1):
        body_html = md("\n\n".join(it["blocks"]))
        body_html = body_html.replace("<p><strong>Why it matters:</strong>", '<p class="why"><strong>Why it matters</strong>')
        items_html.append({"n": n, "head": it["head"], "html": body_html})
    closing_html = [(h, md("\n\n".join(bs))) for h, bs in closing]
    words = len(re.sub(r"<[^>]+>", " ", intro_html + "".join(i["html"] for i in items_html)).split())
    return {"date": date, "slug": date.strftime("%Y-%m-%d"), "title": title or f"{NAME}, {date:%b %-d}",
            "deck": deck, "intro": intro_html, "items": items_html, "closing": closing_html,
            "minutes": max(2, round(words / 230)), "report": report, "file": os.path.basename(path)}


# ── templates ──────────────────────────────────────────────────────────────

CSS = """/* Agentic Ops Digest, in the site's Hallmark "Dusk" material: night paper, smoked glass, periwinkle and apricot. */
:root { --measure: 40rem; }
body { font-size: 1.0625rem; }
.lead, .muted { color: var(--color-muted); }
.num { font-variant-numeric: tabular-nums; }
.skip { position: absolute; left: var(--space-md); top: calc(-1 * var(--space-3xl)); z-index: var(--z-toast); padding: var(--space-xs) var(--space-md); border-radius: var(--radius-pill); background: var(--color-ink); color: var(--color-paper); }
.skip:focus-visible { top: var(--space-md); }
.wordmark { display: inline-flex; align-items: center; gap: var(--space-sm); font: 600 1.125rem/1 var(--font-display); letter-spacing: -0.01em; text-decoration: none; }
.wordmark__dot { position: relative; width: 16px; height: 16px; border-radius: 50%; flex: none;
  background: radial-gradient(circle at 50% 50%, oklch(97% 0.06 85) 0 8%, oklch(74% 0.2 40) 20%, oklch(57% 0.23 28) 40%, oklch(34% 0.15 25) 64%, oklch(15% 0.04 25) 100%);
  box-shadow: 0 0 0 1.5px oklch(16% 0.012 268), 0 0 0 2.5px oklch(100% 0 0 / 0.16), 0 0 12px 1px oklch(60% 0.23 28 / 0.55);
  animation: lamp-breathe 5s ease-in-out infinite alternate; }
.wordmark__dot::after { content: ""; position: absolute; left: 20%; top: 14%; width: 30%; height: 18%; border-radius: 50%; background: oklch(100% 0 0 / 0.38); transform: rotate(-20deg); }
@keyframes lamp-breathe { to { box-shadow: 0 0 0 1.5px oklch(16% 0.012 268), 0 0 0 2.5px oklch(100% 0 0 / 0.16), 0 0 18px 3px oklch(62% 0.23 28 / 0.7); } }
.btn { display: inline-flex; align-items: center; justify-content: center; min-height: 44px; padding: 0 var(--space-lg); border-radius: var(--radius-pill); background: var(--color-accent); color: var(--color-accent-ink); font: 600 0.9375rem/1 var(--font-body); text-decoration: none; white-space: nowrap; }
.btn:hover { background: var(--color-accent-hi); }
.btn--ghost { background: color-mix(in oklab, var(--color-light) 5%, transparent); color: var(--color-ink); box-shadow: inset 0 0 0 1px color-mix(in oklab, var(--color-light) 16%, transparent); }
.btn--ghost:hover { background: color-mix(in oklab, var(--color-light) 10%, transparent); }
.glass { background: var(--glass); border-radius: var(--radius-card); -webkit-backdrop-filter: blur(var(--glass-blur)); backdrop-filter: blur(var(--glass-blur)); box-shadow: var(--glass-hi), var(--shadow-card); }

.top { border-bottom: 1px solid var(--color-rule); }
.top__in { display: flex; align-items: center; justify-content: space-between; gap: var(--space-lg); height: 68px; }
.top nav { display: flex; gap: var(--space-lg); }
.top nav a { font-size: 0.9375rem; font-weight: 500; text-decoration: none; color: var(--color-ink-2); }
.top nav a:hover, .top nav a[aria-current] { color: var(--color-ink); }

/* the masthead: a strip of dusk over the night paper */
.mast { position: relative; overflow: hidden; isolation: isolate; padding-block: var(--space-3xl) var(--space-2xl); }
.mast::before { content: ""; position: absolute; inset: 0; z-index: -1; background:
  radial-gradient(80% 120% at 85% -10%, color-mix(in oklab, var(--color-accent-2) 30%, transparent), transparent 60%),
  radial-gradient(70% 90% at 15% -20%, color-mix(in oklab, var(--color-accent) 26%, transparent), transparent 60%),
  linear-gradient(to bottom, color-mix(in oklab, var(--color-dusk) 10%, transparent), transparent); }
.mast h1 { max-width: 16ch; }
.mast .lead { margin-top: var(--space-md); max-width: 46ch; }
.mast__acts { display: flex; flex-wrap: wrap; gap: var(--space-sm); margin-top: var(--space-xl); }
.kicker { display: inline-flex; align-items: center; gap: var(--space-xs); margin-bottom: var(--space-md); font-size: var(--text-sm); color: var(--color-ink-2); text-decoration: none; }
.kicker:hover { color: var(--color-ink); }

/* archive */
.issues { list-style: none; margin: 0; padding: 0 0 var(--space-3xl); display: grid; gap: var(--space-md); }
.issue-card { display: grid; grid-template-columns: 9rem minmax(0, 1fr); gap: var(--space-lg); padding: var(--space-lg); text-decoration: none; transition: transform var(--dur-short) var(--ease-out), box-shadow var(--dur-short) var(--ease-out); }
.issue-card:hover { transform: translateY(-2px); box-shadow: var(--glass-hi), 0 0 0 1px color-mix(in oklab, var(--color-accent) 30%, transparent), var(--shadow-card); }
.issue-card time { font-size: var(--text-sm); color: var(--color-muted); padding-top: 4px; }
.issue-card h2 { font-size: var(--text-xl); max-width: none; line-height: 1.2; }
.issue-card p { margin-top: var(--space-xs); color: var(--color-muted); font-size: 0.9375rem; }
.issue-card .meta { margin-top: var(--space-sm); font-size: var(--text-xs); color: var(--color-ink-2); }
.issue-card.is-latest { background: color-mix(in oklab, var(--color-accent) 9%, var(--glass)); }
.issue-card.is-latest time::after { content: "Latest"; display: block; margin-top: var(--space-xs); color: var(--color-accent-2); font-weight: 600; }

/* an issue */
.article { padding-bottom: var(--space-2xl); }
.article > * { margin-inline: auto; }
.article__head, .intro, .toc, .items, .closing, .pager, .article .sub { width: 100%; }
.article__head { padding-block: var(--space-3xl) var(--space-xl); max-width: var(--measure); }
.article__head h1 { font-size: clamp(2.25rem, 2.6vw + 1rem, 3.5rem); max-width: 18ch; }
.byline { margin-top: var(--space-md); font-size: var(--text-sm); color: var(--color-muted); }
.intro { max-width: var(--measure); font-size: var(--text-lead); line-height: 1.6; color: var(--color-ink-2); }
.intro p + p { margin-top: var(--space-md); }
.toc { max-width: var(--measure); margin-top: var(--space-xl); padding: var(--space-lg); }
.toc h2 { font-size: var(--text-sm); font-family: var(--font-body); font-weight: 600; letter-spacing: 0; color: var(--color-muted); }
.toc ol { margin: var(--space-sm) 0 0; padding: 0; list-style: none; counter-reset: toc; display: grid; gap: var(--space-xs); }
.toc li { counter-increment: toc; display: grid; grid-template-columns: 1.75rem 1fr; }
.toc li::before { content: counter(toc); color: var(--color-accent); font-variant-numeric: tabular-nums; }
.toc a { text-decoration: none; color: var(--color-ink); }
.toc a:hover { text-decoration: underline; }
.items { list-style: none; margin: var(--space-2xl) 0 0; padding: 0; max-width: var(--measure); display: grid; gap: var(--space-2xl); }
.item { scroll-margin-top: var(--space-xl); }
.item__n { display: inline-grid; place-items: center; width: 30px; height: 30px; border-radius: 50%; margin-bottom: var(--space-sm); background: color-mix(in oklab, var(--color-accent) 16%, transparent); color: var(--color-accent); font: 600 0.875rem/1 var(--font-display); }
.item h2 { font-size: var(--text-2xl); max-width: none; line-height: 1.15; }
.prose { margin-top: var(--space-md); color: var(--color-ink-2); line-height: 1.7; }
.prose > * + * { margin-top: var(--space-md); }
.prose a { color: var(--color-accent); text-decoration-color: color-mix(in oklab, var(--color-accent) 40%, transparent); }
.prose a:hover { text-decoration-color: currentColor; }
.prose strong { color: var(--color-ink); font-weight: 600; }
.prose ul, .prose ol { padding-left: 1.25rem; }
.prose li + li { margin-top: var(--space-xs); }
.prose code { font: 0.875em ui-monospace, "SF Mono", Menlo, monospace; padding: 1px 6px; border-radius: 6px; background: color-mix(in oklab, var(--color-light) 7%, transparent); color: var(--color-ink); }
.prose blockquote { margin: 0; padding-left: var(--space-md); border-left: 2px solid var(--color-accent); color: var(--color-ink); }
.prose table { width: 100%; border-collapse: collapse; font-size: 0.9375rem; display: block; overflow-x: auto; }
.prose th, .prose td { text-align: left; padding: var(--space-xs) var(--space-md) var(--space-xs) 0; border-bottom: 1px solid var(--color-rule); }
.prose p.why { padding: var(--space-md) var(--space-lg); border-radius: var(--radius-inner); background: color-mix(in oklab, var(--color-accent-2) 8%, transparent); box-shadow: inset 0 0 0 1px color-mix(in oklab, var(--color-accent-2) 22%, transparent); color: var(--color-ink-2); }
.prose p.why strong { display: block; margin-bottom: var(--space-2xs); color: var(--color-accent-2); font-size: var(--text-sm); }
.closing { max-width: var(--measure); margin-top: var(--space-2xl); padding: var(--space-xl); }
.closing h2 { font-size: var(--text-xl); }
.closing h2 + .prose { margin-top: var(--space-sm); }
.closing .prose + h2 { margin-top: var(--space-xl); }
.pager { max-width: var(--measure); display: grid; grid-template-columns: 1fr 1fr; gap: var(--space-md); margin-top: var(--space-2xl); }
.pager a { display: grid; gap: var(--space-2xs); padding: var(--space-md) var(--space-lg); border-radius: var(--radius-inner); box-shadow: inset 0 0 0 1px var(--color-rule); text-decoration: none; }
.pager a:hover { box-shadow: inset 0 0 0 1px color-mix(in oklab, var(--color-accent) 45%, transparent); }
.pager small { color: var(--color-muted); font-size: var(--text-xs); }
.pager .next { text-align: right; grid-column: 2; }

/* subscribe band: the newsletter's one action */
.sub { margin-block: var(--space-2xl) var(--space-3xl); padding: var(--space-xl); display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: var(--space-lg); max-width: var(--measure); }
.sub h2 { font-size: var(--text-xl); }
.sub p { margin-top: var(--space-2xs); color: var(--color-muted); font-size: 0.9375rem; max-width: 34ch; }
.sub__acts { display: flex; flex-wrap: wrap; gap: var(--space-sm); }
.index .sub { max-width: none; }

.foot { border-top: 1px solid var(--color-rule); padding-block: var(--space-xl); color: var(--color-muted); font-size: var(--text-sm); }
.foot__in { display: flex; flex-wrap: wrap; justify-content: space-between; gap: var(--space-md); }
.foot a { color: var(--color-ink-2); }

@media (max-width: 40rem) {
  .issue-card { grid-template-columns: 1fr; gap: var(--space-xs); }
  .issue-card.is-latest time::after { display: inline; margin-left: var(--space-xs); }
  .top nav { gap: var(--space-md); }
  .pager { grid-template-columns: 1fr; }
  .pager .next { grid-column: 1; text-align: left; }
}
"""

def esc(s):
    return htmllib.escape(s or "", quote=True)

def page(title, desc, body, canonical, cls=""):
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<script async src="https://www.googletagmanager.com/gtag/js?id=G-PXQ278R83J"></script>
<script>window.dataLayer = window.dataLayer || []; function gtag(){{dataLayer.push(arguments);}} gtag('js', new Date()); gtag('config', 'G-PXQ278R83J');</script>
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{canonical}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{canonical}">
<meta property="og:type" content="article">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="alternate" type="application/rss+xml" title="{NAME}" href="{SITE}/digest/rss.xml">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Wix+Madefor+Display:wght@400;500;600&family=Wix+Madefor+Text:wght@400;500;600&display=swap" rel="stylesheet">
<link rel="stylesheet" href="/tokens.css">
<link rel="stylesheet" href="/base.css">
<link rel="stylesheet" href="/digest/digest.css">
</head>
<body class="{cls}">
<a class="skip" href="#main">Skip to content</a>
<header class="top"><div class="container top__in">
  <a class="wordmark" href="/digest/"><span class="wordmark__dot" aria-hidden="true"></span>{NAME}</a>
  <nav aria-label="Main"><a href="/digest/"{' aria-current="page"' if cls == 'index' else ''}>Archive</a><a href="/digest/rss.xml">RSS</a><a href="/">Heed</a></nav>
</div></header>
<main id="main">
{body}
</main>
<footer class="foot"><div class="container foot__in">
  <p>{NAME} is written by the team at <a href="/">Heed</a>. Corrections and tips: <a href="mailto:hello@takeheed.ai?subject=Digest">hello@takeheed.ai</a>.</p>
  <p><a href="/digest/rss.xml">RSS</a></p>
</div></footer>
</body>
</html>
"""

def subscribe():
    return f"""<section class="glass sub" aria-labelledby="sub-head">
  <div><h2 id="sub-head">Get it every Monday</h2><p>One short email a week. Follow by RSS today, or ask to be added to the list.</p></div>
  <div class="sub__acts"><a class="btn" href="mailto:hello@takeheed.ai?subject=Subscribe%20to%20the%20Agentic%20Ops%20Digest" data-cta="digest-subscribe">Subscribe by email</a><a class="btn btn--ghost" href="/digest/rss.xml">RSS feed</a></div>
</section>"""

def render_issue(i, newer, older):
    toc = "".join(f'<li><a href="#item-{it["n"]}">{esc(it["head"])}</a></li>' for it in i["items"])
    items = "".join(f"""<li class="item" id="item-{it['n']}"><span class="item__n" aria-hidden="true">{it['n']}</span><h2>{esc(it['head'])}</h2><div class="prose">{it['html']}</div></li>""" for it in i["items"])
    closing = "".join(f"<h2>{esc(h)}</h2><div class=\"prose\">{c}</div>" for h, c in i["closing"])
    pager = ""
    if newer or older:
        pager = '<nav class="pager" aria-label="More issues">'
        if older:
            pager += f'<a class="prev" href="/digest/{older["slug"]}"><small>Previous issue</small>{esc(older["title"])}</a>'
        if newer:
            pager += f'<a class="next" href="/digest/{newer["slug"]}"><small>Next issue</small>{esc(newer["title"])}</a>'
        pager += "</nav>"
    body = f"""<article class="container article">
  <header class="article__head">
    <a class="kicker" href="/digest/">← {NAME}</a>
    <h1>{esc(i['title'])}</h1>
    <p class="byline"><time datetime="{i['slug']}">{i['date']:%B %-d, %Y}</time> · {len(i['items'])} stories · {i['minutes']} min read</p>
  </header>
  <div class="intro">{i['intro']}</div>
  <nav class="glass toc" aria-label="In this issue"><h2>In this issue</h2><ol>{toc}</ol></nav>
  <ol class="items">{items}</ol>
  {f'<section class="glass closing">{closing}</section>' if closing else ''}
  {pager}
  {subscribe()}
</article>"""
    return page(f"{i['title']} · {NAME}", i["deck"] or i["title"], body, f"{SITE}/digest/{i['slug']}")

def render_index(issues):
    cards = "".join(f"""<li><a class="glass issue-card{' is-latest' if n == 0 else ''}" href="/digest/{i['slug']}"><time datetime="{i['slug']}">{i['date']:%b %-d, %Y}</time><div><h2>{esc(i['title'])}</h2><p>{esc(i['deck'])}</p><p class="meta">{len(i['items'])} stories · {i['minutes']} min read</p></div></a></li>""" for n, i in enumerate(issues))
    body = f"""<section class="mast"><div class="container">
  <h1>{NAME}</h1>
  <p class="lead">{TAGLINE}</p>
  <div class="mast__acts"><a class="btn" href="/digest/{issues[0]['slug']}">Read the latest issue</a><a class="btn btn--ghost" href="#sub-head">Subscribe</a></div>
</div></section>
<div class="container index-list"><ol class="issues" aria-label="All issues">{cards}</ol>{subscribe()}</div>"""
    return page(NAME, TAGLINE, body, f"{SITE}/digest/", cls="index")

def render_rss(issues):
    now = format_datetime(datetime.now(timezone.utc))
    items = []
    for i in issues:
        link = f"{SITE}/digest/{i['slug']}"
        items.append(f"""    <item>
      <title>{esc(i["title"])}</title>
      <link>{link}</link>
      <guid isPermaLink="true">{link}</guid>
      <pubDate>{format_datetime(i["date"])}</pubDate>
      <description>{esc(i["deck"])}</description>
    </item>""")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">
  <channel>
    <title>{NAME}</title>
    <link>{SITE}/digest/</link>
    <description>{esc(TAGLINE)}</description>
    <language>en-us</language>
    <lastBuildDate>{now}</lastBuildDate>
    <atom:link href="{SITE}/digest/rss.xml" rel="self" type="application/rss+xml"/>
{chr(10).join(items)}
  </channel>
</rss>
"""

# ── main ───────────────────────────────────────────────────────────────────

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vault", default=DEFAULT_VAULT)
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "digest"))
    ap.add_argument("--report", action="store_true", help="print what the editor dropped from each issue")
    args = ap.parse_args()
    if not os.path.isdir(args.vault):
        sys.exit(f"vault dir not found: {args.vault}")

    files = sorted(f for f in os.listdir(args.vault) if f.endswith(".md"))
    parsed = [parse_issue(os.path.join(args.vault, f)) for f in files]
    parsed.sort(key=lambda i: (i["date"], "-v" in i["file"]), reverse=True)
    seen, issues, held = set(), [], []
    for i in parsed:  # newest revision of a day wins
        if i["slug"] in seen:
            continue
        seen.add(i["slug"])
        (issues if len(i["items"]) >= MIN_ITEMS else held).append(i)
    if not issues:
        sys.exit("no issues passed the editor")

    os.makedirs(args.out, exist_ok=True)
    keep = {f"{i['slug']}.html" for i in issues} | {"index.html", "rss.xml", "digest.css"}
    for f in os.listdir(args.out):  # unpublish issues that no longer pass
        if f.endswith(".html") and f not in keep:
            os.remove(os.path.join(args.out, f))
    open(os.path.join(args.out, "digest.css"), "w", encoding="utf-8").write(CSS)
    open(os.path.join(args.out, "index.html"), "w", encoding="utf-8").write(render_index(issues))
    open(os.path.join(args.out, "rss.xml"), "w", encoding="utf-8").write(render_rss(issues))
    for n, i in enumerate(issues):
        newer = issues[n - 1] if n > 0 else None
        older = issues[n + 1] if n + 1 < len(issues) else None
        open(os.path.join(args.out, f"{i['slug']}.html"), "w", encoding="utf-8").write(render_issue(i, newer, older))

    print(f"published {len(issues)} issues, held back {len(held)} (fewer than {MIN_ITEMS} sourced stories) → {args.out}")
    for i in issues:
        print(f"  {i['slug']}  {len(i['items'])} stories  {i['title'][:70]}")
        if args.report:
            for d in i["report"]["dropped_items"]:
                print(f"      dropped: {d}")
    for i in held:
        print(f"  HELD {i['slug']}  {len(i['items'])} stories  ({', '.join(i['report']['dropped_items'][:3])})")

if __name__ == "__main__":
    main()
