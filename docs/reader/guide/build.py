"""Build the offline DuckFoundry guide from docs/design-guide.md (standard library only)."""
import argparse
from datetime import date
from html import escape
import json
from pathlib import Path
import re
from string import Template

import feedback

HERE = Path(__file__).resolve().parent
DOCS = HERE.parent.parent
FIGURES = ("figures.js", "communication_figures.js", "platform_figures.js",
           "motion_figures.js", "sensing_figures.js", "discussion_figures.js")
COLORS = {"未解决": "bad", "验证中": "open", "已解决": "ok"}


def parse_log(text):
    heading, records = text.strip().removesuffix("</details>").strip().split("\n\n", 1)
    fields = {"版本": "version", "观察": "observation", "判断": "analysis",
              "下一步": "next", "依据": "evidence"}
    entries = []
    for record in records.split("\n\n"):
        title, *lines = record.splitlines()
        day, condition = re.fullmatch(r"- \*\*(\d{4}-\d{2}-\d{2})\*\* · (.+)", title).groups()
        if day != date.fromisoformat(day).isoformat():
            raise ValueError(day)
        entry = {"date": day, "conditions": condition}
        for line in lines:
            label, value = line.removeprefix("  - ").split("　", 1)
            key = fields[label]
            if key in entry or not value.strip():
                raise ValueError(line)
            entry[key] = value
        if not {"observation", "version"}.issubset(entry):
            raise ValueError(title)
        entries.append(entry)
    if heading != f"<summary>实验观察 · {len(entries)} 条</summary>":
        raise ValueError(heading)
    return sorted(entries, key=lambda entry: entry["date"], reverse=True)


def item(source, index, history):
    text, _, log = source.partition("\n<details>")
    title, *lines = filter(None, text.splitlines())
    name, stamp = title.rsplit(" · 资料日期 ", 1)
    number, status, scope, label = name.split(" · ", 3)
    day = date.fromisoformat(stamp)
    if not re.fullmatch(rf"{int(index)}\.[1-9]\d*", number) or not scope or day.isoformat() != stamp:
        raise ValueError(title)
    ref = "core-" + number.replace(".", "-")
    if log:
        history[ref] = parse_log(log)
    fields = []
    for line in lines:
        key, value = line.removeprefix("- ").split("　", 1)
        fields.append(f"<div><dt>{escape(key)}</dt><dd>{escape(value)}</dd></div>")
    key = (list(COLORS).index(status), -day.toordinal(), int(number.split(".")[1]))
    markup = f"""<details class="item base" data-id="{ref}" data-number="{number}" id="item-{number}"
        data-state="{status}" data-scope="{escape(scope)}" data-at="{stamp}T00:00:00+08:00">
        <summary><span class="item-number">{number}</span><span class="tag {COLORS[status]}">{status}</span>
        <span class="scope">{escape(scope)}</span><strong>{escape(label)}</strong>
        <time class="item-date" datetime="{stamp}" title="所依据的资料日期">资料日期 {stamp}</time>
        <button type="button" class="item-feedback" aria-label="给条目 {number} 写意见">写意见</button></summary>
        <dl>{''.join(fields)}</dl><div class="thread"></div>
        </details>"""
    return key, markup


def evidence_links(refs):
    links = []
    for label, path in re.findall(r"\[([^\]]+)\]\(([^)]+)\)", refs):
        if not re.fullmatch(r"(?:[\w-]+/)*[\w.-]+\.md", path):
            raise ValueError(path)
        links.append(f'<a href="{path}" target="_blank" rel="noopener">{escape(label)} ↗</a>')
    if not links:
        raise ValueError(refs)
    return "　".join(links)


def bold(text):
    return re.sub(r"\*\*(.*?)\*\*", r"<strong>\1</strong>", escape(text))


