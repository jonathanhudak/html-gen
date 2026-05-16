#!/usr/bin/env python3
"""html-gen — standalone HTML renderer with swappable themes.

Usage:
  html-gen <session-dir>                    # render session dir → output.html
  html-gen <session-dir> --out <path>       # explicit output path
  html-gen --notes <md> --diagrams <dir> --title <str>
  html-gen themes                           # list installed themes

Options:
  --theme <name>    Theme name or path to .json (default: ezekiel)
  --title <str>     Document title override
  --out <path>      Output file (default: <session-dir>/output.html or stdout)
  --no-svg          Skip Mermaid→SVG rendering (use CDN instead)
  --no-obsidian     Skip Obsidian related-notes lookup
  --vault <name>    Obsidian vault name (default: system default)
"""
from __future__ import annotations

import argparse
import base64
import json
import re
import shutil
import subprocess
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

THEMES_DIR = Path.home() / ".config" / "html-gen" / "themes"
DEFAULT_THEME = "ezekiel"


# ── Frontmatter ───────────────────────────────────────────────────────────────

def parse_frontmatter(text: str) -> tuple[dict, str]:
    """Extract YAML frontmatter from markdown. Returns (meta, body)."""
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end == -1:
        return {}, text
    fm_text = text[3:end].strip()
    body = text[end + 4:].lstrip("\n")
    meta: dict = {}
    try:
        import yaml  # type: ignore
        meta = yaml.safe_load(fm_text) or {}
    except ImportError:
        # Simple key: value parser (no nested structures)
        for line in fm_text.splitlines():
            if ":" in line:
                k, _, v = line.partition(":")
                v = v.strip().strip('"\'')
                if v.startswith("[") and v.endswith("]"):
                    # Simple list: [a, b, c]
                    v_list = [x.strip().strip('"\'') for x in v[1:-1].split(",") if x.strip()]
                    meta[k.strip()] = v_list
                else:
                    meta[k.strip()] = v
    return meta, body


def format_date(raw: str | None) -> str:
    """Convert ISO date string to human-readable. Returns empty string on failure."""
    if not raw:
        return ""
    raw = str(raw).strip()
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.strptime(raw[:len(fmt)], fmt)
            return dt.strftime("%B %-d, %Y")
        except ValueError:
            continue
    return raw


# ── Obsidian ──────────────────────────────────────────────────────────────────

def find_related_notes(tags: list[str], vault: str | None = None) -> list[dict]:
    """Use obsidian-cli to find notes sharing any of the given tags."""
    cli = shutil.which("obsidian-cli")
    if not cli or not tags:
        return []
    related: list[dict] = []
    seen: set[str] = set()
    for tag in tags[:5]:  # limit queries
        try:
            cmd = [cli, "search-content", f"#{tag}"]
            if vault:
                cmd += ["--vault", vault]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
            for line in result.stdout.splitlines():
                line = line.strip()
                if line and line not in seen:
                    seen.add(line)
                    related.append({"title": line, "tag": tag})
        except Exception:
            pass
    return related[:10]


# ── Theme loading ─────────────────────────────────────────────────────────────

def load_theme(name: str) -> dict:
    p = Path(name)
    if not p.suffix:
        p = THEMES_DIR / f"{name}.json"
    if not p.exists():
        sys.exit(f"theme not found: {p}\nRun `html-gen themes` to list available themes.")
    return json.loads(p.read_text())


def list_themes() -> None:
    if not THEMES_DIR.exists():
        print("No themes installed. Directory:", THEMES_DIR)
        return
    themes = sorted(THEMES_DIR.glob("*.json"))
    if not themes:
        print("No themes in", THEMES_DIR)
        return
    print(f"{'NAME':<20} DESCRIPTION")
    print("-" * 60)
    for t in themes:
        try:
            d = json.loads(t.read_text())
            print(f"{d.get('name', t.stem):<20} {d.get('description', '')[:60]}")
        except Exception:
            print(f"{t.stem:<20} (unreadable)")


# ── Mermaid → SVG ─────────────────────────────────────────────────────────────

