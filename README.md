# html-gen

Standalone HTML renderer for markdown notes and Mermaid diagrams. Swappable Tailwind CSS themes, dark/light mode toggle, YAML frontmatter support, and optional Obsidian vault linking.

Built for use with [Prattle](https://github.com/jonathanhudak/prattle) but works on any markdown + diagrams directory.

## Features

- **Swappable themes** — JSON theme files control colors, fonts, Tailwind config
- **Fluid typography** — `clamp()`-based type scale per theme (modular ratios)
- **Dark/light mode** — toggle button + `prefers-color-scheme`, persisted to localStorage
- **YAML frontmatter** — title, date, description, tags extracted from `notes.md`
- **Mermaid diagrams** — pre-rendered to inline SVG via mermaid.ink, CDN fallback
- **Obsidian links** — related notes via `obsidian-cli` tag search (optional)

## Install

```bash
git clone https://github.com/jonathanhudak/html-gen.git
cd html-gen
./install.sh
```

Or install as a Python package (installs `html-gen` entry point):

```bash
pip install -e .
```

Requires Python 3.11+. The `markdown` package is the only dependency.

## Usage

```bash
# Render a session directory (looks for notes.md and sketches/_index.json)
html-gen <session-dir>

# Explicit output path
html-gen <session-dir> --out report.html

# Pick a theme
html-gen <session-dir> --theme ableton

# Raw notes + diagrams
html-gen --notes notes.md --diagrams ./sketches --title "My Notes"

# Skip Mermaid→SVG (use CDN instead, faster)
html-gen <session-dir> --no-svg

# Skip Obsidian related-notes lookup
html-gen <session-dir> --no-obsidian

# List installed themes
html-gen themes
```

## Session directory layout

```
my-session/
├── notes.md          # markdown with optional YAML frontmatter
└── sketches/
    ├── _index.json   # [{"id":"...", "title":"...", "file":"foo.mmd"}]
    └── foo.mmd       # Mermaid diagram source
```

### Frontmatter

```yaml
---
title: "Architecture Review"
date: "2026-05-16"
description: "Q2 pipeline design session"
tags: [architecture, backend, voice-notes]
---

## Overview
...
```

## Themes

Themes live in `~/.config/html-gen/themes/<name>.json`. Three are included:

| Theme | Description |
|-------|-------------|
| `ezekiel` | Swiss editorial — Space Grotesk, warm paper, ochre accent, zero radius |
| `default` | Classic serif — Georgia headings, parchment background |
| `ableton` | Electric minimal — Jost/900, hot magenta accent, pure black/white |

### Theme format

```json
{
  "name": "mytheme",
  "description": "One-line description",
  "html_template": "ezekiel",
  "tailwind_config": {
    "theme": {
      "extend": {
        "colors": {
          "bg": "#ffffff",
          "ink": "#000000",
          "accent": "#ff0000"
        }
      }
    }
  },
  "extra_css": "@import url('...');\nbody { ... }",
  "dark": {
    "colors": {
      "bg": "#000000",
      "ink": "#ffffff"
    }
  }
}
```

`html_template` selects the layout: `"ezekiel"`, `"default"`, or `"ableton"`.

### Adding a theme

1. Create `~/.config/html-gen/themes/mytheme.json`
2. Run `html-gen <session-dir> --theme mytheme`

## Obsidian integration

If [`obsidian-cli`](https://github.com/some-project/obsidian-cli) is installed, html-gen searches your vault for notes tagged with any frontmatter tags and renders them as "Related notes" links at the bottom of the document.

```bash
# Specify a vault explicitly
html-gen <session-dir> --vault MyVault

# Disable the lookup
html-gen <session-dir> --no-obsidian
```

## Development

```bash
# Run directly
python html_gen.py <session-dir>

# Install editable
pip install -e .
```
