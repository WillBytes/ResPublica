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

LANG_UI = {
    "en": {
        "short": "EN",
        "index_title": "Master Legal Repository",
        "back": "← Legal System Index",
        "brand": "Legal System",
        "contents": "Contents",
        "articles": "Articles",
        "words": "words",
        "read": "min read",
        "doc_s": "Document",
        "doc_p": "Documents",
        "filter": "Filter:",
        "all": "All",
        "compare": "Compare",
        "source": "View Source (.md)",
        "history": "Amendment History",
        "tiers": {"E": "Eternity", "R": "Ratchet", "O": "Ordinary"},
        "tier_full": {
            "E": "Eternity Provision",
            "R": "Ratchet Provision",
            "O": "Ordinary Provision",
        },
        "copy_art": "Copy link to Article",
        "copy_clause": "Copy link to clause",
    },
    "pt": {
        "short": "PT",
        "index_title": "Repositório Legal Mestre",
        "back": "← Índice do Sistema Legal",
        "brand": "Sistema Legal",
        "contents": "Sumário",
        "articles": "Artigos",
        "words": "palavras",
        "read": "min de leitura",
        "doc_s": "Documento",
        "doc_p": "Documentos",
        "filter": "Filtrar:",
        "all": "Todos",
        "compare": "Comparar",
        "source": "Ver Fonte (.md)",
        "history": "Histórico de Emendas",
        "tiers": {"E": "Eternidade", "R": "Retenção", "O": "Ordinária"},
        "tier_full": {
            "E": "Disposição de Eternidade",
            "R": "Disposição de Retenção Progressiva",
            "O": "Disposição Ordinária",
        },
        "copy_art": "Copiar link para o Artigo",
        "copy_clause": "Copiar link para a cláusula",
    },
}

CODE_KEY_RE = re.compile(r"^(\d+)-")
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


def ui(lang: str) -> dict:
    return LANG_UI.get(lang, LANG_UI["en"])


def doc_key(stem: str) -> str:
    m = CODE_KEY_RE.match(stem)
    return m.group(1) if m else stem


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


def add_clause_anchors(
    chunk_html: str,
    art_num: str,
    anchor: str,
    out_file: str,
    lang: str,
    clause_registry: set[str],
) -> str:
    idx = 0
    copy_label = ui(lang)["copy_clause"]

    def repl(m: re.Match) -> str:
        nonlocal idx
        idx += 1
        cid = f"{anchor}-{idx}"
        clause_registry.add(f"{out_file}:{art_num}:{idx}")
        if out_file.startswith("00-"):
            clause_registry.add(f"{art_num}:{idx}")
        btn = (
            f'<button class="copy-clause" type="button" data-anchor="{cid}" '
            f'title="{copy_label} ({idx})">¶</button>'
        )
        return f'<li id="{cid}">{m.group(1)}{btn}</li>'

    return re.sub(r"<li>(.*?)</li>", repl, chunk_html, flags=re.DOTALL)


def process_articles(
    html_body: str,
    out_file: str,
    code_title: str,
    lang: str,
    registry: dict[str, tuple[str, str]],
    clause_registry: set[str],
    search_index: list[dict],
) -> tuple[str, dict, set[str]]:
    counts = {"articles": 0, "E": 0, "R": 0, "O": 0}
    art_nums: set[str] = set()
    parts = H4_SPLIT_RE.split(html_body)
    tier_full = ui(lang)["tier_full"]
    copy_art = ui(lang)["copy_art"]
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
        word = inner_plain.split()[0]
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
            label = tier_full[tier]
            badge = f' <span class="badge badge-{tier.lower()}" title="{label}">{tier}</span>'

        new_h4 = (
            f'<h4 id="{anchor}">{html.escape(word + " " + art_num)}{badge}{html.escape(tail_raw)}'
            f'<button class="copy-link" type="button" data-anchor="{anchor}" '
            f'title="{copy_art} {art_num}">§</button></h4>'
        )

        next_chunk = parts[i + 1] if i + 1 < len(parts) else ""
        split_next = NEXT_HEADING_RE.split(next_chunk, maxsplit=1)
        article_body = split_next[0]
        remainder = "".join(split_next[1:]) if len(split_next) > 1 else ""

        article_body = add_clause_anchors(article_body, art_num, anchor, out_file, lang, clause_registry)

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
    lang: str,
    registry: dict[str, tuple[str, str]],
    clause_registry: set[str],
    warnings: list[str],
) -> str:
    for num in EXPLICIT_REF_RE.findall(strip_text(html_body)):
        if f"{out_file}:{num}" not in registry and num not in registry:
            warnings.append(f"{lang}/{out_file}: unresolved reference '{num}'")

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


