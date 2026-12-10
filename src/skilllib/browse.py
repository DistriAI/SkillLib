"""Write a static HTML tree for reading the skill index.

The pages follow the index hierarchy: domain, scenario, then skill. Each skill
page lists the repository that holds it. A combined skill lists every peer
repository.
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

from skilllib.sorting.build import INDEX_PATH

BROWSE_PATH = Path("docs") / "library"
_UNSAFE = re.compile(r"[^a-z0-9._-]+")
_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{title}</title>
<style>
body {{ font: 14px/1.45 ui-monospace, monospace; margin: 1.5rem; }}
a {{ color: #0645ad; }}
table {{ border-collapse: collapse; width: 100%; }}
th, td {{ text-align: left; padding: 0.2rem 0.7rem 0.2rem 0; vertical-align: top; }}
th {{ border-bottom: 1px solid #ccc; }}
.crumbs {{ margin-bottom: 1rem; }}
.meta {{ color: #444; }}
pre {{ white-space: pre-wrap; background: #f6f6f6; padding: 0.8rem; }}
</style>
</head>
<body>
{body}
</body>
</html>
"""


def load_package_decisions(path: Path) -> dict[str, dict]:
    """Map a normalized skill name to its package-pass record.

    The served catalog is still the skill index. These records say what the
    package check decided for an overlapping name.
    """

    found: dict[str, dict] = {}
    if not path.is_file():
        return found
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        name = item.get("name")
        if name:
            found[str(name)] = item
    return found


def write_browse_site(
    index: dict,
    destination: Path,
    descriptions: dict[str, str] | None = None,
    decisions: dict[str, dict] | None = None,
) -> dict:
    """Write the HTML tree and return counts of the pages created.

    ``descriptions`` maps a routing-card id to the card description. Each skill
    page includes that text when the card has one. ``decisions`` maps a skill
    name to a package-pass record. A skill page shows that record beside the
    leading skill search still offers.
    """

    destination.mkdir(parents=True, exist_ok=True)
    descriptions = descriptions or {}
    decisions = decisions or {}
    domains = index.get("domains") or []
    domain_rows = []
    pages = 1
    for domain in domains:
        domain_slug = _unique_slug(domain["name"], set())
        domain_dir = destination / domain_slug
        domain_dir.mkdir(parents=True, exist_ok=True)
        skill_count = sum(len(scenario.get("skills") or []) for scenario in domain.get("scenarios") or [])
        domain_rows.append((domain["name"], domain_slug, len(domain.get("scenarios") or []), skill_count))
        pages += _write_domain(domain, domain_dir, descriptions, decisions)
    pages += _write_packages(destination, decisions)
    _write(
        destination / "index.html",
        "Skill domains",
        _crumbs([], 0)
        + "<h1>Skill domains</h1>"
        + (
            '<p><a href="packages/index.html">Package relations</a> are the overlap categories. '
            "The Kind column is the served catalog, which search still uses. "
            "A package relation does not rename that kind.</p>"
            if decisions else ""
        )
        + _table(
            ["Domain", "Scenarios", "Skills"],
            [
                [f'<a href="{html.escape(slug)}/index.html">{html.escape(name)}</a>', str(scenarios), str(skills)]
                for name, slug, scenarios, skills in domain_rows
            ],
        ),
    )
    return {"pages": pages, "domains": len(domains)}


def _write_domain(
    domain: dict,
    directory: Path,
    descriptions: dict[str, str],
    decisions: dict[str, dict],
) -> int:
    used: set[str] = set()
    rows = []
    pages = 1
    for scenario in domain.get("scenarios") or []:
        slug = _unique_slug(scenario["name"], used)
        scenario_dir = directory / slug
        scenario_dir.mkdir(parents=True, exist_ok=True)
        skills = scenario.get("skills") or []
        rows.append((scenario["name"], slug, len(skills)))
        pages += _write_scenario(
            domain["name"], directory.name, slug, scenario, scenario_dir, descriptions, decisions,
        )
    _write(
        directory / "index.html",
        domain["name"],
        _crumbs([(domain["name"], None)], 1)
        + f"<h1>{html.escape(domain['name'])}</h1>"
        + f'<p><a href="../families/{html.escape(directory.name)}.html">Families in this domain</a></p>'
        + _table(
            ["Scenario", "Skills"],
            [
                [f'<a href="{html.escape(slug)}/index.html">{html.escape(name)}</a>', str(count)]
                for name, slug, count in rows
            ],
        ),
    )
    return pages


