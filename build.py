import glob
import html
import json
import os
import re
import markdown
from markdown.extensions.toc import TocExtension

CODES_DIR = "codes"
DOCS_DIR = "docs"
TEMPLATE_FILE = "template.html"

# Optional: replace YOUR_USERNAME to enable GitHub Source/History links & sitemap.xml
GITHUB_REPO = "https://github.com/YOUR_USERNAME/legal-system"
GITHUB_BRANCH = "main"
SITE_URL = "https://YOUR_USERNAME.github.io/legal-system"

TIER_LABELS = {
    "E": "Eternity Provision",
    "R": "Ratchet Provision",
    "O": "Ordinary Provision",
}

LANG_LABELS = {
    "en": {"short": "EN", "name": "English", "index_title": "Master Legal Repository", "back": "← Legal System Index"},
    "pt": {"short": "PT", "name": "Português", "index_title": "Repositório Legal Mestre", "back": "← Índice do Sistema Legal"},
}

FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)
TITLE_RE = re.compile(r'^title:\s*["\']?(.*?)["\']?\s*$', re.MULTILINE)
SUBCLAUSE_RE = re.compile(r"^(\s{2,})(\([a-z]+\)\s+.+)$")
SUB_CONT_RE = re.compile(r"^(\s{2,})(.+)$")

H4_SPLIT_RE = re.compile(r"(<h4\b[^>]*>.*?</h4>)", re.DOTALL | re.IGNORECASE)
H4_INNER_RE = re.compile(r"<h4\b[^>]*>(.*?)</h4>", re.DOTALL | re.IGNORECASE)
NEXT_HEADING_RE = re.compile(r"(<h[1-3]\b[^>]*>)", re.IGNORECASE)
ART_HEAD_RE = re.compile(r"^(?:Article|Artigo)\s+(\d+\.\d+\.\d+\.\d+)(?:\s*\[(E|R|O)\])?(.*)$", re.IGNORECASE)
TAG_SPLIT_RE = re.compile(r"(<(?:a|h[1-6]|button)\b[^>]*>.*?</(?:a|h[1-6]|button)>|<[^>]+>)", re.DOTALL | re.IGNORECASE)
ART_REF_RE = re.compile(r"(?<!\d)(\d+\.\d+\.\d+\.\d+)(?:\((\d+)\))?(?!\d)")
EXPLICIT_REF_RE = re.compile(r"\b(?:Article|Artigo)\s+(\d+\.\d+\.\d+\.\d+)\b", re.IGNORECASE)
TAG_STRIP_RE = re.compile(r"<[^>]+>")


def configured(url: str) -> bool:
    return bool(url and "YOUR_USERNAME" not in url)


def extract_frontmatter(text: str, fallback_title: str) -> tuple[str, str]:
    match = FRONTMATTER_RE.match(text)
    if not match:
        return fallback_title, text
    title_match = TITLE_RE.search(match.group(1))
    title = title_match.group(1).strip() if title_match else fallback_title
    return title, text[match.end():]


def format_legal_subclauses(text: str) -> str:
    """Give indented (a)/(b)/(c) subclauses true hanging indents without breaking <ol>."""
    out = []
    for line in text.splitlines():
        sub = SUBCLAUSE_RE.match(line)
        if sub:
            out.append(f'<span class="subclause">{sub.group(2)}</span>')
            continue
        cont = SUB_CONT_RE.match(line)
        if cont and not cont.group(2).startswith(("-", "*", "#")):
            out.append(f'<span class="sub-cont">{cont.group(2)}</span>')
            continue
        out.append(line)
    return "\n".join(out)


def strip_text(raw_html: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(TAG_STRIP_RE.sub(" ", raw_html))).strip()


def add_clause_anchors(chunk_html: str, art_num: str, anchor: str, out_file: str,
                       clause_registry: set[str]) -> str:
    """Assign #art-X-Y-Z-W-N IDs and ¶ copy buttons to every numbered clause <li>."""
    idx = 0

    def repl(m: re.Match) -> str:
        nonlocal idx
        idx += 1
        cid = f"{anchor}-{idx}"
        clause_registry.add(f"{out_file}:{art_num}:{idx}")
        if out_file.startswith("00-"):
            clause_registry.add(f"{art_num}:{idx}")
        btn = (
            f'<button class="copy-clause" type="button" data-anchor="{cid}" '
            f'title="Copy link to clause ({idx})">¶</button>'
        )
        return f'<li id="{cid}">{m.group(1)}{btn}</li>'

    return re.sub(r"<li>(.*?)</li>", repl, chunk_html, flags=re.DOTALL)


