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
Issue 631: trial inteiro em janela fechada (inconclusivo auditado,
sem votos) nao e falha nem queima a prova: rc proprio de
aguardando_janela e a bandeja reagenda para a reabertura, sem
backoff de falha e sem HALT. O gate segue intacto: no_signal so
vira evidencia com votos gravados. A janela diaria de oferta
(21:00-24:00 UTC) pula a borda antes da coleta, entao trial cuja
janela nao alcanca nenhuma borda aberta nem roda: rc de
aguardando_janela na hora, com retry no inicio que alcanca a
primeira borda aberta (nunca a virada da hora ainda fechada).
"""
from __future__ import annotations

import argparse
import json
import math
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

from engine.data.deriv_janela_oferta import (
    forex_duracao_curta_bloqueada)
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


# Issue 631: rc proprio do aguardando_janela (janela fechada/sem
# votos). Nao e falha: a bandeja reagenda para a reabertura sem
# incrementar o backoff exponencial de falha (bug 37).
RC_AGUARDANDO_JANELA = 4
# Folga apos a virada da hora para o feed da reabertura voltar antes
# do novo trial (janela fechada generica da corretora).
REABERTURA_FOLGA_S = 60
# Grade das bordas e folga pos-borda (dispatch/checker) da janela:
# mesma folga da retomada da issue 625.
BORDA_S = 900
FOLGA_POS_BORDA_S = 180


def primeira_borda_aberta_ts(agora):
    """Primeira borda (grade de 900s) fora da janela diaria de
    oferta, com pelo menos 60s para o trial subir e coletar. A
    borda dentro da janela e pulada antes da coleta (zero votos),
    entao ela nunca fecha evidencia."""
    agora = float(agora)
    borda = (math.floor((agora + 60.0) / BORDA_S) + 1) * BORDA_S
    # A janela diaria bloqueia 12 bordas seguidas; o teto do laco
    # e so guarda contra relogio deformado.
    for _ in range(32):
        if not forex_duracao_curta_bloqueada(borda):
            return int(borda)
        borda += BORDA_S
    return int(borda)


def trial_alcanca_borda_aberta(agora, janela_s):
    """True se um trial comecando agora, com esta janela, alcanca
    uma borda aberta com a folga pos-borda. False = trial inteiro
    sem coleta possivel (0 votos garantido): nao roda."""
    return (primeira_borda_aberta_ts(agora) + FOLGA_POS_BORDA_S
            <= float(agora) + float(janela_s))


def proxima_reabertura_ts(agora):
    """Epoch do retry (issue 631). Se a janela cheia comecando
    agora nao alcanca borda aberta (janela diaria de oferta), o
    retry e o inicio mais cedo cuja janela cheia alcanca a
    primeira borda aberta com folga -- reagendar para a virada da
    hora ainda dentro da janela fechada so queimava outro trial
    inteiro sem votos. Fora disso, proxima virada de hora + folga
    (janela fechada generica), como antes."""
    agora = float(agora)
    if not trial_alcanca_borda_aberta(agora, JANELA_MIGRACAO_S):
        inicio = (primeira_borda_aberta_ts(agora)
                  + FOLGA_POS_BORDA_S - JANELA_MIGRACAO_S)
        return int(max(agora + REABERTURA_FOLGA_S, inicio))
    return int((math.floor(agora / 3600.0) + 1) * 3600
               + REABERTURA_FOLGA_S)


def aguardando_janela(resultado, diag):
    """True so para o inconclusivo auditado de janela fechada
    (issue 631): market_closed, ou no_signal_documented com 0 votos
    gravados provados no diag do controlador. Qualquer outra saida
    (reprovado, revisao, feed persistente, diag ilegivel, votos
    desconhecidos) segue o caminho de falha de sempre: nada aqui
    afrouxa o gate de evidencia."""
    if resultado != 'ENSAIO1_INCONCLUSIVO' or type(diag) is not dict:
        return False
    motivo = diag.get('motivo_inconclusivo')
    if motivo == 'market_closed':
        return True
    return motivo == 'no_signal_documented' \
        and diag.get('votos_gravados') == 0


def _diag_controlador(out_dir):
    """Diag do controlador (motivo/votos do inconclusivo, issue
    631) ou None. Leitura limitada e fail-closed: diag ausente,
    link ou ilegivel nao prova janela fechada."""
    p = Path(out_dir) / 'controlador-ensaio1-diag.json'
    if is_link(p) or not p.is_file():
        return None
    try:
        if p.stat().st_size > 1024 * 1024:
            return None
        doc = json.loads(p.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return doc if type(doc) is dict else None


# Issue 625: janela da migracao e checkpoint de retomada. Update por
# cima durante o ensaio nao zera a contagem: o tempo decorrido e
# creditado e so roda o restante ate a proxima borda valida no
# codigo novo (voto de commit antigo nao vira evidencia do novo).
JANELA_MIGRACAO_S = 1800
RETOMADA_MAX_IDADE_S = 2700


def janela_retomada_s(inicio_ts, agora):
    """Segundos de janela que faltam numa retomada (issue 625).

    Credita o tempo ja decorrido desde o inicio original; o minimo
    e alcancar a proxima borda (grade de 900s, pulando a que abre
    em menos de 60s) com folga de dispatch/checker, para a borda
    que fecha a evidencia rodar no codigo instalado."""
    decorrido = max(0.0, float(agora) - float(inicio_ts))
    restante = JANELA_MIGRACAO_S - decorrido
    ate_borda = 900.0 - (float(agora) % 900.0)
    if ate_borda < 60.0:
        ate_borda += 900.0
    return int(math.ceil(max(restante, ate_borda + 180.0)))


def ler_checkpoint(install_dir, *, agora=None):
    """Checkpoint de migracao interrompida (issue 625) ou None.

    So retoma status 'rodando' recente (idade ate o teto fechado),
    com inicio numerico e pasta de ensaio dentro de work/ sem link.
    Qualquer duvida = None e a janela cheia roda como antes
    (fail-closed: checkpoint velho/ilegivel nao encurta a prova)."""
    agora = time.time() if agora is None else float(agora)
    work = Path(install_dir) / 'work'
    p = work / 'migracao-evidencia.json'
    if is_link(work) or is_link(p) or not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if type(doc) is not dict or doc.get('status') != 'rodando':
        return None
    inicio = doc.get('inicio_ts', doc.get('ts'))
    if type(inicio) not in (int, float) or isinstance(inicio, bool) \
            or not math.isfinite(inicio) or inicio <= 0:
        return None
    idade = agora - float(inicio)
    if idade < 0 or idade > RETOMADA_MAX_IDADE_S:
        return None
    out_dir = None
    nome = doc.get('out_dir')
    if type(nome) is str and re.fullmatch(
            r'evidencia-dry-[0-9A-Za-z_-]+/out', nome):
        cand = work / Path(nome)
        if cand.is_dir() and not is_link(cand) \
                and not is_link(cand.parent):
            out_dir = cand
    return {'inicio_ts': float(inicio), 'out_dir': out_dir,
            'janela_s': janela_retomada_s(inicio, agora)}


def comando_controlador(install_dir, out_dir, commit, *, seed_dir=None,
                        janela_s=JANELA_MIGRACAO_S):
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
    janela_s = max(180, int(janela_s))
    max_minutes = int(math.ceil(janela_s / 60.0))
    deadline_s = janela_s + 300
    ps = ("& '%s' -RepoDir '%s' -RuntimeRoot '%s' -OutDir '%s' "
          "-WorkRoot '%s' -CodeHash '%s' -Etapa Dry "
          "-UniversoForexCompleto -MaxMinutes %d "
          # Bugs 37/38: UMA tentativa/janela limpa; no_signal com
          # votos e terminal (SEM_SINAL_NA_JANELA), nao retenta ate
          # 7200s segurando a producao. Deadline = janela + folga.
          # Issue 625: na retomada a janela e so o restante.
          "-MaxAttempts 1 -MaxJanelasLimpas 1 "
          "-DryDeadlineSeconds %d -DeadlineSeconds %d "
          "-ProducaoDbPath '%s' -PythonExe '%s' -Pythonw '%s' "
          "-RunnerExtraFlags @(%s) -UsarWatchdog%s") % (
        controlador, install_dir / 'app', install_dir, out_dir,
        install_dir / 'work', commit, max_minutes, deadline_s,
        deadline_s, install_dir / 'data' / 'omni.db',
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


def _grava_status(install_dir, status, rc, *, inicio_ts=None,
                  prazo_ts=None, retomada=False, out_dir=None,
                  retry_after_ts=None):
    """Status da migracao automatica em work/migracao-evidencia.json
    (codigos fechados, sem pin/token/segredo) para bandeja/painel
    enxergarem rodando/ok/falhou. Issue 625: rodando carrega o
    checkpoint de retomada (inicio/prazo/pasta do ensaio); ts fica
    no inicio original para a idade do painel nao zerar no update.
    Best-effort: nunca derruba a geracao."""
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
        agora = int(time.time())
        doc = {'status': status, 'rc': rc, 'commit': commit,
               'ts': agora, 'modo': 'DEMO'}
        if status == 'aguardando_janela' and retry_after_ts:
            # Issue 631: painel/bandeja enxergam quando o retry da
            # reabertura acontece; nao e 'falhou' nem checkpoint de
            # retomada (a proxima rodada roda a janela cheia).
            doc['retry_after_ts'] = int(retry_after_ts)
        if status == 'rodando' and inicio_ts:
            doc['ts'] = int(inicio_ts)
            doc['inicio_ts'] = int(inicio_ts)
            doc['retomada'] = bool(retomada)
            if prazo_ts:
                doc['prazo_ts'] = int(prazo_ts)
            if out_dir:
                doc['out_dir'] = str(out_dir).replace('\\', '/')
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
        # Issue 625: checkpoint lido sob a posse exclusiva; update
        # por cima no meio do ensaio retoma com o tempo creditado
        # em vez de comecar outra janela cheia.
        checkpoint = ler_checkpoint(install_dir)
        agora = time.time()
        inicio_ts = checkpoint['inicio_ts'] if checkpoint else agora
        janela_s = checkpoint['janela_s'] if checkpoint \
            else JANELA_MIGRACAO_S
        if not trial_alcanca_borda_aberta(agora, janela_s):
            # Issue 631: nenhuma borda aberta dentro da janela =
            # coleta pulada em todas, 0 votos garantido. Nao queima
            # o trial nem segura o motor pelo teto inteiro: rc de
            # aguardando_janela na hora, retry no inicio que
            # alcanca a primeira borda aberta. Nao e checkpoint de
            # retomada: a proxima rodada roda a janela cheia.
            retry = proxima_reabertura_ts(agora)
            _grava_status(install_dir, 'aguardando_janela',
                          RC_AGUARDANDO_JANELA, retry_after_ts=retry)
            print(json.dumps({'status': 'aguardando_janela',
                              'resultado': 'sem_borda_aberta_na_janela',
                              'retry_after_ts': retry}))
            return RC_AGUARDANDO_JANELA
        out_dir = checkpoint['out_dir'] if checkpoint else None
        if out_dir is None:
            ts_nome = time.strftime('%Y%m%d-%H%M%S')
            out_dir = (install_dir / 'work'
                       / ('evidencia-dry-' + ts_nome) / 'out')
            out_dir.mkdir(parents=True, exist_ok=False)
        _grava_status(install_dir, 'rodando', None,
                      inicio_ts=inicio_ts, prazo_ts=agora + janela_s,
                      retomada=checkpoint is not None,
                      out_dir='%s/out' % out_dir.parent.name)
        rc = _main_gerador(install_dir, janela_s=janela_s,
                           out_dir=out_dir)
        if rc == RC_AGUARDANDO_JANELA:
            _grava_status(install_dir, 'aguardando_janela', rc,
                          retry_after_ts=proxima_reabertura_ts(
                              time.time()))
        else:
            _grava_status(
                install_dir, 'ok' if rc == 0 else 'falhou', rc)
        return rc
    except Exception as exc:
        _grava_status(install_dir, 'falhou', 1)
        print(json.dumps({'status': 'migracao_falhou',
                          'erro': type(exc).__name__}))
        return 1
    finally:
        lease.release()


# Controlador travado alem do deadline dele (janela+300s) + folga:
# o gerador encerra a arvore e devolve falha (a bandeja reagenda com
# backoff), em vez de esperar para sempre segurando a posse e o
# status 'rodando' -- o timeout da bandeja so alcanca o filho que
# ela mesma lancou e some se a bandeja reiniciar no meio.
RC_CONTROLADOR_TIMEOUT = 124
CONTROLADOR_TIMEOUT_FOLGA_S = 600


def _roda_controlador(cmd, *, stdout, env, cwd, timeout_s):
    """Roda o controlador com teto duro; devolve o rc (124 no
    timeout, com a arvore encerrada)."""
    kwargs = {}
    if os.name == 'nt':
        kwargs['creationflags'] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs['start_new_session'] = True
    proc = subprocess.Popen(cmd, stdout=stdout,
                            stderr=subprocess.STDOUT, env=env,
                            cwd=cwd, **kwargs)
    try:
        return proc.wait(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        pass
    try:
        if os.name == 'nt':
            subprocess.run(['taskkill', '/PID', str(proc.pid),
                            '/T', '/F'], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=30)
        else:
            import signal
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.TimeoutExpired):
        proc.kill()
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        pass
    return RC_CONTROLADOR_TIMEOUT


def _main_gerador(install_dir, *, janela_s=JANELA_MIGRACAO_S,
                  out_dir=None):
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
    if out_dir is None:
        ts = time.strftime('%Y%m%d-%H%M%S')
        out_dir = install_dir / 'work' / ('evidencia-dry-' + ts) / 'out'
    # Issue 625: retomada reusa a pasta do ensaio interrompido
    # (trials anteriores preservados); janela e so o restante.
    out_dir.mkdir(parents=True, exist_ok=True)
    env = montar_env(os.environ, install_dir=install_dir,
                     out_dir=out_dir, motor=plano['motor'], pin=pin,
                     perfil_fixa=_PERFIL_ENV_FIXA,
                     perfil_pool=_PERFIL_ENV_POOL_LLM)
    log_path = out_dir.parent / 'controller.all.txt'
    # Retomada anexa no mesmo log sem apagar o ensaio anterior; o
    # resultado lido e so o desta rodada (offset), nunca linha velha.
    log_offset = log_path.stat().st_size if log_path.is_file() else 0
    with open(log_path, 'ab') as fo:
        rc_controlador = _roda_controlador(
            comando_controlador(
                install_dir, out_dir, commit,
                seed_dir=seed_base_study_fresco(install_dir),
                janela_s=janela_s),
            stdout=fo, env=env, cwd=str(install_dir / 'app'),
            timeout_s=janela_s + CONTROLADOR_TIMEOUT_FOLGA_S)
    resultado = None
    with open(log_path, 'rb') as fh:
        fh.seek(log_offset)
        trecho = fh.read().decode('utf-8', errors='replace')
    for linha in reversed(trecho.splitlines()):
        linha = linha.strip()
        if linha.startswith('ENSAIO1_') or linha == 'SEM_SINAL_NA_JANELA':
            resultado = linha
            break
    if aguardando_janela(resultado, _diag_controlador(out_dir)):
        # Issue 631: janela fechada/sem votos nao reprova nem
        # queima a prova e nao grava HALT: evidence/ intocada, rc
        # proprio e a bandeja reagenda para a reabertura.
        print(json.dumps({
            'status': 'aguardando_janela', 'resultado': resultado,
            'retry_after_ts': proxima_reabertura_ts(time.time())}))
        return RC_AGUARDANDO_JANELA
    if rc_controlador != 0 or resultado not in (
            'ENSAIO1_DRY_OK', 'SEM_SINAL_NA_JANELA'):
        print(json.dumps({'status': 'dry_nao_aceito',
                          'resultado': resultado,
                          'rc': rc_controlador}))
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