def render_meta_bar(word_count: int, counts: dict, lang: str) -> str:
    u = ui(lang)
    read_min = max(1, round(word_count / 250))
    pieces = [
        f'<span>{counts["articles"]} {u["articles"]}</span>',
        f'<span>~{word_count:,} {u["words"]}</span>',
        f'<span>~{read_min} {u["read"]}</span>',
    ]
    if counts["E"]:
        pieces.append(f'<span class="badge badge-e">{counts["E"]} E</span>')
    if counts["R"]:
        pieces.append(f'<span class="badge badge-r">{counts["R"]} R</span>')
    if counts["O"]:
        pieces.append(f'<span class="badge badge-o">{counts["O"]} O</span>')
    return "".join(pieces)


def render_filter_bar(counts: dict, lang: str) -> str:
    active_tiers = sum(1 for t in ("E", "R", "O") if counts[t] > 0)
    if active_tiers < 2:
        return ""
    u = ui(lang)
    btns = [f'<button class="ui-btn active" type="button" data-filter="ALL">{u["all"]} ({counts["articles"]})</button>']
    for t in ("E", "R", "O"):
        if counts[t]:
            btns.append(f'<button class="ui-btn" type="button" data-filter="{t}">{u["tiers"][t]} [{t}] ({counts[t]})</button>')
    return f'<div class="filter-bar"><span>{u["filter"]}</span>{"".join(btns)}</div>'