def process_articles(
    html_body: str,
    out_file: str,
    code_title: str,
    registry: dict[str, tuple[str, str]],
    clause_registry: set[str],
    search_index: list[dict],
) -> tuple[str, dict, set[str]]:
    counts = {"articles": 0, "E": 0, "R": 0, "O": 0}
    art_nums: set[str] = set()
    parts = H4_SPLIT_RE.split(html_body)
    out = []

    i = 0
    while i < len(parts):
        part = parts[i]
        m = H4_INNER_RE.fullmatch(part)
        if not m:
            out.append(part)
            i += 1
            continue

        inner_plain = strip_text(m.group(1))
        am = ART_HEAD_RE.match(inner_plain)
        if not am:
            out.append(part)
            i += 1
            continue

        art_num = am.group(1)
        tier = am.group(2)
        tail_raw = am.group(3)
        word = inner_plain.split()[0]  # "Article" or "Artigo"
        anchor = f"art-{art_num.replace('.', '-')}"
        counts["articles"] += 1
        art_nums.add(art_num)
        if tier:
            counts[tier] += 1

        registry[f"{out_file}:{art_num}"] = (out_file, anchor)
        if out_file.startswith("00-") or art_num not in registry:
            registry[art_num] = (out_file, anchor)

        badge = ""
        if tier:
            label = TIER_LABELS[tier]
            badge = f' <span class="badge badge-{tier.lower()}" title="{label}">{tier}</span>'

        new_h4 = (
            f'<h4 id="{anchor}">{html.escape(word + " " + art_num)}{badge}{html.escape(tail_raw)}'
            f'<button class="copy-link" type="button" data-anchor="{anchor}" '
            f'title="Copy link to {word} {art_num}">§</button></h4>'
        )

        # Split following content cleanly before next Book/Subtitle/Chapter heading
        next_chunk = parts[i + 1] if i + 1 < len(parts) else ""
        split_next = NEXT_HEADING_RE.split(next_chunk, maxsplit=1)
        article_body = split_next[0]
        remainder = "".join(split_next[1:]) if len(split_next) > 1 else ""

        article_body = add_clause_anchors(article_body, art_num, anchor, out_file, clause_registry)

        tier_attr = tier if tier else "NONE"
        out.append(f'<section class="article-block" data-tier="{tier_attr}">{new_h4}{article_body}</section>')
        if remainder:
            out.append(remainder)

        search_index.append({
            "file": out_file,
            "id": anchor,
            "code": code_title,
            "num": art_num,
            "title": inner_plain,
            "text": strip_text(article_body)[:1200],
        })
        i += 2

    return "".join(out), counts, art_nums


def autolink_references(
    html_body: str,
    out_file: str,
    registry: dict[str, tuple[str, str]],
    clause_registry: set[str],
    warnings: list[str],
) -> str:
    for num in EXPLICIT_REF_RE.findall(strip_text(html_body)):
        if f"{out_file}:{num}" not in registry and num not in registry:
            warnings.append(f"{out_file}: unresolved reference 'Article {num}'")

    def replace_num(m: re.Match) -> str:
        num = m.group(1)
        clause_n = m.group(2)
        target = registry.get(f"{out_file}:{num}") or registry.get(num)
        if not target:
            return m.group(0)
        t_file, t_anchor = target
        base_href = f"#{t_anchor}" if t_file == out_file else f"{t_file}#{t_anchor}"
        if clause_n and (f"{t_file}:{num}:{clause_n}" in clause_registry or f"{num}:{clause_n}" in clause_registry):
            return f'<a class="art-ref" data-num="{num}" href="{base_href}-{clause_n}">{num}({clause_n})</a>'
        suffix = f"({clause_n})" if clause_n else ""
        return f'<a class="art-ref" data-num="{num}" href="{base_href}">{num}</a>{suffix}'

    tokens = TAG_SPLIT_RE.split(html_body)
    for i in range(0, len(tokens), 2):
        tokens[i] = ART_REF_RE.sub(replace_num, tokens[i])
    return "".join(tokens)


