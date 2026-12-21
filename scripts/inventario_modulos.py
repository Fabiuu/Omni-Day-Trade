"""Inventario reproduzivel dos modulos engine/*.py, gerado so do codigo.

Uso: python scripts/inventario_modulos.py [--out docs/INVENTARIO_MODULOS.md]
Sem --out imprime na saida padrao. So leitura (AST); nao roda nada do repo.

Para cada modulo: alcance a partir das 3 raizes (mesma regra de
scripts/checa_modulos.py), quem importa (AST, producao e testes), se tem
entrada propria (__main__) e se e citado em scripts de operacao. Os
modulos SEM import alcancavel recebem uma classe MECANICA (heuristica,
HIPOTESE para a decisao final):
  ativo via script   importado por script/ops/installer/portable fora das 3 raizes
  ferramenta         entrada propria, citado so em ops, ou nome de ferramenta/fixture
  faltando ligacao   pronto (com importador/teste) mas sem caminho a partir das raizes
  incompleto         idem, com marca de TODO/NotImplemented/stub no codigo
  morto              ninguem importa, sem teste, sem citacao em ops/doc
As classes A..E do docs/MAPA_MODULOS.md (decisao do dono) continuam sendo
dele; esta e a evidencia para decidir.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / 'scripts'))
import checa_modulos as cm  # noqa: E402

_FERR = re.compile(r'fixture|harness|rehears|smoke|hunter|replay|scaffold|'
                   r'audit|report')
_INC = re.compile(r'NotImplementedError|TODO|FIXME|XXX|scaffold|placeholder|'
                  r'stub', re.I)
_OPS_EXT = ('.ps1', '.bat', '.sh', '.yaml', '.yml')


def _rastreados(root):
    try:
        out = subprocess.run(['git', 'ls-files'], cwd=root, capture_output=True,
                             text=True, check=True).stdout.split()
        if out:
            return sorted(out)
    except Exception:
        pass
    return sorted(p.relative_to(root).as_posix() for p in Path(root).rglob('*')
                  if p.is_file() and '.git' not in p.parts
                  and '__pycache__' not in p.parts)


def _pkg_de(rel):
    return Path(rel).with_suffix('').as_posix().replace('/', '.').rpartition('.')[0]


def importadores(root):
    """{modulo_engine_rel: {'prod': set, 'test': set}} por AST (inclui
    relativos) mais citacao literal de caminho/ nome em importlib de testes."""
    root = Path(root)
    mods = {cm._nome(r): r for r in cm.modulos(root)}
    out = {r: {'prod': set(), 'test': set()} for r in mods.values()}
    arquivos = [f for f in _rastreados(root) if f.endswith('.py')]
    for f in arquivos:
        p = root / f
        try:
            texto = p.read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            continue
        alvo = 'test' if f.startswith('tests/') else 'prod'
        achados = set()
        for nome in cm._imports(p, _pkg_de(f)):
            partes = nome.split('.')
            for i in range(1, len(partes) + 1):
                cand = '.'.join(partes[:i])
                if cand in mods:
                    achados.add(mods[cand])
        if alvo == 'test':
            for rel in mods.values():
                if rel in texto:
                    achados.add(rel)
        for rel in achados:
            if rel != f:
                out[rel][alvo].add(f)
    return out


def citacoes_ops(root):
    """{modulo_engine_rel: [arquivos nao-.py que citam]} (ps1/bat/sh/yaml/md/txt)."""
    root = Path(root)
    mods = cm.modulos(root)
    textos = {}
    for f in _rastreados(root):
        if f.endswith(_OPS_EXT) or f.endswith(('.md', '.txt')):
            if f.startswith('docs/MAPA_MODULOS') or f.startswith(
                    'docs/MODULOS_SEM') or f.startswith('docs/INVENTARIO'):
                continue
            try:
                textos[f] = (root / f).read_text(encoding='utf-8',
                                                 errors='ignore')
            except OSError:
                pass
    out = {}
    for rel in mods:
        dotted = rel[:-3].replace('/', '.')
        base = Path(rel).stem
        out[rel] = sorted(f for f, t in textos.items()
                          if rel in t or dotted in t
                          or ('/' + base + '.py') in t
                          or ('\\' + base + '.py') in t)
    return out


def _legado(root):
    try:
        linhas = (Path(root) / 'docs' / 'MODULOS_LEGADO.txt').read_text(
            encoding='utf-8').splitlines()
    except OSError:
        return frozenset()
    return frozenset(x.strip() for x in linhas
                     if x.strip() and not x.startswith('#'))


def classifica(rel, prod, teste, ops, tem_main, marca_inc, sem,
               legado=frozenset()):
    prod_fora = sorted(x for x in prod if x not in sem)
    if not prod and not teste and not ops and not tem_main:
        return 'morto', 'ninguem importa, sem teste, sem citacao em ops/doc'
    if not prod and (tem_main or _FERR.search(Path(rel).name)
                     or (ops and not teste)):
        return 'ferramenta', ('entrada propria' if tem_main else
                              'citado em ops/doc' if ops else
                              'nome de ferramenta/fixture')
    if not prod:
        return ('incompleto' if marca_inc else 'faltando ligacao'), \
            'so testes importam'
    if prod_fora:
        if any(x.startswith(('scripts/', 'ops/', 'installer/', 'portable/'))
               for x in prod_fora):
            return 'ativo via script', 'importado por ' + ', '.join(prod_fora[:2])
        return 'faltando ligacao', 'importado fora da lista por ' + prod_fora[0]
    return ('incompleto' if marca_inc else 'faltando ligacao'), \
        'so outros sem-import importam: ' + ', '.join(sorted(prod)[:2])


def gera(root=RAIZ):
    root = Path(root)
    todos = cm.modulos(root)
    alc = cm.alcancaveis(root)
    ferr = cm.alcancaveis_ferramenta(root)
    sem = sorted(set(todos) - alc - ferr)
    imp = importadores(root)
    ops = citacoes_ops(root)
    leg = _legado(root)
    linhas = [
        '# Inventario de modulos engine (gerado do codigo)', '',
        'Gerado por `python scripts/inventario_modulos.py --out '
        'docs/INVENTARIO_MODULOS.md`; reproduzivel, so leitura (AST). Raizes '
        'de alcance (runtime vivo): ' + ', '.join(cm.RAIZES) + '. '
        'Ferramentas com entrada propria (fora do runtime, registradas em '
        'RAIZES_FERRAMENTA de scripts/checa_modulos.py): '
        + ', '.join(cm.RAIZES_FERRAMENTA) + '.', '',
        'Classe abaixo e MECANICA (heuristica, HIPOTESE). As classes A..E do '
        'docs/MAPA_MODULOS.md sao decisao do dono; esta tabela e a evidencia.',
        '',
        '- modulos engine: %d; alcancaveis das raizes vivas: %d; '
        'alcancaveis so por ferramenta: %d; sem import alcancavel: %d.'
        % (len(todos), len(alc), len(ferr), len(sem)), '']
    cont = Counter()
    linhas += ['## Modulos sem import alcancavel', '',
               '| Modulo | Linhas | Classe mecanica | Evidencia | Importam (prod) '
               '| Importam (testes) | Citado em ops/doc |',
               '|---|---|---|---|---|---|---|']
    for rel in sem:
        t = (root / rel).read_text(encoding='utf-8', errors='ignore')
        tem_main = ("__name__ == '__main__'" in t
                    or '__name__ == "__main__"' in t)
        classe, ev = classifica(rel, imp[rel]['prod'], imp[rel]['test'],
                                ops[rel], tem_main, bool(_INC.search(t)),
                                set(sem), leg)
        if rel in leg:
            ev = 'LEGADO (parado, docs/MODULOS_LEGADO.txt); ' + ev
        cont[classe] += 1
        linhas.append('| %s | %d | %s | %s | %d | %d | %d |' % (
            rel, t.count('\n') + 1, classe, ev, len(imp[rel]['prod']),
            len(imp[rel]['test']), len(ops[rel])))
    conh = cm.conhecidos(root)
    prep, _erros_prep = cm.preparados(root)
    so_lista = sorted(conh - set(sem))
    so_calc = sorted(set(sem) - conh)
    linhas += ['', '## Observacao: contra a lista conhecida', '',
               '- docs/MODULOS_SEM_IMPORT_CONHECIDOS.txt lista %d; o calculo '
               'acima achou %d.' % (len(conh), len(sem)),
               '- docs/MODULOS_PREPARADOS.txt registra decisao (cluster + '
               'gatilho) para %d dos sem import; preparado nao e vivo nem '
               'ferramenta.' % len(prep),
               '- so na lista (hoje alcancaveis ou removidos): %s' % (
                   ', '.join(so_lista) or 'nenhum'),
               '- so no calculo: %s' % (', '.join(so_calc) or 'nenhum'),
               '- Contagens de conversas anteriores (290 modulos, 70 sem '
               'classe) nao sao forcadas: o numero de "sem classe" depende de '
               'quem classificou o que; aqui toda a lista sem import tem '
               'classe mecanica.']
    linhas += ['', '## Contagem por classe mecanica', '']
    linhas += ['- %s: %d' % (c, n) for c, n in sorted(cont.items())]
    linhas += ['', '## Modulos alcancaveis (resumo)', '',
               '%d modulos tem caminho de import a partir das raizes vivas '
               'e %d so a partir de ferramenta com entrada propria (lista '
               'completa: `scripts/checa_modulos.py`).'
               % (len(alc), len(ferr)), '']
    return '\n'.join(linhas)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--out')
    a = ap.parse_args(argv)
    texto = gera()
    if a.out:
        Path(a.out).write_text(texto + '\n', encoding='utf-8')
    else:
        print(texto)
    return 0


if __name__ == '__main__':
    sys.exit(main())
