"""Gate por nodeid: falhas NOVAS da suite atual contra a main anterior.

Uso: suite_nodeid_gate.py ATUAL.xml ANTERIOR.xml [--out novas.txt]
Sai 1 se existir nodeid falhando (failure/error) agora que NAO falhava antes
(inclui nodeid ausente antes). Contagem nao basta: trocar uma falha por outra
mantem o total. Sem rede, sem segredos, so le dois junit.xml.
"""
from __future__ import annotations

import argparse
import sys
import xml.etree.ElementTree as ET


def falhas(path: str) -> set[str]:
    out: set[str] = set()
    for tc in ET.parse(path).getroot().iter("testcase"):
        if tc.find("failure") is not None or tc.find("error") is not None:
            out.add(f"{tc.get('classname', '')}::{tc.get('name', '')}")
    return out


def novas(atual: str, anterior: str) -> list[str]:
    return sorted(falhas(atual) - falhas(anterior))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("atual")
    ap.add_argument("anterior")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    n = novas(a.atual, a.anterior)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            fh.write("\n".join(n) + ("\n" if n else ""))
    for x in n:
        print(f"NOVA {x}")
    print(f"novas={len(n)}")
    return 1 if n else 0


if __name__ == "__main__":
    sys.exit(main())