def render_meta_bar(word_count: int, counts: dict) -> str:
    read_min = max(1, round(word_count / 250))
    pieces = [
        f'<span>{counts["articles"]} Articles</span>',
        f'<span>~{word_count:,} words</span>',
        f'<span>~{read_min} min read</span>',
    ]
    if counts["E"]:
        pieces.append(f'<span class="badge badge-e">{counts["E"]} E</span>')
    if counts["R"]:
        pieces.append(f'<span class="badge badge-r">{counts["R"]} R</span>')
    if counts["O"]:
        pieces.append(f'<span class="badge badge-o">{counts["O"]} O</span>')
    return "".join(pieces)


def render_filter_bar(counts: dict) -> str:
    active_tiers = sum(1 for t in ("E", "R", "O") if counts[t] > 0)
    if active_tiers < 2:
        return ""
    btns = [f'<button class="ui-btn active" type="button" data-filter="ALL">All ({counts["articles"]})</button>']
    for t, label in (("E", "Eternity"), ("R", "Ratchet"), ("O", "Ordinary")):
        if counts[t]:
            btns.append(f'<button class="ui-btn" type="button" data-filter="{t}">{label} [{t}] ({counts[t]})</button>')
    return f'<div class="filter-bar"><span>Filter:</span>{"".join(btns)}</div>'


def render_lang_switch(cur_lang: str, out_file: str, available_langs: list[str], compare_available: bool) -> str:
    if len(available_langs) < 2:
        return ""
    links = []
    for lg in available_langs:
        label = LANG_LABELS.get(lg, {"short": lg.upper()})["short"]
        cls = "current" if lg == cur_lang else ""
        links.append(f'<a class="{cls}" href="../{lg}/{out_file}">{label}</a>')
    switch = f'<div class="lang-switch">{"".join(links)}</div>'
    if compare_available and out_file != "index.html":
        switch += f' <a class="ui-btn" href="../compare.html?doc={out_file}" title="Side-by-side comparison">Compare</a>'
    return switch


def render_page(
    template: str,
    *,
    lang: str,
    title: str,
    content: str,
    og_desc: str,
    og_url: str = "",
    toc_html: str = "",
    meta_html: str = "",
    actions_html: str = "",
    filter_html: str = "",
    lang_switch_html: str = "",
    show_back: bool = True,
) -> str:
    back_text = LANG_LABELS.get(lang, LANG_LABELS["en"])["back"]
    nav_html = f'<a href="index.html">{back_text}</a>' if show_back else '<span><strong>Legal System</strong></span>'
    has_toc = bool(toc_html and "<li" in toc_html)
    toc_block = (
        f'<aside class="toc-rail"><details class="toc"><summary>Contents</summary>{toc_html}</details></aside>'
        if has_toc else ""
    )
    meta_block = f'<div class="doc-meta">{meta_html}</div>' if meta_html else ""
    actions_block = f'<div class="doc-actions">{actions_html}</div>' if actions_html else ""
    og_url_tag = f'<meta property="og:url" content="{html.escape(og_url)}">' if og_url else ""
    return (
        template
        .replace("{{ lang }}", html.escape(lang))
        .replace("{{ title }}", html.escape(title))
        .replace("{{ og_desc }}", html.escape(og_desc))
        .replace("{{ og_url }}", og_url_tag)
        .replace("{{ nav }}", nav_html)
        .replace("{{ lang_switch }}", lang_switch_html)
        .replace("{{ layout_class }}", "has-toc" if has_toc else "")
        .replace("{{ toc }}", toc_block)
        .replace("{{ meta }}", meta_block)
        .replace("{{ actions }}", actions_block)
        .replace("{{ filter_bar }}", filter_html)
        .replace("{{ content }}", content)
    )


def write_compare_page(langs: list[str]) -> None:
    if len(langs) < 2:
        return
    a, b = langs[0], langs[1]
    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Side-by-Side Comparison</title>