def mmd_to_svg(code: str, timeout: float = 20.0) -> str | None:
    try:
        encoded = base64.urlsafe_b64encode(code.encode()).decode()
        url = f"https://mermaid.ink/svg/{encoded}"
        req = urllib.request.Request(url, headers={"User-Agent": "html-gen/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            svg = resp.read().decode()
        return re.sub(r"<\?xml[^?]*\?>", "", svg).strip()
    except Exception:
        return None


# ── Markdown ──────────────────────────────────────────────────────────────────

def strip_leading_h1(html: str) -> str:
    """Remove the first <h1>…</h1> from rendered HTML (title already in header)."""
    return re.sub(r'^\s*<h1[^>]*>.*?</h1>\s*', '', html, count=1, flags=re.DOTALL | re.IGNORECASE)


def md_to_html(text: str) -> str:
    try:
        import markdown
        return markdown.markdown(
            text,
            extensions=["extra", "sane_lists", "tables", "fenced_code"],
        )
    except ImportError:
        html = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        html = re.sub(r"^# (.+)$", r"<h1>\1</h1>", html, flags=re.MULTILINE)
        html = re.sub(r"^## (.+)$", r"<h2>\1</h2>", html, flags=re.MULTILINE)
        html = re.sub(r"^### (.+)$", r"<h3>\1</h3>", html, flags=re.MULTILINE)
        html = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", html)
        html = re.sub(r"\*(.+?)\*", r"<em>\1</em>", html)
        return f"<div>{html}</div>"


# ── Dark mode JS + CSS helpers ────────────────────────────────────────────────

_DARK_TOGGLE_JS = """
<script>
(function() {
  var root = document.documentElement;
  var stored = localStorage.getItem('prattle-theme');
  if (stored === 'dark' || (!stored && window.matchMedia('(prefers-color-scheme: dark)').matches)) {
    root.classList.add('dark');
  }
  window.toggleTheme = function() {
    var isDark = root.classList.toggle('dark');
    localStorage.setItem('prattle-theme', isDark ? 'dark' : 'light');
    document.getElementById('theme-toggle').textContent = isDark ? '☀' : '◑';
  };
  window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', function(e) {
    if (!localStorage.getItem('prattle-theme')) {
      root.classList.toggle('dark', e.matches);
    }
  });
})();
</script>
"""


def _dark_toggle_button(initial_icon: str = "◑") -> str:
    return (
        f'<button id="theme-toggle" onclick="toggleTheme()" '
        f'aria-label="Toggle dark mode" '
        f'style="background:none;border:none;cursor:pointer;font-size:1rem;padding:0;opacity:0.6;">'
        f'{initial_icon}</button>'
    )


def _extract_font_imports(extra_css: str) -> tuple[str, str]:
    """Split @import rules out of extra_css. Returns (imports_block, rest)."""
    imports: list[str] = []
    rest: list[str] = []
    for line in extra_css.splitlines():
        (imports if line.strip().startswith("@import") else rest).append(line)
    return "\n".join(imports), "\n".join(rest)


def _tags_html(tags: list[str]) -> str:
    if not tags:
        return ""
    items = "".join(f'<span class="tag">#{t}</span>' for t in tags)
    return f'<div class="tags">{items}</div>'


def _related_html(related: list[dict]) -> str:
    if not related:
        return ""
    items = "".join(
        f'<li><a href="obsidian://open?file={r["title"].replace(" ", "%20")}">'
        f'{r["title"]}</a></li>'
        for r in related
    )
    return (
        f'<section class="related-notes">'
        f'<h3>Related notes</h3>'
        f'<ul>{items}</ul>'
        f'</section>'
    )


# ── HTML templates ─────────────────────────────────────────────────────────────

def _tailwind_script(theme: dict) -> str:
    import copy
    cfg = copy.deepcopy(theme.get("tailwind_config", {}))
    # Disable preflight so Tailwind doesn't reset heading font-size/weight to inherit
    cfg.setdefault("corePlugins", {})["preflight"] = False
    cfg_js = json.dumps(cfg, indent=2)
    return f"""<script src="https://cdn.tailwindcss.com"></script>
<script>tailwind.config = {cfg_js}</script>"""


def render_ezekiel(
    meta: dict,
    body_html: str,
    diagrams_html: str,
    theme: dict,
    related: list[dict],
) -> str:
    title = meta.get("title", meta.get("_fallback_title", "Notes"))
    date_str = format_date(meta.get("date"))
    description = meta.get("description", "")
    tags = meta.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",")]

    tw = _tailwind_script(theme)
    extra_css = theme.get("extra_css", "")
    font_imports, extra_rest = _extract_font_imports(extra_css)
    dark = theme.get("dark", {})

    # Build dark-mode CSS vars from theme colors
    light_colors = theme.get("tailwind_config", {}).get("theme", {}).get("extend", {}).get("colors", {})
    dark_colors = dark.get("colors", {})

    def _color_vars(c: dict) -> str:
        return "".join(f"  --c-{k}: {v};\n" for k, v in c.items())

    color_vars_light = _color_vars(light_colors) if light_colors else ""
    color_vars_dark = _color_vars(dark_colors) if dark_colors else ""

    meta_parts: list[str] = []
    if date_str:
        meta_parts.append(f'<span class="meta-date">{date_str}</span>')
    if description:
        meta_parts.append(f'<span class="meta-desc">{description}</span>')
    meta_line = " · ".join(meta_parts)

    tags_html = _tags_html(tags if isinstance(tags, list) else [])
    related_html = _related_html(related)

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title}</title>
<style>{font_imports}</style>
{tw}
<style>
:root {{
{color_vars_light}  --bg: var(--c-bg, #f5f2ee);
  --bg-alt: var(--c-bg-alt, #ede9e3);
  --ink: var(--c-ink, #1a1a18);
  --ink-soft: var(--c-ink-soft, #5a5a56);
  --ink-faint: var(--c-ink-faint, #9a9a96);
  --accent: var(--c-accent, #c8a86b);
  --accent-dark: var(--c-accent-dark, #9a7f4a);
  --rule: var(--c-rule, #d4cfc9);
}}
:root.dark {{
{color_vars_dark}  --bg: var(--c-bg, #1a1a18);
  --bg-alt: var(--c-bg-alt, #252520);
  --ink: var(--c-ink, #f0ede8);
  --ink-soft: var(--c-ink-soft, #b0ada8);
  --ink-faint: var(--c-ink-faint, #706e6a);
  --accent: var(--c-accent, #d4b87a);
  --accent-dark: var(--c-accent-dark, #c8a86b);
  --rule: var(--c-rule, #3a3a36);
}}
@media (prefers-color-scheme: dark) {{
  :root:not(.dark):not([data-theme]) {{
    --bg: #1a1a18; --bg-alt: #252520; --ink: #f0ede8; --ink-soft: #b0ada8;
    --ink-faint: #706e6a; --accent: #d4b87a; --accent-dark: #c8a86b; --rule: #3a3a36;
  }}
}}
/* Ezekiel type scale — augmented fourth (×1.414)
   body 1rem → h2 clamp(1.75, 4vw, 2.75) → h1 clamp(3, 7.5vw, 5.5)
   h3 is a signifier (uppercase label), not a scale step */
* {{ box-sizing: border-box; }}
html {{ background: var(--bg); color: var(--ink); transition: background 0.2s, color 0.2s; }}
body {{ font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif;
  font-size: clamp(1rem, 0.85vw + 0.625rem, 1.125rem);
  line-height: 1.65; max-width: 680px; margin: 0 auto; padding: 3rem 1.5rem 6rem;
  color: var(--ink); }}
h1 {{ font-family: 'Space Grotesk', 'Helvetica Neue', Helvetica, sans-serif;
  font-size: clamp(3rem, 7.5vw + 0.25rem, 5.5rem);
  font-weight: 700; line-height: 1.0; margin: 0 0 0.4em; letter-spacing: -0.025em; color: var(--ink); }}
h2 {{ font-family: 'Space Grotesk', 'Helvetica Neue', Helvetica, sans-serif;
  font-size: clamp(1.75rem, 3.5vw + 0.25rem, 2.75rem);
  font-weight: 600; line-height: 1.15; margin: 2.25rem 0 0.35rem; letter-spacing: -0.015em; color: var(--ink); }}
h3 {{ font-family: 'Space Grotesk', 'Helvetica Neue', Helvetica, sans-serif;
  font-size: 0.6875rem; font-weight: 500; letter-spacing: 0.14em; text-transform: uppercase;
  color: var(--accent); margin: 1.5rem 0 0.3rem; line-height: 1; }}
p {{ margin: 0 0 0.75rem; }}
ul, ol {{ padding-left: 1.25rem; margin: 0 0 0.75rem; }}
li {{ margin-bottom: 0.2rem; }}
a {{ color: var(--accent-dark); border-bottom: 1px solid var(--accent); text-decoration: none; }}
a:hover {{ color: var(--ink); border-color: var(--ink); }}
code {{ font-family: 'SF Mono', ui-monospace, Menlo, monospace; font-size: 0.8rem;
  background: var(--bg-alt); padding: 0.15em 0.35em; }}
pre {{ background: var(--bg-alt); padding: 1.25rem; overflow-x: auto; font-size: 0.8rem; }}
blockquote {{ border-left: 2px solid var(--accent); padding-left: 1.25rem; color: var(--ink-soft);
  margin-left: 0; font-style: italic; }}
hr {{ border: none; border-top: 1px solid var(--rule); margin: 2.5rem 0; }}
table {{ width: 100%; border-collapse: collapse; font-size: 0.875rem; }}
th {{ text-align: left; font-family: 'Space Grotesk', sans-serif; font-weight: 500;
  font-size: 0.65rem; letter-spacing: 0.1em; text-transform: uppercase; color: var(--ink-faint);
  border-bottom: 1px solid var(--rule); padding: 0.25rem 0.5rem 0.5rem 0; }}
td {{ padding: 0.5rem 0.5rem 0.5rem 0; border-bottom: 1px solid var(--bg-alt); vertical-align: top; }}
nav {{ display: flex; justify-content: space-between; align-items: center;
  border-bottom: 1px solid var(--rule); padding-bottom: 0.75rem; margin-bottom: 3rem;
  font-size: 0.75rem; letter-spacing: 0.05em; }}
.site-name {{ font-family: 'Space Grotesk', sans-serif; font-size: 0.75rem; font-weight: 600;
  letter-spacing: 0.12em; text-transform: uppercase; color: var(--ink); border: none; }}
.nav-right {{ display: flex; align-items: center; gap: 0.75rem; color: var(--ink-faint); }}
.section-label {{ font-family: 'Space Grotesk', sans-serif; font-size: 0.625rem; font-weight: 500;
  letter-spacing: 0.15em; text-transform: uppercase; color: var(--accent); margin-bottom: 0.5rem; }}
.doc-header {{ margin-bottom: 2rem; }}
.doc-meta {{ font-size: 0.8rem; color: var(--ink-soft); margin-top: 0.35rem; }}
main {{ padding-top: 1.5rem; }}
main > *:first-child {{ margin-top: 0; }}
.tags {{ display: flex; flex-wrap: wrap; gap: 0.4rem; margin-top: 0.75rem; }}
.tag {{ font-family: 'Space Grotesk', sans-serif; font-size: 0.65rem; font-weight: 500;
  letter-spacing: 0.08em; background: var(--bg-alt); color: var(--accent-dark);
  padding: 0.2em 0.6em; }}
.diagrams-section {{ margin-top: 3.5rem; border-top: 1px solid var(--rule); padding-top: 2rem; }}
.diagram-card {{ border: 1px solid var(--rule); padding: 1.5rem; margin: 1.5rem 0;
  background: var(--bg-alt); overflow-x: auto; }}
.diagram-card svg {{ max-width: 100%; height: auto; }}
.diagram-title {{ font-family: 'Space Grotesk', sans-serif; font-size: 0.625rem; font-weight: 500;
  letter-spacing: 0.12em; text-transform: uppercase; color: var(--ink-faint); margin-bottom: 1rem; }}
.related-notes {{ margin-top: 3rem; border-top: 1px solid var(--rule); padding-top: 1.5rem; }}
.related-notes ul {{ list-style: none; padding: 0; }}
.related-notes li {{ padding: 0.2rem 0; }}
footer {{ margin-top: 4rem; border-top: 1px solid var(--rule); padding-top: 1rem;
  font-size: 0.75rem; color: var(--ink-faint); display: flex; justify-content: space-between; }}
</style>
{_DARK_TOGGLE_JS}
</head>
<body>
<nav>
  <span class="site-name">Prattle</span>
  <div class="nav-right">
    <span>{title}</span>
    {_dark_toggle_button()}
  </div>
</nav>
<main>
<div class="section-label">Session notes</div>
<div class="doc-header">
  <h1>{title}</h1>
  {f'<div class="doc-meta">{meta_line}</div>' if meta_line else ''}
  {tags_html}
</div>
{body_html}
</main>
{diagrams_html}
{related_html}
<footer>
  <span>Prattle · voice-to-notes</span>
  {f'<span>{date_str}</span>' if date_str else ''}
</footer>
</body>
</html>"""


def render_default(
    meta: dict,
    body_html: str,
    diagrams_html: str,
    theme: dict,
    related: list[dict],
) -> str:
    title = meta.get("title", meta.get("_fallback_title", "Notes"))
    date_str = format_date(meta.get("date"))
    description = meta.get("description", "")
    tags = meta.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",")]

    tw = _tailwind_script(theme)
    extra_css = theme.get("extra_css", "")
    font_imports, extra_rest = _extract_font_imports(extra_css)
    dark = theme.get("dark", {})
    dark_colors = dark.get("colors", {})
    light_colors = theme.get("tailwind_config", {}).get("theme", {}).get("extend", {}).get("colors", {})

    def _color_vars(c: dict) -> str:
        return "".join(f"  --c-{k}: {v};\n" for k, v in c.items())

    color_vars_light = _color_vars(light_colors) if light_colors else ""
    color_vars_dark = _color_vars(dark_colors) if dark_colors else ""

    meta_parts: list[str] = []
    if date_str:
        meta_parts.append(date_str)
    if description:
        meta_parts.append(description)
    meta_line = " · ".join(meta_parts)

    tags_html = _tags_html(tags if isinstance(tags, list) else [])
    related_html = _related_html(related)

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title}</title>
<style>{font_imports}</style>
{tw}
<style>
:root {{
{color_vars_light}  --bg: var(--c-bg, #fafaf6);
  --bg-alt: var(--c-bg-alt, #f0eee6);
  --ink: var(--c-ink, #1a1a1a);
  --ink-soft: var(--c-ink-soft, #555555);
  --ink-faint: var(--c-ink-faint, #888888);
  --accent: var(--c-accent, #3b6ea5);
  --accent-dark: var(--c-accent-dark, #2a5080);
  --rule: var(--c-rule, #dddddd);
}}
:root.dark {{
{color_vars_dark}  --bg: var(--c-bg, #1c1c1e);
  --bg-alt: var(--c-bg-alt, #2c2c2e);
  --ink: var(--c-ink, #f2f2f7);
  --ink-soft: var(--c-ink-soft, #aeaeb2);
  --ink-faint: var(--c-ink-faint, #636366);
  --accent: var(--c-accent, #5e9cd4);
  --accent-dark: var(--c-accent-dark, #4a87c0);
  --rule: var(--c-rule, #3a3a3c);
}}
@media (prefers-color-scheme: dark) {{
  :root:not(.dark):not([data-theme]) {{
    --bg: #1c1c1e; --bg-alt: #2c2c2e; --ink: #f2f2f7; --ink-soft: #aeaeb2;
    --ink-faint: #636366; --accent: #5e9cd4; --accent-dark: #4a87c0; --rule: #3a3a3c;
  }}
}}
/* Default type scale — perfect fourth (×1.333)
   body 1.125rem → h3 bold 1.25rem → h2 clamp(1.75, 3.5vw, 2.5) → h1 clamp(2.75, 6vw, 4.5) */
* {{ box-sizing: border-box; }}
html {{ background: var(--bg); color: var(--ink); transition: background 0.2s, color 0.2s; }}
body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', system-ui, sans-serif;
  font-size: clamp(1rem, 0.85vw + 0.625rem, 1.125rem); line-height: 1.7;
  max-width: 740px; margin: 0 auto; padding: 2.5rem 1.5rem 5rem;
  color: var(--ink); }}
h1 {{ font-family: Georgia, 'Times New Roman', serif;
  font-size: clamp(2.75rem, 6vw + 0.25rem, 4.5rem);
  font-weight: 400; line-height: 1.05; margin: 0 0 0.4em; color: var(--ink); }}
h2 {{ font-family: Georgia, 'Times New Roman', serif;
  font-size: clamp(1.75rem, 3.5vw + 0.25rem, 2.5rem);
  font-weight: 400; line-height: 1.2; margin: 2rem 0 0.3rem;
  border-bottom: 1px solid var(--rule); padding-bottom: 0.25rem; color: var(--ink); }}
h3 {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', system-ui, sans-serif;
  font-size: clamp(1rem, 1vw + 0.5rem, 1.25rem); font-weight: 700;
  line-height: 1.3; margin: 1.25rem 0 0.25rem; color: var(--ink); }}
p {{ margin: 0 0 1rem; }}
ul, ol {{ padding-left: 1.5rem; margin: 0 0 1rem; }}
li {{ margin-bottom: 0.35rem; }}
a {{ color: var(--accent-dark); }}
a:hover {{ color: var(--accent); }}
code {{ font-family: ui-monospace, 'SF Mono', Menlo, monospace; font-size: 0.875rem;
  background: var(--bg-alt); padding: 0.1em 0.35em; border-radius: 3px; }}
pre {{ background: var(--bg-alt); padding: 1rem; overflow-x: auto; border-radius: 4px;
  font-size: 0.875rem; }}
blockquote {{ border-left: 3px solid var(--rule); padding-left: 1rem; color: var(--ink-soft);
  margin-left: 0; }}
hr {{ border: none; border-top: 1px solid var(--rule); margin: 2rem 0; }}
table {{ width: 100%; border-collapse: collapse; font-size: 0.875rem; }}
th {{ text-align: left; font-weight: 600; border-bottom: 2px solid var(--rule);
  padding: 0.5rem; color: var(--ink); }}
td {{ padding: 0.5rem; border-bottom: 1px solid var(--bg-alt); vertical-align: top; }}
header.doc-header {{ border-bottom: 1px solid var(--rule); padding-bottom: 1rem;
  margin-bottom: 2rem; display: flex; justify-content: space-between; align-items: flex-start; }}
main {{ padding-top: 0.5rem; }}
main > *:first-child {{ margin-top: 0; }}
.header-left {{ flex: 1; }}
.meta {{ font-size: 0.85rem; color: var(--ink-faint); margin-top: 0.25rem; }}
.tags {{ display: flex; flex-wrap: wrap; gap: 0.4rem; margin-top: 0.6rem; }}
.tag {{ font-size: 0.75rem; background: var(--bg-alt); color: var(--accent-dark);
  padding: 0.15em 0.5em; border-radius: 3px; }}
.diagram-card {{ border: 1px solid var(--rule); border-radius: 4px; padding: 1.5rem;
  margin: 1.5rem 0; background: var(--bg-alt); }}
.diagram-title {{ font-size: 0.8rem; font-weight: 600; color: var(--ink-faint);
  text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 1rem; }}
.diagrams-section {{ margin-top: 3rem; }}
.related-notes {{ margin-top: 3rem; border-top: 1px solid var(--rule); padding-top: 1.5rem; }}
.related-notes ul {{ list-style: none; padding: 0; }}
.related-notes li {{ padding: 0.2rem 0; }}
footer {{ margin-top: 4rem; border-top: 1px solid var(--rule); padding-top: 1rem;
  font-size: 0.8rem; color: var(--ink-faint); display: flex; justify-content: space-between; }}
</style>
{_DARK_TOGGLE_JS}
</head>
<body>
<header class="doc-header">
  <div class="header-left">
    <h1>{title}</h1>
    {f'<div class="meta">{meta_line}</div>' if meta_line else ''}
    {tags_html}
  </div>
  {_dark_toggle_button()}
</header>
<main>
{body_html}
</main>
{diagrams_html}
{related_html}
<footer>
  <span>Prattle · voice-to-notes</span>
  {f'<span>{date_str}</span>' if date_str else ''}
</footer>
</body>
</html>"""


def render_ableton(
    meta: dict,
    body_html: str,
    diagrams_html: str,
    theme: dict,
    related: list[dict],
) -> str:
    title = meta.get("title", meta.get("_fallback_title", "Notes"))
    date_str = format_date(meta.get("date"))
    description = meta.get("description", "")
    tags = meta.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",")]

    tw = _tailwind_script(theme)
    extra_css = theme.get("extra_css", "")
    font_imports, extra_rest = _extract_font_imports(extra_css)
    dark = theme.get("dark", {})
    dark_colors = dark.get("colors", {})
    light_colors = theme.get("tailwind_config", {}).get("theme", {}).get("extend", {}).get("colors", {})

    def _color_vars(c: dict) -> str:
        return "".join(f"  --c-{k}: {v};\n" for k, v in c.items())

    color_vars_light = _color_vars(light_colors)
    color_vars_dark = _color_vars(dark_colors)

    meta_parts: list[str] = []
    if date_str:
        meta_parts.append(date_str)
    if description:
        meta_parts.append(description)
    meta_line = " — ".join(meta_parts)

    tags_html = _tags_html(tags if isinstance(tags, list) else [])
    related_html = _related_html(related)

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title}</title>
<style>{font_imports}</style>
{tw}
<style>
:root {{
{color_vars_light}  --bg: var(--c-bg, #f3f3f3);
  --bg-alt: var(--c-bg-alt, #eeeeee);
  --ink: var(--c-ink, #000000);
  --ink-soft: var(--c-ink-soft, #444444);
  --ink-faint: var(--c-ink-faint, #888888);
  --accent: var(--c-accent, #0000ff);
  --accent-dark: var(--c-accent-dark, #0000cc);
  --rule: var(--c-rule, #cccccc);
}}
:root.dark {{
{color_vars_dark}  --bg: var(--c-bg, #000000);
  --bg-alt: var(--c-bg-alt, #111111);
  --ink: var(--c-ink, #ffffff);
  --ink-soft: var(--c-ink-soft, #cccccc);
  --ink-faint: var(--c-ink-faint, #888888);
  --accent: var(--c-accent, #e055ff);
  --accent-dark: var(--c-accent-dark, #cc33ee);
  --rule: var(--c-rule, #333333);
}}
@media (prefers-color-scheme: dark) {{
  :root:not(.dark):not([data-theme]) {{
    --bg: #000000; --bg-alt: #111111; --ink: #ffffff; --ink-soft: #cccccc;
    --ink-faint: #888888; --accent: #e055ff; --accent-dark: #cc33ee; --rule: #333333;
  }}
}}
/* Ableton type scale — wide-ratio (×1.5+), display-first
   body 1.125rem → h2 clamp(1.875, 4.5vw, 3.5) → h1 clamp(3.5, 10vw, 9)
   h3 is a pure signifier — not a scale step */
* {{ box-sizing: border-box; }}
html {{ background: var(--bg); color: var(--ink); transition: background 0.15s, color 0.15s; }}
body {{ font-family: 'Jost', 'Helvetica Neue', Helvetica, Arial, sans-serif;
  font-size: clamp(1rem, 0.85vw + 0.625rem, 1.25rem);
  font-weight: 400; line-height: 1.55; max-width: 820px; margin: 0 auto;
  padding: 0 1.5rem 6rem; color: var(--ink); }}
h1 {{ font-family: 'Jost', sans-serif;
  font-size: clamp(3.5rem, 10vw + 0.25rem, 9rem);
  font-weight: 900; line-height: 0.95; margin: 0 0 0.2em; letter-spacing: -0.035em; color: var(--ink); }}
h2 {{ font-family: 'Jost', sans-serif;
  font-size: clamp(1.875rem, 4.5vw + 0.25rem, 3.5rem);
  font-weight: 700; line-height: 1.1; margin: 2.5rem 0 0.35rem; letter-spacing: -0.02em; color: var(--ink); }}
h3 {{ font-family: 'Jost', sans-serif; font-size: 0.625rem; font-weight: 700;
  letter-spacing: 0.18em; text-transform: uppercase; color: var(--accent);
  margin: 1.75rem 0 0.3rem; line-height: 1; }}
p {{ margin: 0 0 1rem; }}
ul, ol {{ padding-left: 1.25rem; margin: 0 0 1rem; }}
li {{ margin-bottom: 0.3rem; }}
a {{ color: var(--accent); border-bottom: 1px solid var(--accent); text-decoration: none; transition: color 0.15s; }}
a:hover {{ color: var(--accent-dark); border-color: var(--accent-dark); }}
code {{ font-family: 'SF Mono', ui-monospace, Menlo, monospace; font-size: 0.8rem;
  background: var(--bg-alt); padding: 0.15em 0.4em; }}
pre {{ background: var(--bg-alt); padding: 1.25rem; overflow-x: auto; font-size: 0.8rem; }}
blockquote {{ border-left: 4px solid var(--accent); padding-left: 1.25rem;
  color: var(--ink-soft); margin-left: 0; font-weight: 500; }}
hr {{ border: none; border-top: 2px solid var(--ink); margin: 2.5rem 0; }}
table {{ width: 100%; border-collapse: collapse; }}
th {{ text-align: left; font-family: 'Jost', sans-serif; font-weight: 700; font-size: 0.625rem;
  letter-spacing: 0.15em; text-transform: uppercase; color: var(--ink-faint);
  border-bottom: 2px solid var(--ink); padding: 0.5rem 0.5rem 0.5rem 0; }}
td {{ padding: 0.5rem 0.5rem 0.5rem 0; border-bottom: 1px solid var(--bg-alt); vertical-align: top; }}
header.abl-header {{ border-bottom: 2px solid var(--ink); padding: 1.5rem 0 1.25rem;
  margin-bottom: 2.5rem; }}
main {{ padding-top: 0.5rem; }}
main > *:first-child {{ margin-top: 0; }}
.abl-nav {{ display: flex; justify-content: space-between; align-items: center;
  padding-bottom: 1.5rem; margin-bottom: 0; font-size: 0.75rem; font-weight: 700;
  letter-spacing: 0.12em; text-transform: uppercase; }}
.abl-nav .site-name {{ color: var(--ink); border: none; font-size: 0.75rem; }}
.abl-nav .nav-right {{ display: flex; align-items: center; gap: 1rem; color: var(--ink-faint); }}
.doc-meta {{ font-size: 0.8rem; color: var(--ink-soft); font-weight: 400; margin-top: 0.5rem; }}
.tags {{ display: flex; flex-wrap: wrap; gap: 0.4rem; margin-top: 0.75rem; }}
.tag {{ font-family: 'Jost', sans-serif; font-size: 0.6rem; font-weight: 700;
  letter-spacing: 0.12em; text-transform: uppercase; background: var(--accent);
  color: #ffffff; padding: 0.2em 0.6em; }}
:root.dark .tag {{ background: var(--bg-alt); color: var(--accent); }}
.diagrams-section {{ margin-top: 3.5rem; border-top: 2px solid var(--ink); padding-top: 2rem; }}
.diagram-card {{ border: 2px solid var(--ink); padding: 1.5rem; margin: 1.5rem 0;
  background: var(--bg-alt); overflow-x: auto; }}
.diagram-card svg {{ max-width: 100%; height: auto; }}
.diagram-title {{ font-family: 'Jost', sans-serif; font-size: 0.625rem; font-weight: 700;
  letter-spacing: 0.15em; text-transform: uppercase; color: var(--ink-faint); margin-bottom: 1rem; }}
.related-notes {{ margin-top: 3rem; border-top: 2px solid var(--rule); padding-top: 1.5rem; }}
.related-notes ul {{ list-style: none; padding: 0; }}
.related-notes li {{ padding: 0.2rem 0; font-weight: 500; }}
footer {{ margin-top: 4rem; border-top: 2px solid var(--ink); padding: 1rem 0;
  font-size: 0.75rem; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase;
  color: var(--ink-faint); display: flex; justify-content: space-between; }}
</style>
{_DARK_TOGGLE_JS}
</head>
<body>
<header class="abl-header">
  <div class="abl-nav">
    <span class="site-name">Prattle</span>
    <div class="nav-right">
      <span>{date_str or ""}</span>
      {_dark_toggle_button()}
    </div>
  </div>
  <h1>{title}</h1>
  {f'<div class="doc-meta">{meta_line}</div>' if meta_line else ''}
  {tags_html}
</header>
<main>
{body_html}
</main>
{diagrams_html}
{related_html}
<footer>
  <span>Prattle · voice-to-notes</span>
  {f'<span>{date_str}</span>' if date_str else ''}
</footer>
</body>
</html>"""


RENDERERS = {
    "ezekiel": render_ezekiel,
    "default": render_default,
    "ableton": render_ableton,
}


# ── Diagram section ────────────────────────────────────────────────────────────

def build_diagrams_html(diagrams: list[dict], sketches_dir: Path, render_svg: bool) -> str:
    if not diagrams:
        return ""
    parts: list[str] = []
    for d in diagrams:
        title = d.get("title", d.get("id", "diagram"))
        fpath = sketches_dir / d["file"]
        if not fpath.exists():
            continue
        code = fpath.read_text().strip()
        if render_svg:
            svg = mmd_to_svg(code)
            if svg:
                parts.append(
                    f'<div class="diagram-card">'
                    f'<div class="diagram-title">{title}</div>'
                    f'{svg}'
                    f'</div>'
                )
                continue
        parts.append(
            f'<div class="diagram-card">'
            f'<div class="diagram-title">{title}</div>'
            f'<pre class="mermaid">{code}</pre>'
            f'</div>'
        )

    if not parts:
        return ""

    cdn = "" if render_svg else (
        '\n<script type="module">'
        'import mermaid from "https://cdn.jsdelivr.net/npm/mermaid@10/dist/mermaid.esm.min.mjs";'
        'mermaid.initialize({startOnLoad:true});'
        '</script>'
    )
    return (
        f'<section class="diagrams-section">'
        f'<h2>Diagrams</h2>'
        + "".join(parts)
        + cdn
        + "</section>"
    )


# ── Main ───────────────────────────────────────────────────────────────────────

def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "themes":
        list_themes()
        return

    parser = argparse.ArgumentParser(
        prog="html-gen",
        description="Render session notes + diagrams to standalone HTML.",
    )
    parser.add_argument("session_dir", nargs="?", type=Path, help="Session directory")
    parser.add_argument("--notes", type=Path, help="notes.md path")
    parser.add_argument("--diagrams", type=Path, help="sketches/ directory")
    parser.add_argument("--title", default=None)
    parser.add_argument("--theme", default=DEFAULT_THEME)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--no-svg", action="store_true", help="skip Mermaid→SVG (use CDN)")
    parser.add_argument("--no-obsidian", action="store_true", help="skip Obsidian related-notes lookup")
    parser.add_argument("--vault", default=None, help="Obsidian vault name")
    args = parser.parse_args()

    # Resolve paths
    if args.session_dir:
        notes_path = args.notes or args.session_dir / "notes.md"
        sketches_dir = args.diagrams or args.session_dir / "sketches"
        out_path = args.out or args.session_dir / "output.html"
        fallback_title = args.title or args.session_dir.name
    elif args.notes:
        notes_path = args.notes
        sketches_dir = args.diagrams or Path("sketches")
        out_path = args.out
        fallback_title = args.title or notes_path.stem
    else:
        parser.print_help()
        sys.exit(1)

    theme = load_theme(args.theme)
    render_svg = not args.no_svg

    # Read + parse notes
    raw_md = notes_path.read_text(encoding="utf-8") if notes_path.exists() else ""
    meta, body_md = parse_frontmatter(raw_md)
    meta.setdefault("_fallback_title", fallback_title)
    if args.title:
        meta["title"] = args.title

    body_html = md_to_html(body_md) if body_md.strip() else "<p><em>No notes yet.</em></p>"
    body_html = strip_leading_h1(body_html)

    # Read diagrams index
    diagrams: list[dict] = []
    idx = sketches_dir / "_index.json"
    if idx.exists():
        try:
            diagrams = json.loads(idx.read_text())
        except Exception:
            pass

    diagrams_html = build_diagrams_html(diagrams, sketches_dir, render_svg)

    # Obsidian related notes
    tags = meta.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",")]
    related = [] if args.no_obsidian else find_related_notes(tags, args.vault)

    # Render
    template_name = theme.get("html_template", "default")
    renderer = RENDERERS.get(template_name, render_default)
    html = renderer(meta, body_html, diagrams_html, theme, related)

    # Output
    if out_path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(html, encoding="utf-8")
        print(f"wrote {out_path} ({len(html):,} chars)", file=sys.stderr)
    else:
        sys.stdout.write(html)


if __name__ == "__main__":
    main()
