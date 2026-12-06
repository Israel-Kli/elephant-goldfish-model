# Copyright 2026 Google LLC.
# SPDX-License-Identifier: Apache-2.0

"""The OpenCode V2 required-reads table must follow the canonical stage tables in skills/."""

import json
import os
from pathlib import Path
import re
import runpy

ROOT = Path(__file__).resolve().parents[2]
MODULE = runpy.run_path(str(ROOT / "tests/integration/opencode_v2_required_reads.py"))
TABLE = MODULE["TABLE"]


def canonical() -> dict:
    brainstorm = (ROOT / "skills/egm-brainstorm/SKILL.md").read_text(encoding="utf-8")
    listed = re.search(r"`\[(egm-[a-z-]+(?:,\s+egm-[a-z-]+)+)\]`", brainstorm)
    stages = {"brainstorm": {reviewer: {} for reviewer in re.split(r",\s+", listed[1])}}
    review = (ROOT / "skills/egm-review/SKILL.md").read_text(encoding="utf-8")
    for row in re.findall(r"^\| \*\*(\d+): [^|]*\|[^|]*\|([^|]*)\|", review, re.MULTILINE):
        number, cell = row
        reviewers = re.findall(r"(egm-[a-z-]+)`? (?:\(`?agents/|at `agents/)", cell)
        mapping = re.search(r"standards `(\{.*?\})`", cell)
        standards = json.loads(mapping[1]) if mapping else {}
        for reviewer in reviewers if not mapping else []:
            own = re.search(re.escape(reviewer) + r"`? \([^)]*standard `([a-z-]+)`", cell)
            shared = re.search(r"with `([a-z-]+-standard)`", cell) if len(reviewers) == 1 else None
            if own or shared:
                standards[reviewer] = (own or shared)[1]
        reports = re.findall(r"include `([a-z_]+\.md)` path", cell)
        stages[f"review-{number}"] = {
            reviewer: {
                **({"standard": standards[reviewer]} if reviewer in standards else {}),
                **({"reports": reports} if reports else {}),
            }
            for reviewer in reviewers
        }
    return stages


def test_table_matches_canonical_stages() -> None:
    assert TABLE == canonical()
    for stage in TABLE.values():
        for row in stage.values():
            if "standard" in row:
                assert (ROOT / "resources/document_standards" / f"{row['standard']}.md").is_file()


def test_compare_accepts_the_stage_reads_and_names_differences(tmp_path: Path) -> None:
    bundle = tmp_path / "bundle"
    (bundle / "agents").mkdir(parents=True)
    persona = bundle / "agents/zoom_out.md"
    persona.write_text("persona\n")
    standard = bundle / "resources/document_standards/zoom-out-standard.md"
    target, report = tmp_path / "design.md", tmp_path / "zoom_out_report.md"
    block = "Review.\n\n**EGM required reads:**\n\n"
    compare = MODULE["compare"]

    def one(reads: list[Path], stages: list[str]) -> dict:
        prompt = block + "".join(f"- `{path}`\n" for path in reads)
        [record] = compare([{"agent": "egm-zoom-out", "prompt": prompt}], stages, bundle, target, tmp_path)
        return record

    # The orchestrator may list the persona; the guard requires it either way.
    assert one([persona, target, standard], ["review-5", "review-8"])["stage"] == "review-5"
    assert one([target, standard, report], ["review-5", "review-8"])["stage"] == "review-8"
    missing = one([target], ["review-5"])
    assert (missing["stage"], missing["missing"], missing["extra"]) == (None, [os.path.realpath(standard)], [])
    extra = one([target, standard, tmp_path / "notes.md"], ["review-5"])
    assert (extra["stage"], extra["extra"]) == (None, [os.path.realpath(tmp_path / "notes.md")])
    assert one([], ["brainstorm"])["stage"] == "brainstorm"
    [undeclared] = compare([{"agent": "egm-zoom-out", "prompt": "Review."}], ["review-5"], bundle, target)
    assert (undeclared["declared"], undeclared["stage"]) == (None, None)
    # A reviewer the stage does not use never matches it.
    [stranger] = compare([{"agent": "egm-style", "prompt": block}], ["review-5"], bundle, target)
    assert stranger["stage"] is None
