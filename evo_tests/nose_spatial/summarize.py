#!/usr/bin/env python3
"""Collate CI case metrics and select the minimum-ABS feasible case."""
import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    records = []
    for path in sorted(args.input.rglob('metrics.json')):
        try:
            record = json.loads(path.read_text())
            record['_artifact_path'] = str(path.relative_to(args.input))
            records.append(record)
        except Exception as exc:
            records.append({'_artifact_path': str(path.relative_to(args.input)), 'status': 'unreadable', 'error': str(exc)})
    valid = [r for r in records if r.get('status') == 'ok']
    feasible = [r for r in valid if r.get('feasible') is True]
    def abs_volume(record):
        return float(record.get('metrics', {}).get('abs_volume_mm3', float('inf')))
    selected = min(feasible, key=abs_volume) if feasible else None
    summary = {
        'case_count': len(records),
        'completed_count': len(valid),
        'feasible_count': len(feasible),
        'selected': selected,
        'ranking': sorted([
            {
                'radius_mm': r.get('radius_mm'),
                'core_mm': r.get('core_mm'),
                'feasible': r.get('feasible'),
                'abs_volume_mm3': r.get('metrics', {}).get('abs_volume_mm3'),
                'abs_stress_max_mpa': r.get('metrics', {}).get('abs_stress_max_mpa'),
                'foam_root_stress_mpa': r.get('metrics', {}).get('foam_root_stress_mpa'),
                'foam_run_length_mm': r.get('metrics', {}).get('foam_run_length_mm'),
                'checks': r.get('checks'),
                'artifact': r.get('_artifact_path'),
            }
            for r in valid
        ], key=lambda r: (not bool(r['feasible']), float(r['abs_volume_mm3'] or float('inf')))),
        'errors': [r for r in records if r.get('status') != 'ok'],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(summary, indent=2, default=float))
    print(json.dumps(summary, indent=2, default=float))


if __name__ == '__main__':
    main()