def _write_scenario(
    domain_name: str,
    domain_slug: str,
    scenario_slug: str,
    scenario: dict,
    directory: Path,
    descriptions: dict[str, str],
    decisions: dict[str, dict],
) -> int:
    used: set[str] = set()
    rows = []
    pages = 1
    for skill in scenario.get("skills") or []:
        slug = _unique_slug(skill["name"], used)
        filename = f"{slug}.html"
        repos = _repositories(skill)
        repo_text = ", ".join(html.escape(item[0]) for item in repos) or "—"
        package = _package_label(decisions.get(skill["name"]))
        rows.append((skill["name"], filename, skill.get("kind") or "", package, repo_text))
        card_name = f"{domain_slug}--{scenario_slug}--{slug}.html"
        _write_skill(
            domain_name,
            scenario["name"],
            skill,
            directory / filename,
            card_href=f"../../cards/{card_name}",
            description=descriptions.get(_skill_card_id(skill)) or "",
            decision=decisions.get(skill["name"]),
        )
        pages += 1
    _write(
        directory / "index.html",
        scenario["name"],
        _crumbs([(domain_name, "../index.html"), (scenario["name"], None)], 2)
        + f"<h1>{html.escape(scenario['name'])}</h1>"
        + _table(
            ["Skill", "Served kind", "Package relation", "Repository"],
            [
                [
                    f'<a href="{html.escape(filename)}">{html.escape(name)}</a>',
                    html.escape(kind),
                    html.escape(package),
                    repos,
                ]
                for name, filename, kind, package, repos in rows
            ],
        ),
    )
    return pages


def _skill_card_id(skill: dict) -> str:
    leader = skill.get("leader") or {}
    if skill.get("kind") == "combined":
        return leader.get("skill_id") or f"combined::{skill.get('name') or 'unnamed'}"
    return leader.get("occurrence_id") or f"skill::{skill.get('name') or 'unnamed'}"


def _write_skill(
    domain_name: str,
    scenario_name: str,
    skill: dict,
    path: Path,
    card_href: str = "",
    description: str = "",
    decision: dict | None = None,
) -> None:
    leader = skill.get("leader") or {}
    lines = [
        _crumbs(
            [
                (domain_name, "../index.html"),
                (scenario_name, "index.html"),
                (skill["name"], None),
            ],
            2,
        ),
        f"<h1>{html.escape(skill['name'])}</h1>",
    ]
    if card_href:
        lines.append(f'<p class="meta"><a href="{html.escape(card_href)}">Skill card</a></p>')
    lines.append(
        f"<p class=\"meta\">Served kind: {html.escape(skill.get('kind') or '')}</p>"
    )
    lines.append(_package_block(decision))
    description = description.strip()
    if description:
        lines.append(f"<p>{html.escape(description)}</p>")
    rationale = (skill.get("rationale") or "").strip()
    if rationale and rationale != description:
        lines.append(f"<p>{html.escape(rationale)}</p>")
    lines.append("<h2>Repositories</h2>")
    lines.append(_repo_table(_repositories(skill)))
    variants = skill.get("variants") or []
    if variants:
        lines.append("<h2>Other copies</h2>")
        lines.append(
            _table(
                ["Role", "Repository", "Path"],
                [[html.escape(item.get("role") or ""), _repo_link(item), f"<code>{html.escape(item.get('path') or '')}</code>"] for item in variants],
            )
        )
    instruction = leader.get("instruction") or ""
    if instruction:
        lines.append("<h2>Combined skill</h2>")
        lines.append(f"<pre>{html.escape(instruction[:12000])}</pre>")
    _write(path, skill["name"], "".join(lines))


def _package_label(decision: dict | None) -> str:
    if not decision:
        return "—"
    return str(decision.get("relation") or "—")


