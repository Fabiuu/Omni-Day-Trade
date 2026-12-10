#!/usr/bin/env python3
"""Guard de nodeids: compara o junit da suite completa com o baseline versionado.

Uso (CI):  python scripts/check_nodeids_guard.py --junit suite-completa.xml
Gerar baseline a partir do junit da main:  ... --junit X.xml --gerar

Codigos de saida (o CI deve falhar em QUALQUER rc != 0):
  0  ok (nodeids novos sao so informativos)
  1  reprovado: nodeid do baseline PERDIDO, ou skip novo / skip sem motivo
  2  erro: junit ausente, vazio ou malformado; baseline ilegivel
O baseline e o conjunto de nodeids unicos (dedup classname+name) do junit da
main no head do merge. Remover teste de proposito exige atualizar o baseline
na mesma PR, com justificativa no commit.
"""
from __future__ import annotations

import argparse
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

AQUI = Path(__file__).resolve().parent
BASELINE = AQUI / "nodeids_baseline.txt"
SKIPS = AQUI / "skips_baseline.txt"


class ErroEntrada(Exception):
    pass


def nodeid(classname: str, name: str) -> str:
    """classname pontilhado -> path.py; ultimo segmento Capitalizado -> Class::."""
    partes = classname.split(".")
    if partes and partes[-1][:1].isupper() and len(partes) > 1:
        base = "/".join(partes[:-1]) + ".py::" + partes[-1] + "::"
    else:
        base = "/".join(partes) + ".py::"
    return base + name


def ler_junit(caminho: Path):
    """Devolve (nodeids, skips{nodeid: motivo}, B)."""
    try:
        raiz = ET.parse(caminho).getroot()
    except (OSError, ET.ParseError) as exc:
        raise ErroEntrada(f"junit ilegivel: {exc}") from exc
    ids: set[str] = set()
    skips: dict[str, str] = {}
    falhas = 0
    for tc in raiz.iter("testcase"):
        nid = nodeid(tc.get("classname") or "", tc.get("name") or "")
        ids.add(nid)
        for filho in tc:
            if filho.tag in ("failure", "error"):
                falhas += 1
            elif filho.tag == "skipped":
                skips[nid] = (filho.get("message") or "").strip()
    if not ids:
        raise ErroEntrada("junit sem nenhum testcase")
    return ids, skips, falhas


def ler_baseline(caminho: Path) -> set[str]:
    try:
        linhas = caminho.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ErroEntrada(f"baseline ilegivel: {exc}") from exc
    ids = {ln for ln in linhas if ln.strip()}
    if not ids:
        raise ErroEntrada("baseline vazio")
    return ids


def ler_skips(caminho: Path) -> dict[str, str]:
    try:
        linhas = caminho.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ErroEntrada(f"skips baseline ilegivel: {exc}") from exc
    out: dict[str, str] = {}
    for ln in linhas:
        if not ln.strip() or ln.startswith("#"):
            continue
        nid, _, motivo = ln.partition("\t")
        out[nid] = motivo.strip()
    return out


def comparar(ids, skips, base_ids, base_skips):
    perdidos = sorted(base_ids - ids)
    novos = sorted(ids - base_ids)
    skips_novos = sorted(s for s in skips if s not in base_skips)
    sem_motivo = sorted(s for s in skips if not skips[s] and not base_skips.get(s))
    return perdidos, novos, skips_novos, sem_motivo


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--junit", required=True)
    ap.add_argument("--baseline", default=str(BASELINE))
    ap.add_argument("--skips", default=str(SKIPS))
    ap.add_argument("--gerar", action="store_true",
                    help="grava o baseline de nodeids a partir do junit e sai")
    args = ap.parse_args(argv)
    try:
        ids, skips, falhas = ler_junit(Path(args.junit))
        if args.gerar:
            Path(args.baseline).write_text(
                "\n".join(sorted(ids)) + "\n", encoding="utf-8")
            print(f"baseline gravado: {len(ids)} nodeids unicos")
            return 0
        base_ids = ler_baseline(Path(args.baseline))
        base_skips = ler_skips(Path(args.skips))
    except ErroEntrada as exc:
        print(f"GUARD ERRO (rc 2): {exc}", file=sys.stderr)
        return 2
    perdidos, novos, skips_novos, sem_motivo = comparar(
        ids, skips, base_ids, base_skips)
    print(f"junit: {len(ids)} nodeids unicos, skips={len(skips)}, B={falhas}")
    print(f"baseline: {len(base_ids)} nodeids; LOST={len(perdidos)} "
          f"NEW={len(novos)} skips_novos={len(skips_novos)}")
    if novos:
        print(f"AVISO: {len(novos)} nodeid(s) novo(s) fora do baseline "
              "(informativo; atualize o baseline na PR).")
    rc = 0
    for titulo, lista in (("PERDIDO", perdidos), ("SKIP NOVO", skips_novos),
                          ("SKIP SEM MOTIVO", sem_motivo)):
        for nid in lista:
            print(f"{titulo}: {nid}")
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
