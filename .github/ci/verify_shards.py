"""Check the complete collection and the four same-attempt artifact bundles."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET


def load_nodeids(path, *, xdist):
    data = json.loads(path.read_text(encoding='utf-8'))
    ids, workers = data['ids'], data['workers']
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) and i for i in ids):
        raise ValueError(f'invalid or empty collection: {path.name}')
    if len(ids) != len(set(ids)):
        raise ValueError(f'duplicate node ID: {path.name}')
    if (not isinstance(workers, dict) or bool(workers) != xdist
            or any(other != ids for other in workers.values())):
        raise ValueError(f'unexpected or inconsistent xdist collections: {path.name}')
    return Counter(ids)


def compare(expected, actual, label):
    lost, added = expected - actual, actual - expected
    print(f'{label}: LOST={sum(lost.values())} ADDED={sum(added.values())}')
    for key, diff in [('LOST', lost), ('ADDED', added)]:
        for nodeid, count in sorted(diff.items()):
            print(f'{key} {count} {nodeid}')
    return not lost and not added


def verify(base, bundle):
    expected = load_nodeids(base, xdist=False)
    collected = Counter()
    failed = False
    for shard in range(1, 5):
        prefix = f'suite-completa-shard-{shard}'
        ids = load_nodeids(bundle / f'nodeids-shard-{shard}.json', xdist=True)
        collected.update(ids)
        report = ET.parse(bundle / f'{prefix}.xml')
        suite = report.getroot().find('testsuite')
        if suite is None or len(report.getroot()) != 1:
            raise ValueError(f'shard {shard}: expected one JUnit testsuite')
        seen = Counter()
        counts = Counter()
        for case in suite.findall('testcase'):
            found = [p.get('value') for p in case.findall('./properties/property')
                     if p.get('name') == 'odt_nodeid']
            if len(found) != 1 or not found[0]:
                raise ValueError(f'shard {shard}: JUnit testcase has no unique exact node ID')
            seen.update(found)
            for tag in ('failure', 'error', 'skipped'):
                counts[tag] += sum(1 for _ in case.iter(tag))
        # Pytest includes passing subtests in the header, but not as testcase elements.
        if int(suite.attrib['tests']) < sum(seen.values()):
            raise ValueError(f'shard {shard}: JUnit tests header smaller than testcase count')
        for attr, count in [('failures', counts['failure']), ('errors', counts['error']),
                            ('skipped', counts['skipped'])]:
            if int(suite.attrib[attr]) != count:
                raise ValueError(f'shard {shard}: inconsistent JUnit {attr} total')
        status = json.loads((bundle / f'status-shard-{shard}.json').read_text(encoding='utf-8'))
        if any(type(status[key]) is not int or status[key] < 0
               for key in ('pytest', 'tee', 'elapsed_seconds')):
            raise ValueError(f'shard {shard}: invalid exit or timing metadata')
        log = bundle / f'suite-output-shard-{shard}.log'
        if not log.is_file() or not log.stat().st_size:
            raise ValueError(f'shard {shard}: missing or empty log')
        failed |= not compare(ids, seen, f'shard {shard} collection vs JUnit')
        b = counts['failure'] + counts['error']
        print(f'shard {shard}: tests={sum(seen.values())} B={b} skips={counts["skipped"]} status={status}')
        failed |= bool(b or status['pytest'] != 0 or status['tee'] != 0)
    failed |= not compare(expected, collected, 'full collection vs four shards')
    return int(failed)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('collection', type=Path)
    parser.add_argument('shards', type=Path)
    args = parser.parse_args()
    try:
        sys.exit(verify(args.collection, args.shards))
    except (OSError, ET.ParseError, ValueError, TypeError, KeyError) as exc:
        print(f'Invalid or incomplete evidence: {exc}', file=sys.stderr)
        sys.exit(1)
