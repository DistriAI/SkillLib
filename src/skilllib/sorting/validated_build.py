"""Build conflict decisions from the saved screen and the cached checkouts.

Singletons are counted and not sent to the model. Package identity runs
before any model call. Decisions append to ``catalog/validated_decisions.jsonl``
so a stopped run continues from the last finished cluster.
"""

from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from skilllib.sorting.config import JudgeConfig
from skilllib.sorting.llm import LLMClient, LLMError
from skilllib.sorting.llm_judge import judge_contents
from skilllib.sorting.package_identity import classify, manifest, skill_directory, superset_index
from skilllib.sorting.records import SkillOccurrence
from skilllib.sorting.screen import SCREEN_PATH, ScreenedCluster, cluster_from_record

DECISIONS_PATH = Path("catalog") / "validated_decisions.jsonl"
STATUS_PATH = Path("catalog") / "validated_status.json"
_SPACE = __import__("re").compile(r"\s+")


def build_validated(
    root: Path,
    config: JudgeConfig | None,
    *,
    workers: int = 4,
    max_clusters: int | None = None,
    progress=print,
) -> dict:
    root = root.resolve()
    screen_path = root / SCREEN_PATH
    if not screen_path.is_file():
        raise SystemExit(f"No screen at {screen_path}. The name clusters are the saved catalog/skill_screen.json.")
    progress(f"Loading {screen_path}")
    document = json.loads(screen_path.read_text(encoding="utf-8"))
    summary = document.get("summary") or {}
    done = _done_names(root / DECISIONS_PATH)
    progress(
        f"Screen clusters {summary.get('clusters')} "
        f"content {summary.get('content_clusters')} "
        f"already decided {len(done)}"
    )
    pending_llm: list[tuple[ScreenedCluster, dict]] = []
    seen = 0
    counts = _empty_counts()
    for raw in document.get("clusters") or []:
        if not raw.get("needs_llm"):
            continue
        if max_clusters is not None and seen >= max_clusters:
            break
        seen += 1
        name = raw.get("name") or ""
        if name in done:
            continue
        cluster = cluster_from_record(raw)
        record, llm_payload = _decide(root, cluster)
        if record is not None:
            _append(root / DECISIONS_PATH, record)
            counts[record["relation"]] = counts.get(record["relation"], 0) + 1
            _write_status(root, seen=seen, total=summary.get("content_clusters"), counts=counts, phase="package", llm_waiting=len(pending_llm))
            continue
        pending_llm.append((cluster, llm_payload))
        if seen % 50 == 0:
            progress(f"package identity {seen} content clusters, {len(pending_llm)} still need the model")
            _write_status(root, seen=seen, total=summary.get("content_clusters"), counts=counts, phase="package", llm_waiting=len(pending_llm))
    progress(f"Package identity finished. {len(pending_llm)} clusters need the model.")
    _write_status(root, seen=seen, total=summary.get("content_clusters"), counts=counts, phase="llm", llm_waiting=len(pending_llm))
    if config is None or not pending_llm:
        _write_status(root, seen=seen, total=summary.get("content_clusters"), counts=counts, phase="done", llm_waiting=len(pending_llm))
        return counts
    lock = threading.Lock()
    errors = 0

    def _one(item: tuple[ScreenedCluster, dict]) -> dict:
        cluster, payload = item
        decision = judge_contents(
            cluster.name,
            payload["packed"],
            complete=LLMClient(config).complete,
            cache_dir=root / ".cache" / "judge" / "validated",
            max_chars=6000,
        )
        relation = "equivalent" if decision.get("decision") == "authentic" else "complementary"
        if decision.get("judge") == "heuristic-fallback":
            relation = "unresolved"
        return {
            "name": cluster.name,
            "relation": relation,
            "file_relation": payload["file_relation"],
            "canonical_occurrence_id": decision.get("winner_occurrence_id"),
            "judge": decision.get("judge") or "llm",
            "occurrences": payload["occurrences"],
            "rationale": decision.get("rationale") or "",
        }

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {pool.submit(_one, item): item[0].name for item in pending_llm}
        finished = 0
        for future in as_completed(futures):
            name = futures[future]
            finished += 1
            try:
                record = future.result()
            except (LLMError, OSError, ValueError) as error:
                errors += 1
                record = {
                    "name": name,
                    "relation": "unresolved",
                    "file_relation": "llm_error",
                    "canonical_occurrence_id": None,
                    "judge": "llm-error",
                    "occurrences": [],
                    "rationale": str(error),
                }
            with lock:
                _append(root / DECISIONS_PATH, record)
                counts[record["relation"]] = counts.get(record["relation"], 0) + 1
                _write_status(
                    root,
                    seen=seen,
                    total=summary.get("content_clusters"),
                    counts=counts,
                    phase="llm",
                    llm_waiting=len(pending_llm) - finished,
                    llm_errors=errors,
                )
            if finished % 10 == 0 or finished == len(pending_llm):
                progress(f"model {finished}/{len(pending_llm)} errors {errors}")
    _write_status(root, seen=seen, total=summary.get("content_clusters"), counts=counts, phase="done", llm_waiting=0, llm_errors=errors)
    progress(f"Validated decisions written to {root / DECISIONS_PATH}")
    return counts


