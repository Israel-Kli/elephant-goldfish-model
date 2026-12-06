# Copyright 2026 Google LLC.
# SPDX-License-Identifier: Apache-2.0

"""Compare the required reads an OpenCode V2 orchestrator declared with the canonical stage.

The guard enforces the list the orchestrator declares; it does not know which files the stage
requires. This reads an exported orchestrator session and checks every reviewer dispatch against
opencode_v2_required_reads.json plus the run's target and artifact directory.
"""

import argparse
import json
import os
from pathlib import Path
import re
import sys

TABLE = json.loads(Path(__file__).with_suffix('.json').read_text(encoding='utf-8'))
HEADER = 'EGM required reads:'


def declared(prompt: str) -> list[str] | None:
    """Parse the block as the guard does: bullets after the last header, Markdown tolerated."""
    at = prompt.rfind(HEADER)
    if at < 0:
        return None
    rest, *lines = prompt[at + len(HEADER):].split('\n')
    if rest.strip('*_ \t'):
        return None
    paths: list[str] = []
    for line in (value.strip() for value in lines):
        bullet = re.fullmatch(r'[-*]\s+[`"\']?(.+?)[`"\']?', line)
        if bullet:
            paths.append(bullet[1].strip())
        elif line or paths:
            break
    return paths


def expected(stage: str, reviewer: str, bundle: Path, target: Path | None, artifacts: Path | None) -> set[str] | None:
    row = TABLE[stage].get(reviewer)
    if row is None:
        return None
    paths = [] if stage == 'brainstorm' or target is None else [target]
    if 'standard' in row:
        paths.append(bundle / 'resources' / 'document_standards' / f'{row["standard"]}.md')
    paths += [(artifacts or Path.cwd()) / report for report in row.get('reports', [])]
    return {os.path.realpath(path) for path in paths}


def compare(dispatches: list[dict], stages: list[str], bundle: Path, target: Path | None = None,
            artifacts: Path | None = None) -> list[dict]:
    """Return one record per dispatch; `stage` is None when no named stage accepts its reads."""
    personas = {os.path.realpath(path) for path in (bundle / 'agents').glob('*.md')}
    records = []
    for dispatch in dispatches:
        reviewer, reads = dispatch.get('agent'), declared(str(dispatch.get('prompt', '')))
        # The guard always requires the persona, so listing it is redundant, not wrong.
        actual = None if reads is None else {os.path.realpath(path) for path in reads} - personas
        record = {'reviewer': reviewer, 'declared': reads, 'stage': None}
        for stage in stages:
            wanted = expected(stage, reviewer, bundle, target, artifacts)
            if wanted is None or actual is None:
                continue
            if actual == wanted:
                record.update(stage=stage, missing=[], extra=[])
                break
            record.setdefault('missing', sorted(wanted - actual))
            record.setdefault('extra', sorted(actual - wanted))
        records.append(record)
    return records


def dispatches_of(export: dict) -> list[dict]:
    return [part['state']['input'] for message in export.get('messages', []) if message.get('type') == 'assistant'
            for part in message.get('content', [])
            if part.get('type') == 'tool' and part.get('name') == 'subagent' and part.get('state', {}).get('input')]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--export', type=Path, required=True, help='`opencode session export` of the orchestrator')
    parser.add_argument('--install', type=Path, required=True, help='the V2 installation directory')
    parser.add_argument('--stage', choices=sorted(TABLE), action='append', required=True,
                        help='a stage the session ran; repeat for a session that ran several')
    parser.add_argument('--target', type=Path, help='the reviewed document; omit for a brainstorm')
    parser.add_argument('--artifacts', type=Path, help='the artifact directory holding stage reports')
    args = parser.parse_args()
    records = compare(dispatches_of(json.loads(args.export.read_text(encoding='utf-8'))), args.stage,
                      args.install / 'bundle', args.target, args.artifacts)
    print(json.dumps(records, indent=2))
    if not records or any(record['stage'] is None for record in records):
        sys.exit(1)


if __name__ == '__main__':
    main()