def _package_block(decision: dict | None) -> str:
    """The package-pass record. Search still offers the leading skill above it."""

    if not decision:
        return ""
    relation = html.escape(str(decision.get("relation") or ""))
    file_relation = html.escape(str(decision.get("file_relation") or ""))
    rationale = html.escape(str(decision.get("rationale") or "").strip())
    lines = [
        "<h2>Package relation</h2>",
        f'<p class="meta">{relation}</p>',
        f"<p class=\"meta\">File check: {file_relation}</p>",
    ]
    if rationale:
        lines.append(f"<p>{rationale}</p>")
    lines.append(
        "<p class=\"meta\">The served kind above is what search offers. "
        "The package relation is a separate decision and does not rename that kind. "
        "The file check is the evidence for the relation, not another category.</p>"
    )
    return "".join(lines)


def _write_packages(destination: Path, decisions: dict[str, dict]) -> int:
    """One page of counts from the package-pass log. Zero pages when there is no log."""

    if not decisions:
        return 0
    by_relation: dict[str, int] = {}
    by_file: dict[str, int] = {}
    text_only = 0
    for item in decisions.values():
        relation = str(item.get("relation") or "unresolved")
        file_relation = str(item.get("file_relation") or "")
        by_relation[relation] = by_relation.get(relation, 0) + 1
        by_file[file_relation] = by_file.get(file_relation, 0) + 1
        if file_relation == "text_only":
            text_only += 1
    relation_rows = [
        [html.escape(name), str(by_relation[name])]
        for name in sorted(by_relation)
    ]
    file_rows = [
        [html.escape(name), str(by_file[name])]
        for name in sorted(by_file)
    ]
    body = (
        _crumbs([], 1)
        + "<h1>Package relations</h1>"
        + "<p>An overlapping name has one package relation: "
        + "equivalent, complementary, incompatible, or unresolved. "
        + "A name that occurs once stays a served kind of separate and is not in this list.</p>"
        + "<p>The served kinds authentic and combined are the October catalog. "
        + "Search still offers those kinds. Authentic is not the same decision as equivalent, "
        + "and combined is not the same decision as complementary.</p>"
        + "<p>The file check is evidence for the relation. "
        + "A byte conflict is why a relation is incompatible. It is not a second overlap type.</p>"
        + f"<p>{len(decisions)} overlapping names were checked. "
        + f"{text_only} of them had no package files, so the relation came from the skill text.</p>"
        + "<h2>Package relation</h2>"
        + _table(["Package relation", "Clusters"], relation_rows)
        + "<h2>File check</h2>"
        + _table(["File check", "Clusters"], file_rows)
    )
    _write(destination / "packages" / "index.html", "Package relations", body)
    return 1


def _repositories(skill: dict) -> list[tuple[str, str, str]]:
    """Return ``(repository, path, html_url)`` for the skill's source copies."""

    leader = skill.get("leader") or {}
    if leader.get("repository"):
        return [(leader["repository"], leader.get("path") or "", leader.get("html_url") or "")]
    found = []
    for item in skill.get("variants") or []:
        if item.get("role") == "peer" and item.get("repository"):
            found.append((item["repository"], item.get("path") or "", item.get("html_url") or ""))
    return found


def _repo_table(rows: list[tuple[str, str, str]]) -> str:
    return _table(
        ["Repository", "Path"],
        [[_link(url, repository), f"<code>{html.escape(path)}</code>"] for repository, path, url in rows],
    )


def _repo_link(item: dict) -> str:
    return _link(item.get("html_url") or "", item.get("repository") or "")


def _link(url: str, label: str) -> str:
    safe = html.escape(label)
    if not url:
        return safe
    return f'<a href="{html.escape(url, quote=True)}">{safe}</a>'


def _crumbs(parts: list[tuple[str, str | None]], depth: int) -> str:
    root = "../" * depth + "index.html" if depth else "index.html"
    crumbs = [f'<p class="crumbs"><a href="{root}">domains</a>']
    for name, href in parts:
        label = html.escape(name)
        crumbs.append(f' / <a href="{html.escape(href)}">{label}</a>' if href else f" / {label}")
    crumbs.append("</p>")
    return "".join(crumbs)