def _decide(root: Path, cluster: ScreenedCluster) -> tuple[dict | None, dict | None]:
    copies = cluster.content_copies or [copy for copy in cluster.copies if copy.include_content]
    if len(copies) < 2:
        copies = cluster.copies
    occurrences = [copy.occurrence for copy in copies if copy.include_content] or [copy.occurrence for copy in copies]
    directories = [skill_directory(root, item.repository, item.path) for item in occurrences]
    manifests = [manifest(directory) for directory in directories]
    file_relation = classify(manifests)
    base = {
        "name": cluster.name,
        "file_relation": file_relation,
        "occurrences": [item.occurrence_id for item in occurrences],
        "canonical_occurrence_id": None,
        "judge": "package",
    }
    if file_relation == "byte_conflict":
        return {**base, "relation": "incompatible", "rationale": "The same relative path has two different files."}, None
    if file_relation == "unresolved":
        return {**base, "relation": "unresolved", "rationale": "A checkout or a named package file is missing."}, None
    texts = [_text(directory) for directory in directories]
    identical = len({_normalize(text) for text in texts if text.strip()}) <= 1 and any(text.strip() for text in texts)
    if file_relation in {"file_equivalent", "file_superset"} and identical:
        index = superset_index(manifests)
        canonical = occurrences[index].occurrence_id if index is not None else occurrences[0].occurrence_id
        return {
            **base,
            "relation": "equivalent",
            "canonical_occurrence_id": canonical,
            "rationale": "Package files agree and the skill texts match. The superset is the copy to serve.",
        }, None
    packed = [
        (_screen_copy(occurrence), texts[index] if index < len(texts) else "")
        for index, occurrence in enumerate(occurrences)
    ]
    return None, {
        "file_relation": file_relation,
        "occurrences": [item.occurrence_id for item in occurrences],
        "packed": packed,
    }


def _screen_copy(occurrence: SkillOccurrence):
    from skilllib.sorting.screen import ScreenedCopy

    return ScreenedCopy(occurrence, 0.0, [], True)


def _text(directory: Path | None) -> str:
    if directory is None:
        return ""
    path = directory / "SKILL.md"
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")


def _normalize(text: str) -> str:
    return _SPACE.sub(" ", text).strip()


def _done_names(path: Path) -> set[str]:
    found: set[str] = set()
    if not path.is_file():
        return found
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        name = item.get("name")
        if name and item.get("judge") != "llm-error":
            found.add(name)
    return found


def _append(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def _empty_counts() -> dict[str, int]:
    return {name: 0 for name in ("equivalent", "complementary", "incompatible", "unresolved", "independent")}


def _write_status(root: Path, **fields) -> None:
    payload = {"updated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(), **fields}
    path = root / STATUS_PATH
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