def feedback_view(history):
    rows = feedback.records(DOCS.parent)
    # Editorial summaries are separate from signed receipts. Never attach a
    # snapshot to a changed history, an empty inbox or a different revision.
    briefs = {}
    source = json.loads((HERE / "briefs.json").read_text(encoding="utf-8"))
    for row in rows:
        key = row["note"]["id"]
        brief = source.get(key)
        if brief and feedback.fingerprint(row) == brief["history"]:
            title = brief.get("title", "")
            subjects = title.get("events", {}) if isinstance(title, dict) else {}
            question = title.get("question") if isinstance(title, dict) else title
            if not isinstance(question, str) or not isinstance(subjects, dict):
                raise ValueError(f"{key} invalid brief title")
            indices = {str(i + 1) for i in range(len(row["events"]))}
            for index, text in subjects.items():
                if not (
                    index in indices
                    and isinstance(text, str)
                    and 0 < len(text.strip()) <= 32
                ):
                    raise ValueError(f"{key} invalid receipt subject {index}")
            briefs[key] = {
                k: brief[k] for k in ("title", "answer", "next") if k in brief
            }
            if "study" in brief:
                # References address published observations only. Resolve at build
                # time so that locally added entries cannot displace a citation.
                ref = brief["study"]
                match = re.fullmatch(r"(\d+\.\d+)@([a-f0-9]{7,64})", ref) if isinstance(ref, str) else None
                if not match or not brief.get("answer"):
                    raise ValueError(f"{key} invalid study reference")
                number, revision = match.groups()
                item_id = "core-" + number.replace(".", "-")
                hits = [i for i, entry in enumerate(history.get(item_id, []))
                        if re.match(revision + r"(?![0-9a-f])", entry["version"])]
                if len(hits) != 1:
                    raise ValueError(f"{key} missing or ambiguous study {ref}")
                briefs[key]["study"] = [item_id, hits[0]]
    return {"rows": rows, "labels": feedback.LABELS, "briefs": briefs}


def render():
    body, footer = (DOCS / "design-guide.md").read_text(encoding="utf-8").strip().split("\n---\n")
    intro, *sections = body.split("\n## ")
    title, links, lead, detail = intro.strip().split("\n\n")
    edition = re.search(r"\[交互讨论稿 (\d+)\]", links).group(1)
    cards, topics, history = [], [], {}
    seen = set()
    for section in sections:
        head, *rows = section.strip().split("\n### ")
        heading, principle = filter(None, head.splitlines())
        index, category, question = re.fullmatch(r"(\d{2,}) · (.+)　(.+)", heading).groups()
        if not int(index) or index != str(int(index)).zfill(2) or index in seen:
            raise ValueError(heading)
        seen.add(index)
        rows[-1], refs = rows[-1].rsplit("\n\n", 1)
        cases = sorted(item(row, index, history) for row in rows)
        if len({key[2] for key, _ in cases}) != len(cases):
            raise ValueError("Duplicate item in " + index)
        rendered = "".join(markup for _, markup in cases).replace("<details ", "<details open ", 1)
        category = escape(category)
        topics.append(f'<a href="#q{index}"><b>{index}</b>{category}</a>')
        cards.append(f"""<article id="q{index}" data-no="{index}">
        <header><span class="section"><b>{index}</b> {category}</span>
        <button type="button" class="add-item" aria-label="{category}，新增条目">＋ 新增条目</button></header>
        <h2>{escape(question)}</h2>
        <p class="rule">{escape(principle.split("　", 1)[1])}</p>
        <div class="items">{rendered}</div>
        <footer><span>{evidence_links(refs)}</span>
        <button type="button" class="new" aria-label="给第 {index} 类写意见">给大类写意见</button></footer>
        <div class="notes"></div>
        </article>""")
    template = Template((HERE / "layout.html").read_text(encoding="utf-8"))
    figures = "\n".join((HERE / name).read_text(encoding="utf-8") for name in FIGURES)
    numbers = re.findall(r'^[ \t]*register\("([0-9]+\.[0-9]+)"', figures, re.MULTILINE)
    targets = set(re.findall(r'^### (\d+\.\d+) · ', body, re.MULTILINE))
    if len(numbers) != len(set(numbers)) or set(numbers) - targets:
        raise ValueError("Duplicate or unknown guide figure")
    return template.substitute(
        title=escape(title.removeprefix("# ")), edition=edition,
        lead=bold(lead), detail=bold(detail), topics="\n".join(topics), cards="\n".join(cards),
        guide="".join(f"<p>{bold(p)}</p>" for p in footer.strip().split("\n\n")), history=json.dumps(history, ensure_ascii=False).replace("<", r"\u003c"),
        feedback=json.dumps(feedback_view(history),
                            ensure_ascii=False).replace("<", r"\u003c"),
        js=(HERE / "guide.js").read_text(encoding="utf-8"),
        figures=figures,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check the generated file without changing it")
    args = parser.parse_args()
    html = render()
    destination = DOCS / "design-guide.html"
    if args.check:
        if destination.read_text(encoding="utf-8") != html:
            raise SystemExit("Regenerate docs/design-guide.html with python3 docs/reader/guide/build.py")
        for path in re.findall(r'href="([^"#]+)(?:#[^"]*)?"', html):
            if not (DOCS / path).is_file():
                raise SystemExit("Missing guide link: " + path)
    else:
        destination.write_text(html, encoding="utf-8")