def render_lang_switch(
    cur_lang: str,
    key: str,
    available_langs: list[str],
    file_map: dict[str, dict[str, str]],
) -> str:
    if len(available_langs) < 2:
        return ""
    links = []
    for lg in available_langs:
        label = ui(lg)["short"]
        cls = "current" if lg == cur_lang else ""
        target = "index.html" if key == "index" else file_map.get(key, {}).get(lg, "index.html")
        links.append(f'<a class="{cls}" href="../{lg}/{target}">{label}</a>')
    switch = f'<div class="lang-switch">{"".join(links)}</div>'
    if key != "index" and len(file_map.get(key, {})) >= 2:
        cmp_label = ui(cur_lang)["compare"]
        switch += f' <a class="ui-btn" href="../compare.html?code={key}" title="{cmp_label}">{cmp_label}</a>'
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
    u = ui(lang)
    nav_html = f'<a href="index.html">{u["back"]}</a>' if show_back else f'<span><strong>{u["brand"]}</strong></span>'
    has_toc = bool(toc_html and "<li" in toc_html)
    toc_block = (
        f'<aside class="toc-rail"><details class="toc"><summary>{u["contents"]}</summary>{toc_html}</details></aside>'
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


def write_compare_page(langs: list[str], file_map: dict[str, dict[str, str]]) -> None:
    if len(langs) < 2:
        return
    a, b = langs[0], langs[1]
    shared = {k: v for k, v in sorted(file_map.items()) if a in v and b in v}
    if not shared:
        return
    default_key = next(iter(shared))
    map_json = json.dumps(shared, ensure_ascii=False)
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
<div class="bar"><a href="{a}/index.html">← Index ({a.upper()})</a><a href="{b}/index.html">← Índice ({b.upper()})</a><span>Side-by-side: <strong>{a.upper()}</strong> / <strong>{b.upper()}</strong></span></div>
<div class="panes"><iframe id="left"></iframe><iframe id="right"></iframe></div>
<script>
  const MAP = {map_json};
  const code = new URLSearchParams(location.search).get("code") || "{default_key}";
  const entry = MAP[code] || MAP["{default_key}"];
  const h = location.hash || "";
  document.getElementById("left").src = "{a}/" + entry["{a}"] + h;
  document.getElementById("right").src = "{b}/" + entry["{b}"] + h;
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

    langs = sorted(
        [
            d for d in os.listdir(CODES_DIR)
            if os.path.isdir(os.path.join(CODES_DIR, d))
            and glob.glob(os.path.join(CODES_DIR, d, "*.md"))
        ],
        key=lambda x: (0 if x == "en" else 1, x),
    )
    if not langs:
        raise SystemExit(
            f"No language directories with .md files found in {CODES_DIR}/.\n"
            f"Move your files into {CODES_DIR}/en/ (e.g. mkdir -p codes/en && mv codes/*.md codes/en/)."
        )

    # Pre-scan all languages to map numeric code keys (00, 01, ...) to translated filenames
    file_map: dict[str, dict[str, str]] = {}
    for lg in langs:
        for p in sorted(glob.glob(os.path.join(CODES_DIR, lg, "*.md"))):
            stem = os.path.splitext(os.path.basename(p))[0]
            file_map.setdefault(doc_key(stem), {})[lg] = f"{stem}.html"

    all_warnings: list[str] = []
    art_sets_by_lang: dict[str, dict[str, set[str]]] = {}
    sitemap_urls: list[str] = []

    for lang in langs:
        u = ui(lang)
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
            key = doc_key(stem)
            out_name = f"{stem}.html"
            fallback_title = stem.replace("-", " ").title()

            with open(path, "r", encoding="utf-8") as f:
                raw = f.read()

            title, body = extract_frontmatter(raw, fallback_title)
            body = format_legal_subclauses(body)

            md = markdown.Markdown(extensions=["sane_lists", TocExtension(toc_depth="1-3", permalink=False)])
            html_body = md.convert(body)
            html_body, counts, art_nums = process_articles(
                html_body, out_name, title, lang, registry, clause_registry, search_index
            )
            word_count = len(strip_text(html_body).split())
            art_sets_by_lang[lang][key] = art_nums

            docs_data.append({
                "key": key,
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
            linked_html = autolink_references(doc["html"], doc["file"], lang, registry, clause_registry, all_warnings)
            meta_html = render_meta_bar(doc["words"], doc["counts"], lang)
            filter_html = render_filter_bar(doc["counts"], lang)
            lang_switch_html = render_lang_switch(lang, doc["key"], langs, file_map)

            actions_html = ""
            if configured(GITHUB_REPO):
                rel = f"codes/{lang}/{doc['src']}"
                actions_html = (
                    f'<a href="{GITHUB_REPO}/blob/{GITHUB_BRANCH}/{rel}">{u["source"]}</a> · '
                    f'<a href="{GITHUB_REPO}/commits/{GITHUB_BRANCH}/{rel}">{u["history"]}</a>'
                )

            og_url = f"{SITE_URL}/{lang}/{doc['file']}" if configured(SITE_URL) else ""
            og_desc = f"{doc['title']} — {doc['counts']['articles']} {u['articles']}, ~{doc['words']:,} {u['words']}."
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
            print(f"Built: {lang}/{doc['file']} ({doc['counts']['articles']} {u['articles'].lower()}, ~{doc['words']:,} {u['words']})")

        with open(os.path.join(out_dir, "search-index.js"), "w", encoding="utf-8") as f:
            f.write("window.SEARCH_INDEX = ")
            json.dump(search_index, f, ensure_ascii=False, separators=(",", ":"))
            f.write(";\n")

        total_arts = sum(d["counts"]["articles"] for d in docs_data)
        total_words = sum(d["words"] for d in docs_data)
        doc_word = u["doc_s"] if len(docs_data) == 1 else u["doc_p"]
        idx_meta = f"<span>{len(docs_data)} {doc_word}</span><span>{total_arts} {u['articles']}</span><span>~{total_words:,} {u['words']}</span>"
        idx_url = f"{SITE_URL}/{lang}/index.html" if configured(SITE_URL) else ""
        if idx_url:
            sitemap_urls.append(idx_url)

        index_page = render_page(
            template,
            lang=lang,
            title=u["index_title"],
            content=f'<ul class="code-index">{"".join(index_cards)}</ul>',
            og_desc=f"{u['index_title']} — Brazilian Federal Republic.",
            og_url=idx_url,
            meta_html=idx_meta,
            lang_switch_html=render_lang_switch(lang, "index", langs, file_map),
            show_back=False,
        )
        with open(os.path.join(out_dir, "index.html"), "w", encoding="utf-8") as f:
            f.write(index_page)
        print(f"Built: {lang}/index.html + {lang}/search-index.js ({len(search_index)} entries)")

    # Translation parity lint across languages (matched by numeric prefix key)
    if len(langs) >= 2:
        base = langs[0]
        for other in langs[1:]:
            for key, base_arts in art_sets_by_lang[base].items():
                other_arts = art_sets_by_lang[other].get(key)
                base_name = file_map[key].get(base, key)
                if other_arts is None:
                    all_warnings.append(f"translation missing in {other}/ for code '{key}' ({base}/{base_name})")
                    continue
                other_name = file_map[key].get(other, key)
                missing = sorted(base_arts - other_arts)
                extra = sorted(other_arts - base_arts)
                if missing:
                    all_warnings.append(f"{other}/{other_name} missing articles vs {base}/{base_name}: {', '.join(missing[:8])}")
                if extra:
                    all_warnings.append(f"{other}/{other_name} extra articles vs {base}/{base_name}: {', '.join(extra[:8])}")

    write_root_index(langs)
    write_compare_page(langs, file_map)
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