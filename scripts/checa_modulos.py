"""Trava de modulos (regra fixa 27/11): mapa + alcance + duplicata.

Falha (rc 1) se: (1) modulo engine/*.py fora de docs/MAPA_MODULOS.md; (2)
linha do mapa sem arquivo; (3) modulo SEM import alcancavel a partir dos
pontos de entrada e fora de docs/MODULOS_SEM_IMPORT_CONHECIDOS.txt.
Avisa (nao falha): funcao de nivel de modulo com mesmo nome e mesma
quantidade de argumentos em modulos diferentes. So leitura (AST)."""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

# Raizes = entrypoints VIVOS provados, nao so o motor: painel e bootstrap
# sao lancados pela bandeja/instalador (ops/painel/omni-tray.ps1,
# ops/painel/iniciar-painel.ps1, installer/build_payload.ps1) e o backup
# diario pela tarefa agendada (ops/painel/omni-backup-task.ps1). Sem eles
# a trava marcava modulo vivo do painel/backup como "sem import".
RAIZES = ('scripts/aceite_1_live_demo.py', 'scripts/launcher_demo_continuo.py',
          'scripts/news_runtime_service.py',
          'engine/api/painel_readonly_main.py',
          'engine/application/omni_app_bootstrap.py',
          'scripts/run_backup_daily.py')
# Raizes de FERRAMENTA (frente 3, lote 2): entrada propria provada, mas
# FORA do runtime vivo -- script operacional/manual com __main__ ou
# modulo engine com __main__ proprio (python -m). Modulo alcancavel so
# por aqui NAO e vivo nem sem-import: e ferramenta registrada, e sai da
# lista de conhecidos sem fingir ligacao no motor. Entrada nova so com
# __main__ real no arquivo (teste da trava confere).
RAIZES_FERRAMENTA = (
    'scripts/aceite_2_harness.py', 'scripts/aceite_3_harness.py',
    'scripts/aceite_5_monitor.py', 'scripts/capture_deriv_public.py',
    'scripts/coletor_launch.py', 'scripts/coletor_universo_launch.py',
    'scripts/ecosystem_health.py', 'scripts/forex_offline_rehearsal.py',
    'scripts/forex_public_catalog_once.py',
    'scripts/normalize_history_csv.py',
    'scripts/normalize_rate_calendar.py', 'scripts/replay_scorecard.py',
    'scripts/run_backup.py',
    'scripts/run_coletor.py', 'scripts/run_macro_runtime.py',
    'scripts/run_paper_cycle.py', 'scripts/validate_capture.py',
    'engine/api/private_server.py', 'engine/backtest/team_comparison.py',
    'engine/bridge/pairing.py', 'engine/coletor.py',
    'engine/data/backfill.py', 'engine/data/tick_recorder.py',
    'engine/jobs/backup.py', 'engine/jobs/hunter_shadow_rehearsal.py',
    'engine/jobs/retencao.py', 'engine/jobs/rss_continuous.py',
    'engine/launcher/__main__.py', 'engine/ops/coleta_publica_deriv.py',
    'engine/ops/coleta_universo.py', 'engine/ui/homologacao.py')
MAPA = 'docs/MAPA_MODULOS.md'
CONHECIDOS = 'docs/MODULOS_SEM_IMPORT_CONHECIDOS.txt'
# Registro de PREPARADOS (frente 3, lote 3): modulo sem import so fica
# com decisao documentada -- cluster + gatilho concreto que destrava o
# consumidor real. Sem entrada aqui, conhecido nao passa; entrada de
# modulo ja alcancavel (vivo/ferramenta) ou fora da lista e velha e
# falha. Preparado NAO e vivo nem ferramenta: e sem-import assumido,
# sem import artificial para fingir ligacao.
PREPARADOS = 'docs/MODULOS_PREPARADOS.txt'
_IGNORA_DUP = frozenset(('main', 'run', 'parse', 'validate', 'load', 'save'))


def modulos(root):
    root = Path(root)
    out = {}
    for p in sorted((root / 'engine').rglob('*.py')):
        if '__pycache__' in p.parts or p.name == '__init__.py':
            continue
        out[p.relative_to(root).as_posix()] = p
    return out


def _nome(rel):
    return rel[:-3].replace('/', '.')


def _imports(path, pkg):
    try:
        tree = ast.parse(path.read_text(encoding='utf-8'))
    except (SyntaxError, OSError, UnicodeDecodeError):
        return set()
    achados = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            achados.update(a.name for a in n.names)
        elif isinstance(n, ast.ImportFrom):
            base = n.module or ''
            if n.level:
                partes = pkg.split('.')
                partes = partes[:len(partes) - (n.level - 1)]
                base = '.'.join(partes + ([n.module] if n.module else []))
            achados.add(base)
            achados.update(base + '.' + a.name for a in n.names)
    return achados


