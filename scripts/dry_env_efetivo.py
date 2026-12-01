"""Wrapper do DRY: monta o env EFETIVO do launcher e chama o controlador.

O DRY via controlador nao passa pelo launcher, entao as flags do perfil
(_PERFIL_ENV_FIXA, pool LLM e as atribuicoes env[...] dentro de
_spawn_default) nao chegavam ao runner. Este script importa o launcher da
arvore indicada (--launcher-root, ex.: a do commit do pacote) e roda o
PROPRIO _spawn_default com um 'run' que so captura o env (nada e
lancado). Assim o env e igual ao do launcher por construcao, sem copia.
Grava a lista de ODT_*/AI_* efetivas (nomes e valores nao secretos) antes
de chamar o controlador. Nao altera a arvore do launcher.
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import re
import subprocess
import sys
import tempfile
import types
from pathlib import Path

# Nomes que nunca vao para a lista gravada (credenciais e chaves).
_RE_SEGREDO = re.compile(r'(PIN|PASS|SECRET|TOKEN|KEY|CFG_)', re.I)
_PREFIXOS = ('ODT_', 'AI_', 'PYTHON')
# Credenciais que o controlador do DRY le do env (ODT_CFG_*): ausencia
# vira 'ausente' na lista, para falta nao passar despercebida.
_ESPERADAS = ('ODT_CFG_SERVICE', 'ODT_CFG_USERNAME', 'ODT_CFG_PIN',
              'ODT_CFG_LLM_SERVICE', 'ODT_CFG_LLM_USERNAME')
# Fixado sempre: o SSH herda PYTHONIOENCODING e o CRD/interativo nao; a
# lista tem de ser igual em qualquer sessao.
_ENV_FIXO_WRAPPER = {'PYTHONIOENCODING': 'utf-8'}


def importa_launcher(launcher_root):
    root = str(Path(launcher_root).resolve())
    if root not in sys.path:
        sys.path.insert(0, root)
    sys.modules.pop('scripts.launcher_demo_continuo', None)
    return importlib.import_module('scripts.launcher_demo_continuo')


def env_do_launcher(launcher_root, work_root, base_env=None,
                    news_db=None, news_status=None):
    """Env que o launcher passa ao runner (captura, sem spawn). news_db e
    news_status explicitos vao no cfg (o launcher so deriva de work_root/
    news-runtime quando vierem None)."""
    mod = importa_launcher(launcher_root)
    visto = {}

    def run_captura(argv, **kw):
        visto['env'] = dict(kw.get('env') or {})
        return types.SimpleNamespace(returncode=0)
    cfg = types.SimpleNamespace(
        work_root=str(work_root), news_db=news_db or None,
        news_status=news_status or None,
        runner_root=str(launcher_root), pin='', extra_args=())
    antigo_env = dict(os.environ)
    antigo_argv = mod.argv_runner
    try:
        if base_env is not None:
            os.environ.clear()
            os.environ.update(base_env)
        mod.argv_runner = lambda c: ['dry-captura']
        mod._spawn_default(cfg, 0, run=run_captura)
    finally:
        mod.argv_runner = antigo_argv
        os.environ.clear()
        os.environ.update(antigo_env)
    if 'env' not in visto:
        raise RuntimeError('launcher nao chamou run: env nao capturado')
    visto['env'].update(_ENV_FIXO_WRAPPER)
    return visto['env']


def lista_efetiva(env):
    """ODT_*/AI_*/PYTHON* ordenadas. Nome de chave/token/pin/senha/CFG_
    entra como 'definida' (nunca o valor; vazia = 'vazia'); so a
    configuracao aparece com valor. Na producao a chave vem do
    Credential Manager pelo username, nao do wrapper."""
    out = {}
    for k, v in env.items():
        if not k.startswith(_PREFIXOS):
            continue
        if _RE_SEGREDO.search(k):
            out[k] = 'definida' if str(v) else 'vazia'
        else:
            out[k] = str(v)
    for k in _ESPERADAS:
        out.setdefault(k, 'ausente')
    return dict(sorted(out.items()))


_CAMPOS_CFG = ('service', 'username', 'pin', 'llm-service', 'llm-username')


def cfg_do_arquivo(caminho):
    """Le as 5 ODT_CFG_* do arquivo por caminho (mesmo metodo dos .ps1 do
    soak: regex que exige UM casamento por campo). Devolve dict so em
    memoria; o valor nunca e impresso, logado nem gravado. Forma
    inesperada: SystemExit com o NOME do campo (nunca o valor)."""
    texto = Path(caminho).read_text(encoding='utf-8')
    q = '["\']'
    out = {}
    for nome in _CAMPOS_CFG:
        pad = re.compile(q + '--' + re.escape(nome) + q
                         + r'\s*,\s*[rR]?(["\'])(?P<v>.*?)\1')
        achados = list(pad.finditer(texto))
        if len(achados) != 1:
            raise SystemExit('CONFIG_SHAPE_MISMATCH:' + nome)
        out['ODT_CFG_' + nome.replace('-', '_').upper()] = \
            achados[0].group('v')
    return out


def valida_cmd_sem_sintetico(cmd):
    """O DRY de domingo roda com tick forex ao vivo: R_100 e banido.
    Recusa linha de comando com r100/R_100/synthetic (sem diferenciar
    maiuscula) e exige o universo forex 25 explicito
    (-UniversoForexCompleto do controlador ou --universo-forex-25)."""
    linha = ' '.join(str(c) for c in cmd).lower()
    if re.search(r'r_?100|synthetic', linha):
        raise SystemExit('DRY_SINTETICO_PROIBIDO: r100/synthetic na linha')
    if re.search(r'(^|\s)-symbols?(\s|$)', linha):
        raise SystemExit('DRY_SYMBOL_COM_UNIVERSO_PROIBIDO')
    if ('-universoforexcompleto' not in linha
            and '--universo-forex-25' not in linha):
        raise SystemExit('DRY_SEM_UNIVERSO_FOREX_25_EXPLICITO')


def valida_news_fora_do_work_root(work_root, news_db, news_status):
    """WorkRoot de teste e root de noticias ficam separados: caminho de news
    dentro do work-root de teste mistura estado e e recusado."""
    raiz = os.path.normcase(os.path.abspath(str(work_root)))
    for caminho in (news_db, news_status):
        if not caminho:
            continue
        alvo = os.path.normcase(os.path.abspath(str(caminho)))
        if alvo == raiz or alvo.startswith(raiz.rstrip(os.sep) + os.sep):
            raise SystemExit('NEWS_DENTRO_DO_WORK_ROOT_DE_TESTE')


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument('--launcher-root', required=True)
    p.add_argument('--work-root', required=True)
    p.add_argument('--cfg-de-arquivo', default='',
                   help='arquivo do soak com as 5 ODT_CFG_* (so memoria)')
    p.add_argument('--news-db', default='',
                   help='news.sqlite explicito (fora do work-root de teste)')
    p.add_argument('--news-status', default='',
                   help='news_runtime_status.json explicito')
    p.add_argument('--lista-out', required=False, default='')
    p.add_argument('cmd', nargs=argparse.REMAINDER,
                   help='controlador: apos --')
    a = p.parse_args(argv)
    if not a.lista_out:
        raise SystemExit('--lista-out obrigatorio')
    cmd = [c for c in a.cmd if c != '--'] if a.cmd[:1] == ['--'] else a.cmd
    if cmd:
        valida_cmd_sem_sintetico(cmd)
    valida_news_fora_do_work_root(a.work_root, a.news_db, a.news_status)
    base = dict(os.environ)
    if a.cfg_de_arquivo:
        base.update(cfg_do_arquivo(a.cfg_de_arquivo))
    env = env_do_launcher(a.launcher_root, a.work_root, base,
                          news_db=a.news_db, news_status=a.news_status)
    # ODT_RUN_ID e do episodio do launcher: o DRY tem o proprio.
    env.pop('ODT_RUN_ID', None)
    lista = lista_efetiva(env)
    Path(a.lista_out).write_text(
        json.dumps(lista, indent=1, ensure_ascii=True) + '\n',
        encoding='utf-8')
    print('env efetivo: %d variaveis gravadas em %s' % (len(lista),
                                                      a.lista_out))
    if not cmd:
        return 0
    return subprocess.run(cmd, env=env).returncode


if __name__ == '__main__':
    sys.exit(main())
