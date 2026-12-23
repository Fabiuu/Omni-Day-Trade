"""Bug 7: gera a evidencia DRY aceita NA instalacao (app instalado).

A evidencia do gate e amarrada ao commit instalado E a conta DEMO do
proprio usuario (account_ref derivado do pin): evidencia de outra
maquina/conta/commit nao serve, e o instalador nao pode carregar uma
valida para todo mundo. Este script roda o controlador DRY oficial
(ops/host/controlador-ensaio1-live-demo.ps1 -Etapa Dry, universo forex
completo, sem compra) com o codigo e o Python embeddable do proprio
app instalado, derivando servico/usuario/pin/LLM do bootstrap (token
so no Credential Manager; pin so em env do processo filho, nunca em
argv, log ou arquivo). Com ENSAIO1_DRY_OK (ou SEM_SINAL_NA_JANELA com votos gravados)
 e a validacao do checker
verde, instala manifesto+zip em evidence/ arquivando o legado sem
apagar. Qualquer falha: evidence/ fica intocada e o rc e != 0.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

# Entrada direta (app/scripts/...py) nao tem a raiz no sys.path;
# insere a partir do proprio arquivo, como o launcher continuo.
_RAIZ = str(Path(__file__).resolve().parent.parent)
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

from engine.ops.linkguard import is_link

# Flags do perfil de producao que o controlador nao poe sozinho
# (mesma linha do launcher continuo, sem o dispatch de compra).
RUNNER_EXTRA_FLAGS = ('--clock-sync', '--feed-reconnect-infinito',
                      '--feed-fallback-par', '--perfil-demo-96',
                      '--readonly-keepalive-s', '75',
                      '--telemetria-s', '10')
ENV_PERFIL_EXTRA = {
    'ODT_TETO_FALLBACK_E12': '1',
    'ODT_SONDA_PAYOUT_ROD': '1',
    'ODT_PAYOUT_DIRECAO': '1',
    'ODT_SONDA_PAUSA_CURTA': '1',
    'ODT_SONDA_GUARDA_SESSAO': '1',
    'ODT_SONDA_SESSAO_PROPRIA': '1',
    'ODT_PAR_TROCA_EXCLUI_OCUPADOS': '1',
    'ODT_CANDLE_REVISAO_SEM_STOP': '1',
    'ODT_SINTESE_RAPIDA_PRIMEIRO': '1',
    'ODT_SINTESE_TIMEOUT_ROTA_S': '8',
    'ODT_DEBATE_GROQ_PRIMEIRO': '1',
    # Item 8: mesmo perfil da producao; sem isto analyst_news cai na
    # rota lenta que a producao ja nao usa e a migracao nao prova o
    # caminho real.
    'ODT_NEWS_CADEIA': '1',
    'ODT_PARCIAL_PRIMEIRA_MERCADO_ABERTO': '1',
}


def _arg_motor(motor, nome):
    return motor[motor.index(nome) + 1]


def montar_env(base_env, *, install_dir, out_dir, motor, pin,
               perfil_fixa, perfil_pool):
    """Env do controlador: perfil fixo do launcher + credenciais so
    por env (pin nunca em argv/log)."""
    env = dict(base_env)
    env.update(perfil_fixa)
    for chave, valor in perfil_pool.items():
        env.setdefault(chave, valor)
    env.update(ENV_PERFIL_EXTRA)
    install_dir = Path(install_dir)
    news = install_dir / 'work' / 'news-runtime' / 'news'
    env['ODT_FOREX_NEWS_DB'] = str(news / 'news.sqlite')
    env['ODT_FOREX_NEWS_STATUS'] = str(news / 'news_runtime_status.json')
    env['ODT_FXNEWSBIAS_JSON'] = str(news / 'fxnewsbias.json')
    env['ODT_GDELT_DOC_DB'] = str(news / 'gdelt_doc.sqlite')
    env['ODT_WORK_ROOT'] = str(install_dir / 'work')
    env['ODT_RPC_DIR'] = str(Path(out_dir) / 'firewall-rpc')
    env['ODT_CFG_SERVICE'] = _arg_motor(motor, '--service')
    env['ODT_CFG_USERNAME'] = _arg_motor(motor, '--username')
    env['ODT_CFG_PIN'] = pin
    env['ODT_CFG_LLM_SERVICE'] = _arg_motor(motor, '--llm-service')
    env['ODT_CFG_LLM_USERNAME'] = _arg_motor(motor, '--llm-username')
    return env


def seed_base_study_fresco(install_dir, *, hoje=None):
    """Bug 23 (trial curto): pasta do cache do estudo base M15 da
    producao (work/base-study) para semear o trial, SO se todo arquivo
    frx*.json for valido e da data de hoje (UTC) - dado real do dia,
    nada sintetico. Cache velho/misto/ilegivel = None (o trial
    recalcula como antes; nunca aborta por semente velha, que o
    supervisor recusaria com --exige-hoje)."""
    base = Path(install_dir) / 'work' / 'base-study'
    # is_link ve symlink E junction (Windows); pasta redirecionada
    # nunca semeia o trial (fail-closed, guarda da catraca).
    if is_link(base.parent) or is_link(base) or not base.is_dir():
        return None
    dia = hoje or time.strftime('%Y-%m-%d', time.gmtime())
    arquivos = [q for q in sorted(base.iterdir())
                if re.fullmatch(r'frx[A-Z]{6}\.json', q.name)]
    if not arquivos:
        return None
    for q in arquivos:
        try:
            if is_link(q) or q.stat().st_size > 4_000_000:
                return None
            doc = json.loads(q.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return None
        if type(doc) is not dict or doc.get('date') != dia \
                or type(doc.get('study')) is not dict:
            return None
    return Path(install_dir) / 'work'


def comando_controlador(install_dir, out_dir, commit, *, seed_dir=None):
    """Comando PowerShell do controlador DRY no layout instalado.
    Valores sao caminhos/commit locais sem aspas simples; pin nao
    entra aqui (so env). seed_dir (bug 23) semeia o base-study fresco
    da producao no trial, encurtando o ensaio sem dado sintetico."""
    install_dir = Path(install_dir)
    if "'" in str(install_dir) or "'" in str(out_dir) \
            or "'" in str(commit) or "'" in str(seed_dir or ''):
        raise ValueError('caminho_com_aspas')
    controlador = (install_dir / 'app' / 'ops' / 'host'
                   / 'controlador-ensaio1-live-demo.ps1')
    flags = ','.join("'%s'" % f for f in RUNNER_EXTRA_FLAGS)
    seed = (" -SeedBaseStudyDir '%s'" % seed_dir) if seed_dir else ''
    ps = ("& '%s' -RepoDir '%s' -RuntimeRoot '%s' -OutDir '%s' "
          "-WorkRoot '%s' -CodeHash '%s' -Etapa Dry "
          "-UniversoForexCompleto -MaxMinutes 30 "
          # Bugs 37/38: UMA tentativa/janela limpa; no_signal com
          # votos e terminal (SEM_SINAL_NA_JANELA), nao retenta ate
          # 7200s segurando a producao. Deadline = janela + folga.
          "-MaxAttempts 1 -MaxJanelasLimpas 1 "
          "-DryDeadlineSeconds 2100 -DeadlineSeconds 2100 "
          "-ProducaoDbPath '%s' -PythonExe '%s' -Pythonw '%s' "
          "-RunnerExtraFlags @(%s) -UsarWatchdog%s") % (
        controlador, install_dir / 'app', install_dir, out_dir,
        install_dir / 'work', commit, install_dir / 'data' / 'omni.db',
        install_dir / 'python' / 'python.exe',
        install_dir / 'python' / 'pythonw.exe', flags, seed)
    return ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass',
            '-Command', ps]


def instala_evidencia(install_dir, manifesto_canonico, *, agora=None):
    """Instala manifesto+zip validados em evidence/, arquivando o
    legado (manifesto+zip atuais) em evidence/legado-<hash12>-<ts>/
    sem apagar. Devolve o diretorio do arquivo legado ou None."""
    install_dir = Path(install_dir)
    manifesto_canonico = Path(manifesto_canonico)
    man = json.loads(manifesto_canonico.read_text(encoding='utf-8'))
    zip_nome = man.get('zip_name')
    if type(zip_nome) is not str or Path(zip_nome).name != zip_nome:
        raise ValueError('zip_name_invalido')
    zip_origem = manifesto_canonico.parent / zip_nome
    if not zip_origem.is_file():
        raise ValueError('zip_ausente')
    destino = install_dir / 'evidence'
    destino.mkdir(parents=True, exist_ok=True)
    legado = None
    atual = destino / 'dry-evidence.json'
    if atual.is_file():
        try:
            man_atual = json.loads(atual.read_text(encoding='utf-8'))
            hash_atual = str(man_atual.get('code_hash') or '')
            # O zip legado e o nomeado no manifesto LEGADO (pode
            # diferir do zip novo); sem nome valido, cai para o nome
            # novo, como antes. Nada e apagado.
            zip_legado_nome = man_atual.get('zip_name')
            if type(zip_legado_nome) is not str or not zip_legado_nome \
                    or Path(zip_legado_nome).name != zip_legado_nome:
                zip_legado_nome = zip_nome
        except (OSError, ValueError, AttributeError):
            hash_atual = ''
            zip_legado_nome = zip_nome
        ts = time.strftime(
            '%Y%m%d-%H%M%S',
            time.localtime(time.time() if agora is None else agora))
        legado = destino / ('legado-%s-%s' % (hash_atual[:12] or 'semhash',
                                              ts))
        legado.mkdir(parents=True, exist_ok=False)
        shutil.copy2(atual, legado / 'dry-evidence.json')
        zip_atual = destino / zip_legado_nome
        if zip_atual.is_file():
            shutil.copy2(zip_atual, legado / zip_legado_nome)
    shutil.copy2(zip_origem, destino / zip_nome)
    shutil.copy2(manifesto_canonico, atual)
    return legado


def _grava_status(install_dir, status, rc):
    """Status da migracao automatica em work/migracao-evidencia.json
    (codigos fechados, sem pin/token/segredo) para bandeja/painel
    enxergarem rodando/ok/falhou. Best-effort: nunca derruba a
    geracao."""
    try:
        work = Path(install_dir) / 'work'
        work.mkdir(parents=True, exist_ok=True)
        commit = ''
        try:
            bruto = (Path(install_dir) / 'COMMIT').read_text(
                encoding='utf-8').strip()
            if len(bruto) == 40 and all(
                    c in '0123456789abcdef' for c in bruto):
                commit = bruto
        except OSError:
            pass
        doc = {'status': status, 'rc': rc, 'commit': commit,
               'ts': int(time.time()), 'modo': 'DEMO'}
        tmp = work / '.migracao-evidencia.tmp'
        tmp.write_text(json.dumps(doc, sort_keys=True),
                       encoding='utf-8')
        os.replace(tmp, work / 'migracao-evidencia.json')
    except OSError:
        pass


def main(argv=None):
    p = argparse.ArgumentParser(
        description='Gera evidencia DRY aceita no app instalado (DEMO)')
    p.add_argument('--install-dir', required=True)
    args = p.parse_args(argv)
    install_dir = Path(args.install_dir)
    sys.path.insert(0, str(install_dir / 'app'))
    # Bug 17: migracao automatica pode ser disparada pela bandeja e
    # por uma rodada manual ao mesmo tempo; posse exclusiva do SO
    # garante UM gerador por instalacao. Outro vivo = rc 3 sem tocar
    # em evidence/ (a bandeja tenta de novo depois e a pre-checagem
    # decide se ainda precisa).
    from engine.ops.durable_json import OwnerLease, StatusOwnerBusy
    lease = OwnerLease(install_dir / 'work' / 'migracao-evidencia.json')
    try:
        lease.acquire()
    except StatusOwnerBusy:
        print(json.dumps({'status': 'migracao_ja_rodando'}))
        return 3
    try:
        _grava_status(install_dir, 'rodando', None)
        rc = _main_gerador(install_dir)
        _grava_status(install_dir, 'ok' if rc == 0 else 'falhou', rc)
        return rc
    except Exception as exc:
        _grava_status(install_dir, 'falhou', 1)
        print(json.dumps({'status': 'migracao_falhou',
                          'erro': type(exc).__name__}))
        return 1
    finally:
        lease.release()


def _main_gerador(install_dir):
    from engine.application import omni_app_bootstrap as boot
    from engine.api.config_local import derivar_loginid_demo
    from scripts.launcher_demo_continuo import (_PERFIL_ENV_FIXA,
                                               _PERFIL_ENV_POOL_LLM,
                                               caminho_evidencia)
    from scripts.check_ensaio1_live_demo import valida_dry_evidence

    # Mesmo alvo do bootstrap, incluindo o composto legado do
    # keyring (bug 11): token so no composto tambem migra.
    token = boot._ler_token(boot.ALVO_TOKEN)
    if not token:
        print(json.dumps({'status': 'sem_token'}))
        return 2
    pin = derivar_loginid_demo(token)
    token = None
    plano = boot.montar_plano(install_dir)
    commit = (install_dir / 'COMMIT').read_text(
        encoding='utf-8').strip()
    ts = time.strftime('%Y%m%d-%H%M%S')
    out_dir = install_dir / 'work' / ('evidencia-dry-' + ts) / 'out'
    out_dir.mkdir(parents=True, exist_ok=False)
    env = montar_env(os.environ, install_dir=install_dir,
                     out_dir=out_dir, motor=plano['motor'], pin=pin,
                     perfil_fixa=_PERFIL_ENV_FIXA,
                     perfil_pool=_PERFIL_ENV_POOL_LLM)
    log_path = out_dir.parent / 'controller.all.txt'
    with open(log_path, 'wb') as fo:
        r = subprocess.run(comando_controlador(
            install_dir, out_dir, commit,
            seed_dir=seed_base_study_fresco(install_dir)),
                           stdout=fo, stderr=subprocess.STDOUT, env=env,
                           cwd=str(install_dir / 'app'))
    resultado = None
    for linha in reversed(log_path.read_text(
            encoding='utf-8', errors='replace').splitlines()):
        linha = linha.strip()
        if linha.startswith('ENSAIO1_') or linha == 'SEM_SINAL_NA_JANELA':
            resultado = linha
            break
    if r.returncode != 0 or resultado not in (
            'ENSAIO1_DRY_OK', 'SEM_SINAL_NA_JANELA'):
        print(json.dumps({'status': 'dry_nao_aceito',
                          'resultado': resultado, 'rc': r.returncode}))
        return 1
    canonico = caminho_evidencia(install_dir / 'work', commit)
    man = json.loads(canonico.read_text(encoding='utf-8'))
    status, motivos = valida_dry_evidence(
        str(canonico), pin=pin, code_hash=commit,
        symbol=man.get('symbol') or 'R_100')
    if status != 'dry_evidence_ok':
        print(json.dumps({'status': 'evidencia_reprovada',
                          'motivos': motivos}))
        return 1
    legado = instala_evidencia(install_dir, canonico)
    print(json.dumps({'status': 'dry_evidence_instalada',
                      'commit': commit, 'symbol': man.get('symbol'),
                      'legado_arquivado': legado is not None}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