def alcancaveis(root, raizes=None):
    root = Path(root)
    mods = {_nome(r): r for r in modulos(root)}
    vistos, fila = set(), []
    for r in (RAIZES if raizes is None else raizes):
        p = root / r
        if p.is_file():
            # raiz que e modulo engine conta como alcancavel ela mesma e
            # resolve import relativo pelo pacote dela, nao por 'scripts'.
            if r in mods.values():
                vistos.add(_nome(r))
            fila.append((p, Path(r).with_suffix('').as_posix()
                         .replace('/', '.').rpartition('.')[0]))
    while fila:
        p, pkg = fila.pop()
        for nome in _imports(p, pkg):
            partes = nome.split('.')
            for i in range(1, len(partes) + 1):
                cand = '.'.join(partes[:i])
                if cand in mods and cand not in vistos:
                    vistos.add(cand)
                    fila.append((root / mods[cand], cand.rpartition('.')[0]))
    return {mods[n] for n in vistos}


def alcancaveis_ferramenta(root):
    """Alcancaveis so por ferramenta (entrada propria, fora do runtime)."""
    return alcancaveis(root, RAIZES_FERRAMENTA) - alcancaveis(root)


def mapa_modulos(root):
    arq = Path(root) / MAPA
    if not arq.is_file():
        return set()
    return set(re.findall(r'^- `(engine/[^`]+\.py)`', arq.read_text(encoding='utf-8'),
                          flags=re.M))


def conhecidos(root):
    arq = Path(root) / CONHECIDOS
    if not arq.is_file():
        return set()
    return {l.strip() for l in arq.read_text(encoding='utf-8').splitlines()
            if l.strip() and not l.startswith('#')}


def preparados(root):
    """docs/MODULOS_PREPARADOS.txt: 'modulo | cluster | gatilho' por linha.

    Devolve ({modulo: (cluster, gatilho)}, [erros de formato])."""
    out, erros = {}, []
    arq = Path(root) / PREPARADOS
    if not arq.is_file():
        return out, erros
    for ln in arq.read_text(encoding='utf-8').splitlines():
        ln = ln.strip()
        if not ln or ln.startswith('#'):
            continue
        partes = [x.strip() for x in ln.split('|')]
        if len(partes) != 3 or not all(partes) \
                or not partes[0].startswith('engine/') \
                or not partes[0].endswith('.py'):
            erros.append('preparado malformado: ' + ln)
            continue
        if partes[0] in out:
            erros.append('preparado duplicado: ' + partes[0])
            continue
        out[partes[0]] = (partes[1], partes[2])
    return out, erros


def duplicatas_justificadas(root):
    """docs/DUPLICATAS_JUSTIFICADAS.txt: 'nome/aridade | motivo' por linha
    (motivo obrigatorio). Duplicata listada aqui nao gera aviso."""
    out = {}
    try:
        linhas = (Path(root) / 'docs' / 'DUPLICATAS_JUSTIFICADAS.txt').read_text(encoding='utf-8').splitlines()
    except OSError:
        return out
    for ln in linhas:
        ln = ln.strip()
        if not ln or ln.startswith('#') or '|' not in ln:
            continue
        chave, motivo = (x.strip() for x in ln.split('|', 1))
        if chave and motivo:
            out[chave] = motivo
    return out


def duplicadas(root):
    vistos = {}
    for rel, p in modulos(root).items():
        try:
            tree = ast.parse(p.read_text(encoding='utf-8'))
        except (SyntaxError, OSError, UnicodeDecodeError):
            continue
        for n in tree.body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                    and not n.name.startswith('_') and n.name not in _IGNORA_DUP:
                vistos.setdefault((n.name, len(n.args.args)), []).append(rel)
    return {k: v for k, v in vistos.items() if len(v) > 1}


def checa(root='.'):
    todos = set(modulos(root))
    mapa = mapa_modulos(root)
    alc = alcancaveis(root)
    erros = []
    erros += ['fora do mapa: ' + m for m in sorted(todos - mapa)]
    erros += ['mapa sem arquivo: ' + m for m in sorted(mapa - todos)]
    ferr = alcancaveis_ferramenta(root)
    conc = conhecidos(root)
    novos = todos - alc - ferr - conc
    erros += ['sem import alcancavel e nao conhecido: ' + m for m in sorted(novos)]
    prep, erros_prep = preparados(root)
    erros += erros_prep
    erros += ['conhecido sem decisao de preparado: ' + m
              for m in sorted(conc - set(prep))]
    erros += ['preparado fora da lista de conhecidos: ' + m
              for m in sorted(set(prep) - conc)]
    erros += ['preparado ja alcancavel (remover do registro): ' + m
              for m in sorted(set(prep) & (alc | ferr))]
    just = duplicatas_justificadas(root)
    avisos = ['funcao duplicada %s/%d em %s' % (k[0], k[1], ', '.join(v))
              for k, v in sorted(duplicadas(root).items())
              if '%s/%d' % (k[0], k[1]) not in just]
    return erros, avisos


if __name__ == '__main__':
    erros, avisos = checa(sys.argv[1] if len(sys.argv) > 1 else '.')
    for a in avisos[:50]:
        print('AVISO', a)
    for e in erros:
        print('ERRO', e)
    sys.exit(1 if erros else 0)
