"""Report git porcelain without printing unexpected path components or file contents."""
import re
import subprocess


KNOWN_GENERATED = re.compile(
    r"(?:data\.db|C:\\omnidayt/logs/erros\.log|shard-[1-4]\.txt|"
    r"data/readonly_deriv/test/\.?candles_R_100_60s\."
    r"(?:csv(?:\.lock)?|db|provenance\.json(?:\.lock)?))"
)


def main():
    output = subprocess.check_output(
        ['git', 'status', '--porcelain=v1', '-z', '--untracked-files=all', '--ignored=matching'],
    )
    rows = iter(output.decode('utf-8', errors='replace').split('\0'))
    unknown = 0
    for row in rows:
        if not row:
            continue
        status, path = row[:2], row[3:]
        if 'R' in status or 'C' in status:
            next(rows, None)  # second path, never echoed
        if KNOWN_GENERATED.fullmatch(path):
            print(f'{status} {path}')
        elif status != '!!':
            unknown += 1
    print(f'Outro(s) caminho(s) alterado(s), nome omitido: {unknown}')


if __name__ == '__main__':
    main()