<style>
  html, body {{ margin: 0; height: 100%; font-family: system-ui, sans-serif; }}
  .bar {{ height: 42px; display: flex; align-items: center; gap: 1rem; padding: 0 1rem; border-bottom: 1px solid #ccc; background: #f2f1ec; font-size: 0.85rem; }}
  .bar a {{ color: #1d3557; text-decoration: none; font-weight: 600; }}
  .panes {{ display: grid; grid-template-columns: 1fr 1fr; height: calc(100% - 42px); }}
  iframe {{ width: 100%; height: 100%; border: 0; border-right: 1px solid #ccc; }}
  iframe:last-child {{ border-right: 0; }}
</style>
</head>
<body>
<div class="bar"><a href="{a}/index.html">← Index</a><span>Side-by-side: <strong>{a.upper()}</strong> / <strong>{b.upper()}</strong></span></div>
<div class="panes"><iframe id="left"></iframe><iframe id="right"></iframe></div>
<script>
  const doc = new URLSearchParams(location.search).get("doc") || "00-constitution.html";
  const h = location.hash || "";
  document.getElementById("left").src = "{a}/" + doc + h;
  document.getElementById("right").src = "{b}/" + doc + h;
</script>
</body></html>
"""
    with open(os.path.join(DOCS_DIR, "compare.html"), "w", encoding="utf-8") as f:
        f.write(page)


def write_root_index(langs: list[str]) -> None:
    default_lang = langs[0]
    page = f"""<!DOCTYPE html>
<html lang="{default_lang}">
<head>
<meta charset="UTF-8">
<meta http-equiv="refresh" content="0; url={default_lang}/index.html">
<title>Brazilian Federal Republic — Legal System</title>
<style>body {{ font-family: system-ui, sans-serif; padding: 3rem; text-align: center; }}</style>
</head>
<body>
<p>Redirecting to <a href="{default_lang}/index.html">{default_lang.upper()} Legal System Index</a>…</p>
</body></html>
"""
    with open(os.path.join(DOCS_DIR, "index.html"), "w", encoding="utf-8") as f:
        f.write(page)


def write_sitemap(urls: list[str]) -> None:
    if not configured(SITE_URL):
        return
    entries = "".join(f"<url><loc>{html.escape(u)}</loc></url>" for u in urls)
    xml = f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{entries}</urlset>'
    with open(os.path.join(DOCS_DIR, "sitemap.xml"), "w", encoding="utf-8") as f:
        f.write(xml)


def build_site() -> None:
    os.makedirs(DOCS_DIR, exist_ok=True)
    open(os.path.join(DOCS_DIR, ".nojekyll"), "w").close()

    with open(TEMPLATE_FILE, "r", encoding="utf-8") as f:
        template = f.read()

    # Discover language directories under codes/
    langs = sorted(
        [d for d in os.listdir(CODES_DIR) if os.path.isdir(os.path.join(CODES_DIR, d)) and glob.glob(os.path.join(CODES_DIR, d, "*.md"))],
        key=lambda x: (0 if x == "en" else 1, x),
    )
    if not langs:
        raise SystemExit(
            f"No language directories with .md files found in {CODES_DIR}/.\n"
            f"Move your files into {CODES_DIR}/en/ (e.g. mkdir -p codes/en && mv codes/*.md codes/en/)."
        )

    all_warnings: list[str] = []
    art_sets_by_lang: dict[str, dict[str, set[str]]] = {}
    sitemap_urls: list[str] = []
    compare_ok = len(langs) >= 2

    for lang in langs:
        in_dir = os.path.join(CODES_DIR, lang)
        out_dir = os.path.join(DOCS_DIR, lang)
        os.makedirs(out_dir, exist_ok=True)

        md_files = sorted(glob.glob(os.path.join(in_dir, "*.md")))
        registry: dict[str, tuple[str, str]] = {}
        clause_registry: set[str] = set()
        search_index: list[dict] = []
        docs_data: list[dict] = []
        art_sets_by_lang[lang] = {}

        for path in md_files:
            filename = os.path.basename(path)
            stem = os.path.splitext(filename)[0]
            out_name = f"{stem}.html"
            fallback_title = stem.replace("-", " ").title()

            with open(path, "r", encoding="utf-8") as f:
                raw = f.read()

            title, body = extract_frontmatter(raw, fallback_title)
            body = format_legal_subclauses(body)

            md = markdown.Markdown(extensions=["sane_lists", TocExtension(toc_depth="1-3", permalink=False)])
            html_body = md.convert(body)
            html_body, counts, art_nums = process_articles(
                html_body, out_name, title, registry, clause_registry, search_index
            )
            word_count = len(strip_text(html_body).split())
            art_sets_by_lang[lang][out_name] = art_nums

            docs_data.append({
                "src": filename,
                "file": out_name,
                "title": title,
                "html": html_body,
                "toc": md.toc,
                "words": word_count,
                "counts": counts,
            })

        index_cards = []
        for doc in docs_data:
            linked_html = autolink_references(doc["html"], doc["file"], registry, clause_registry, all_warnings)
            meta_html = render_meta_bar(doc["words"], doc["counts"])
            filter_html = render_filter_bar(doc["counts"])
            lang_switch_html = render_lang_switch(lang, doc["file"], langs, compare_ok)

            actions_html = ""
            if configured(GITHUB_REPO):
                rel = f"codes/{lang}/{doc['src']}"
                actions_html = (
                    f'<a href="{GITHUB_REPO}/blob/{GITHUB_BRANCH}/{rel}">View Source (.md)</a> · '
                    f'<a href="{GITHUB_REPO}/commits/{GITHUB_BRANCH}/{rel}">Amendment History</a>'
                )

            og_url = f"{SITE_URL}/{lang}/{doc['file']}" if configured(SITE_URL) else ""
            og_desc = f"{doc['title']} — {doc['counts']['articles']} Articles, ~{doc['words']:,} words."
            if og_url:
                sitemap_urls.append(og_url)

            page = render_page(
                template,
                lang=lang,
                title=doc["title"],
                content=linked_html,
                og_desc=og_desc,
                og_url=og_url,
                toc_html=doc["toc"],
                meta_html=meta_html,
                actions_html=actions_html,
                filter_html=filter_html,
                lang_switch_html=lang_switch_html,
                show_back=True,
            )
            with open(os.path.join(out_dir, doc["file"]), "w", encoding="utf-8") as f:
                f.write(page)

            index_cards.append(
                f'<li><a class="code-card" href="{doc["file"]}">'
                f'<div class="code-card-title">{html.escape(doc["title"])}</div>'
                f'<div class="code-card-meta">{meta_html}</div>'
                f'</a></li>'
            )
            print(f"Built: {lang}/{doc['file']} ({doc['counts']['articles']} articles, ~{doc['words']:,} words)")

        with open(os.path.join(out_dir, "search-index.js"), "w", encoding="utf-8") as f:
            f.write("window.SEARCH_INDEX = ")
            json.dump(search_index, f, ensure_ascii=False, separators=(",", ":"))
            f.write(";\n")

        total_arts = sum(d["counts"]["articles"] for d in docs_data)
        total_words = sum(d["words"] for d in docs_data)
        idx_title = LANG_LABELS.get(lang, LANG_LABELS["en"])["index_title"]
        idx_meta = f"<span>{len(docs_data)} Document{'s' if len(docs_data) != 1 else ''}</span><span>{total_arts} Articles</span><span>~{total_words:,} words</span>"
        idx_url = f"{SITE_URL}/{lang}/index.html" if configured(SITE_URL) else ""
        if idx_url:
            sitemap_urls.append(idx_url)

        index_page = render_page(
            template,
            lang=lang,
            title=idx_title,
            content=f'<ul class="code-index">{"".join(index_cards)}</ul>',
            og_desc=f"{idx_title} of the Brazilian Federal Republic.",
            og_url=idx_url,
            meta_html=idx_meta,
            lang_switch_html=render_lang_switch(lang, "index.html", langs, False),
            show_back=False,
        )
        with open(os.path.join(out_dir, "index.html"), "w", encoding="utf-8") as f:
            f.write(index_page)
        print(f"Built: {lang}/index.html + {lang}/search-index.js ({len(search_index)} entries)")

    # Translation parity lint across languages
    if len(langs) >= 2:
        base = langs[0]
        for other in langs[1:]:
            for fname, base_arts in art_sets_by_lang[base].items():
                other_arts = art_sets_by_lang[other].get(fname)
                if other_arts is None:
                    all_warnings.append(f"translation missing: {other}/{fname}")
                    continue
                missing = sorted(base_arts - other_arts)
                extra = sorted(other_arts - base_arts)
                if missing:
                    all_warnings.append(f"{other}/{fname} missing articles vs {base}: {', '.join(missing[:8])}")
                if extra:
                    all_warnings.append(f"{other}/{fname} extra articles vs {base}: {', '.join(extra[:8])}")

    write_root_index(langs)
    write_compare_page(langs)
    write_sitemap(sitemap_urls)

    if not configured(GITHUB_REPO) or not configured(SITE_URL):
        print("Note: Set GITHUB_REPO and SITE_URL in build.py to enable View Source/History links and sitemap.xml.")

    if all_warnings:
        print("\nWarnings:")
        for w in all_warnings:
            print(f"  [!] {w}")
    else:
        print("Lint: 0 broken references, 0 translation parity issues.")


if __name__ == "__main__":
    build_site()