def _table(headers: list[str], rows: list[list[str]]) -> str:
    head = "".join(f"<th>{html.escape(item)}</th>" for item in headers)
    body = []
    for row in rows:
        body.append("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>")
    return "<table><thead><tr>" + head + "</tr></thead><tbody>" + "".join(body) + "</tbody></table>"


def _write(path: Path, title: str, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_PAGE.format(title=html.escape(title), body=body), encoding="utf-8")


def _unique_slug(value: str, used: set[str]) -> str:
    base = _UNSAFE.sub("-", value.strip().lower()).strip("-")[:80] or "item"
    slug = base
    number = 2
    while slug in used:
        slug = f"{base}-{number}"
        number += 1
    used.add(slug)
    return slug


def shelf_locations(index: dict) -> dict[str, dict]:
    """Map a leading skill id to its shelf page and skill-card page."""

    found: dict[str, dict] = {}
    for domain in index.get("domains") or []:
        domain_slug = _unique_slug(domain["name"], set())
        scenario_used: set[str] = set()
        for scenario in domain.get("scenarios") or []:
            scenario_slug = _unique_slug(scenario["name"], scenario_used)
            skill_used: set[str] = set()
            for skill in scenario.get("skills") or []:
                skill_slug = _unique_slug(skill.get("name") or "", skill_used)
                card_id = _skill_card_id(skill)
                card_file = f"{domain_slug}--{scenario_slug}--{skill_slug}.html"
                found[card_id] = {
                    "name": skill.get("name") or "",
                    "domain": domain.get("name") or "",
                    "domain_slug": domain_slug,
                    "scenario": scenario.get("name") or "",
                    "scenario_slug": scenario_slug,
                    "skill_slug": skill_slug,
                    "card_file": card_file,
                    "skill_href": f"../{domain_slug}/{scenario_slug}/{skill_slug}.html",
                    "card_href_from_skill": f"../../cards/{card_file}",
                    "family_href": f"../cards/{card_file}",
                }
    return found


def write_card_pages(
    cards: list[dict],
    locations: dict[str, dict],
    root: Path,
    decisions: dict[str, dict] | None = None,
) -> Path:
    """Write one skill-card page for each leading skill, linked to its skill page."""

    destination = root / BROWSE_PATH / "cards"
    destination.mkdir(parents=True, exist_ok=True)
    decisions = decisions or {}
    for card in cards:
        place = locations.get(card.get("id") or "")
        if place is None:
            continue
        provenance = card.get("provenance") or {}
        lines = [
            '<p class="crumbs"><a href="../index.html">domains</a> / '
            f'<a href="../families/index.html">families</a> / '
            f'<a href="../families/{html.escape(place["domain_slug"])}.html">{html.escape(place["domain"])}</a> / '
            f'{html.escape(card.get("name") or "")}</p>',
            f'<h1>{html.escape(card.get("name") or "")}</h1>',
            f'<p class="meta">Served kind: {html.escape(card.get("kind") or "")}</p>',
            _package_block(decisions.get(card.get("name") or "")),
        ]
        description = (card.get("description") or "").strip()
        if description:
            lines.append(f"<p>{html.escape(description)}</p>")
        lines.append(_scope_list("When to use", card.get("positive_scope") or []))
        lines.append(_scope_list("When not to use", card.get("negative_scope") or []))
        lines.append(f'<p><a href="{html.escape(place["skill_href"])}">Skill page</a></p>')
        repository = provenance.get("repository") or ""
        path = provenance.get("path") or ""
        url = provenance.get("html_url") or ""
        if repository or path:
            lines.append("<h2>Source</h2>")
            lines.append(_repo_table([(repository, path, url)] if repository else []))
        if provenance.get("conflict_note"):
            lines.append("<h2>Conflict</h2>")
            lines.append(f"<pre>{html.escape(provenance['conflict_note'][:12000])}</pre>")
        _write(destination / place["card_file"], card.get("name") or "skill", "".join(lines))
    return destination


def _scope_list(title: str, items: list) -> str:
    if not items:
        return ""
    rows = "".join(f"<li>{html.escape(str(item))}</li>" for item in items)
    return f"<h2>{html.escape(title)}</h2><ul>{rows}</ul>"


def load_index(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def default_index_path(root: Path) -> Path:
    return root / INDEX_PATH
