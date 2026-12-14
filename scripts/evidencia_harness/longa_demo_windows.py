"""Roteiro Windows da DEMO longa portatil (decisao registrada do dono):
duas partes de 210 min na grade M15, em cadeia (B comeca onde A termina),
checkpoint hash-encadeado (o de B so roda depois de validar os bytes/hash
de A) e RESUMO UNICO por parte (trades, acertos, RAM/CPU pico, reconexoes)
em resumo-longa.json sob o work_root, tudo em DELTA por parte.

Sem BUY fora da entrada DEMO-only: o spawn concreto chama
scripts/longa_demo_portatil.py (que recusa REAL na inicializacao), ESPERA
o inicio absoluto da janela e IMPOE o fim (encerra o filho no limite;
estouro = parte falha). A janela inteira (420 min) precisa cair em
mercado forex aberto (mesma regra GMT do ranking: seg-qui integral,
sexta ate 20:55, sab/dom e feriados fechados); NUNCA se troca M15 forex
por sintetico. O build/exe da evidencia e o commit/SHA do PACOTE PORTATIL
verificado pelo manifesto, nunca o instalador.
"""
import argparse
import ctypes
import ctypes.wintypes
import hashlib
import json
import math
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from decimal import Decimal, InvalidOperation
from pathlib import Path

from engine.data.forex_pair_ranking import janela_bloqueada
from scripts.evidencia_harness.segmento_demo_windows import (
    checkpoint, janela, le_totais, valida_checkpoint)

PARTE_MINUTOS = 210
PARTES = ('A', 'B')
RESUMO_NOME = 'resumo-longa.json'
CAMPOS_METRICA = ('ram_pico_mb', 'cpu_pico_pct', 'reconexoes')
_AMOSTRA_S = 30
# Subepisodios: o runner REAL aceita --max-minutes de 1..60 (aceite_1_live_demo);
# cada parte de 210 min roda em subepisodios de 52 min que DRENAM ao sair,
# com checagem de pendencias entre eles (nunca abrir o proximo com intent
# ou contrato pendente) e margem para o fim absoluto da parte.
SUBEP_MINUTOS = 52
SUBEP_MAX = 4
SUBEP_RESTO_MINIMO_S = 300
_GRACIA_FILHO_S = 120
# Categorias CURTAS permitidas no stderr da CLI (nunca str(exc) de erro
# de IO/rede, que pode carregar caminho ou dado do provedor).
_CATEGORIAS = frozenset({
    'janela_mercado_fechado', 'janela_utc_obrigatoria',
    'janela_fora_da_grade_ou_dos_limites', 'sqlite_inconsistente',
    'intent_nao_terminal', 'profit_ilegivel', 'resumo_invalido',
    'amostra_invalida', 'checkpoint_invalido',
    'checkpoint_nao_corresponde_ao_segmento', 'runner_commit_divergente',
    'real_config_ativo_no_work_root', 'erro_io', 'erro_interno',
    'intents_pendentes', 'filho_ativo', 'db_ausente'})




def _pausa_normal_ativa(work_root):
    """True se PAUSA_NORMAL existe no work_root.
    Fonte unica para o gate de pausa normal (igual a _motivo_pausa_gate
    do runner, mas sem as sentinelas STOP/HALT - apenas PAUSA_NORMAL)."""
    return (Path(work_root) / 'PAUSA_NORMAL').exists()


class ParteFalhou(RuntimeError):

    """Spawn da parte retornou saida diferente de zero: aborta a cadeia."""

class PausaNormal(Exception):
    """PAUSA_NORMAL gate ativo: operacao pausada explicitamente.
    Estado distinto de FALHOU (ParteFalhou). Carrega a parte onde ocorreu."""
    def __init__(self, parte):
        self.parte = parte
        super().__init__("pausa_normal_parte_%s" % parte)



def mercado_aberto_suficiente(inicio_epoch, fim_epoch, *,
                              bloqueada=janela_bloqueada):
    """True se TODO instante M15 da janela cai em mercado forex aberto.

    Fail-closed (diferente da sonda read-only, que e fail-open): qualquer
    amostra bloqueada (fim de semana, sexta apos 20:55 GMT, feriado)
    recusa a janela inteira."""
    e = inicio_epoch
    while e < fim_epoch:
        if bloqueada(e, tm_gmt=time.gmtime(e)):
            return False
        e += 900
    return True


def trades_acertos(db):
    """(trades, acertos) acumulados do DB (mode=ro): trades = intents
    settled; acertos = settled com settle_profit numerico > 0. Profit
    ilegivel = fail-closed (ValueError)."""
    with closing(sqlite3.connect(db.resolve().as_uri() + '?mode=ro',
                                 uri=True)) as conn:
        if conn.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
            raise ValueError('sqlite_inconsistente')
        rows = conn.execute("SELECT settle_profit FROM order_intents"
                            " WHERE state='settled'").fetchall()
    acertos = 0
    for (p,) in rows:
        if p is None:
            continue
        try:
            lucro = Decimal(str(p))
        except InvalidOperation:
            raise ValueError('profit_ilegivel') from None
        if lucro > 0:
            acertos += 1
    return len(rows), acertos


def _metricas_limpas(bruto):
    """Allowlist fechada de metricas numericas >= 0. Chaves fora da lista
    NUNCA entram no arquivo (nada de token/caminho vazando via amostrador);
    valor invalido em chave conhecida = fail-closed. 'reconexoes' aqui e
    sempre descartada: quem mede e o roteiro (delta do token-probe)."""
    if bruto is None:
        return {}
    if type(bruto) is not dict:
        raise ValueError('amostra_invalida')
    out = {}
    for k in CAMPOS_METRICA:
        if k == 'reconexoes':
            continue
        v = bruto.get(k)
        if v is None:
            continue
        if (type(v) not in (int, float) or isinstance(v, bool)
                or not math.isfinite(v) or v < 0):
            raise ValueError('amostra_invalida')
        out[k] = v
    return out


def grava_resumo(path, entrada):
    """Arquivo UNICO da longa: uma entrada por parte; regravar a mesma
    parte SUBSTITUI (nunca duplica). Escrita atomica (tmp + replace).
    Retorna o sha256 do arquivo final."""
    path = Path(path)
    if path.exists():
        try:
            obj = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            raise ValueError('resumo_invalido') from None
        if type(obj) is not dict or type(obj.get('partes')) is not list:
            raise ValueError('resumo_invalido')
    else:
        obj = {'schema': 1, 'partes': []}
    obj['partes'] = [p for p in obj['partes']
                     if type(p) is dict and p.get('parte') != entrada['parte']]
    obj['partes'].append(entrada)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix='.resumo-',
                               suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            json.dump(obj, fh, ensure_ascii=False, sort_keys=True)
            fh.write('\n')
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _reconexoes_token_probe(work_root):
    """Reconexoes ACUMULADAS da sessao privada no work_root: linhas
    'reconectado' do token-probe.jsonl (mesma fonte que o runner grava por
    reconexao). Arquivo ausente = 0. O roteiro transforma em delta."""
    p = Path(work_root) / 'token-probe.jsonl'
    if not p.is_file():
        return 0
    n = 0
    with p.open(encoding='utf-8', errors='replace') as fh:
        for linha in fh:
            try:
                if json.loads(linha).get('status') == 'reconectado':
                    n += 1
            except json.JSONDecodeError:
                continue
    return n


def _mem_cpu_linux(pid):
    with open('/proc/%d/statm' % pid) as fh:
        residente = int(fh.read().split()[1])
    ram_mb = residente * (os.sysconf('SC_PAGE_SIZE') / 1048576)
    with open('/proc/%d/stat' % pid) as fh:
        partes = fh.read().rsplit(')', 1)[1].split()
    jiffies = int(partes[11]) + int(partes[12])
    cpu_s = jiffies / os.sysconf('SC_CLK_TCK')
    return ram_mb, cpu_s


class _PMC(ctypes.Structure):
    """PROCESS_MEMORY_COUNTERS no layout REAL do Windows (64 bits): cb e
    PageFaultCount (DWORD) antes de PeakWorkingSetSize (SIZE_T)."""
    _fields_ = [('cb', ctypes.wintypes.DWORD),
                ('PageFaultCount', ctypes.wintypes.DWORD),
                ('PeakWorkingSetSize', ctypes.c_size_t),
                ('WorkingSetSize', ctypes.c_size_t),
                ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),
                ('QuotaPagedPoolUsage', ctypes.c_size_t),
                ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
                ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
                ('PagefileUsage', ctypes.c_size_t),
                ('PeakPagefileUsage', ctypes.c_size_t)]


class _FT(ctypes.Structure):
    _fields_ = [('a', ctypes.wintypes.DWORD), ('b', ctypes.wintypes.DWORD)]


def _mem_cpu_windows(pid, handle, *, k32=None):
    """RAM pico (PeakWorkingSetSize) e CPU acumulada do processo no
    Windows, via ctypes puro. k32 injetavel para prova offline do layout.
    Falha de leitura = (None, None) e o campo NAO entra no resumo."""
    if k32 is None:
        import ctypes as _ct
        k32 = _ct.windll.kernel32
    # GetProcessMemoryInfo: nome classico (psapi) OU prefixo K32 no
    # kernel32 moderno OU psapi.dll direto. API ausente = (None, None):
    # metrica omitida, NUNCA excecao derrubando a prova (achado do dry).
    gpmi = getattr(k32, 'GetProcessMemoryInfo', None)
    if gpmi is None:
        gpmi = getattr(k32, 'K32GetProcessMemoryInfo', None)
    if gpmi is None:
        try:
            import ctypes as _ct2
            gpmi = _ct2.windll.psapi.GetProcessMemoryInfo
        except AttributeError:
            return None, None
    pmc = _PMC()
    pmc.cb = ctypes.sizeof(_PMC)
    if not gpmi(int(handle), ctypes.byref(pmc), pmc.cb):
        return None, None
    cri, sai, ker, usr = _FT(), _FT(), _FT(), _FT()
    if not k32.GetProcessTimes(int(handle), ctypes.byref(cri),
                               ctypes.byref(sai), ctypes.byref(ker),
                               ctypes.byref(usr)):
        return pmc.PeakWorkingSetSize / 1048576, None
    cemns = ((ker.b << 32 | ker.a) + (usr.b << 32 | usr.a))
    return pmc.PeakWorkingSetSize / 1048576, cemns / 1e7


def _mem_cpu(pid, handle=None):
    if sys.platform == 'win32':
        return _mem_cpu_windows(pid, handle)
    return _mem_cpu_linux(pid)


def pendencias_intents(db):
    """Intents/contratos NAO terminais da longa (qualquer estado fora de
    settled/resolved_no_buy). DB ausente = 0 (nenhum intent gravado).
    Leitura mode=ro; banco inconsistente = fail-closed (ValueError)."""
    db = Path(db)
    if not db.exists():
        return 0
    with closing(sqlite3.connect(db.resolve().as_uri() + '?mode=ro',
                                 uri=True)) as conn:
        if conn.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
            raise ValueError('sqlite_inconsistente')
        return conn.execute(
            "SELECT COUNT(*) FROM order_intents WHERE state NOT IN"
            " ('settled','resolved_no_buy')").fetchone()[0]


def verifica_encerramento(proc, db, *, sessao_houve=True):
    """Gate de REABERTURA do 1.0.0 instalado: so 'ok' com o filho da
    longa encerrado E zero intent/contrato pendente no DB da longa.
    DB ausente DEPOIS de uma sessao = 'db_ausente' (nao confundir
    'zero pendencias' com 'nunca houve banco')."""
    if proc is not None and proc.poll() is None:
        return 'filho_ativo'
    if not Path(db).exists():
        return 'db_ausente' if sessao_houve else 'ok'
    if pendencias_intents(Path(db)) > 0:
        return 'intents_pendentes'
    return 'ok'


_CHAVES_CATEGORIA = frozenset({
    'decisao', 'motivo', 'encerramento'})
_VALORES_CATEGORIA = frozenset({
    'ensaio_spawn', 'virtual', 'concluida', 'abortar', 'ok',
    'real_recusado', 'runner_commit_divergente', 'stop_port_ocupada',
    'nao_virtual', 'nao_confirmado', 'ordem_em_prova',
    'ensaio_spawn_min_invalido', 'janela_mercado_fechado',
    'janela_utc_obrigatoria', 'janela_fora_da_grade_ou_dos_limites',
    'sqlite_inconsistente', 'intent_nao_terminal', 'profit_ilegivel',
    'resumo_invalido', 'amostra_invalida', 'checkpoint_invalido',
    'checkpoint_nao_corresponde_ao_segmento',
    'real_config_ativo_no_work_root', 'erro_io', 'erro_interno',
    'intents_pendentes', 'filho_ativo', 'db_ausente',
    'parte_A_falhou', 'parte_B_falhou'})


def _valor_permitido(chave, valor):
    """Allowlist EXATA por chave: categoria conhecida, inteiro, numero,
    booleano ou hash. Qualquer outra chave/valor = linha descartada."""
    if chave in _CHAVES_CATEGORIA:
        return valor in _VALORES_CATEGORIA
    if chave in ('resultado', 'ordens', 'propostas'):
        return valor.isdigit()
    if chave == 'duracao_real_s':
        try:
            return float(valor) >= 0
        except ValueError:
            return False
    if chave == 'db_criado':
        return valor in ('True', 'False')
    if chave == 'prova_sem_ordens':
        return valor == 'virtual'
    if chave == 'partes':
        return bool(valor) and all(p in ('A', 'B')
                                   for p in valor.split(','))
    if chave in ('resumo_sha256', 'pacote_sha256'):
        return (len(valor) == 64
                and all(c in '0123456789abcdef' for c in valor))
    return False


def _linha_permitida(linha):
    """True so se TODA a linha e chave=valor com chave/valor da allowlist
    exata (espacos separam pares; nenhum texto livre)."""
    if linha == '':
        return True
    for tok in linha.split(' '):
        chave, sep, valor = tok.partition('=')
        if not sep or not chave or not _valor_permitido(chave, valor):
            return False
    return True


def _grava_log_categorias(path, texto):
    """Log RESUMIDO do filho do dry: so linhas da allowlist exata;
    qualquer outra vira '[linha-descartada]'. Nunca escreve texto livre,
    valor de segredo ou caminho do filho."""
    linhas = [(l if _linha_permitida(l) else '[linha-descartada]')
              for l in texto.splitlines() if l]
    Path(path).write_text(('\n'.join(linhas) + '\n') if linhas else '',
                          encoding='utf-8')


def spawn_padrao(*, runner_root, commit, work_root, db_path, service,
                 username, pin, llm_service, llm_username, stop_port,
                 python=sys.executable, agora=time.time,
                 dormir=time.sleep, popen=subprocess.Popen,
                 mem_cpu=_mem_cpu, minutos_parte=PARTE_MINUTOS,
                 prova_sem_ordens=False, log_categorias=None,
                 log_prefixo=None):
    """Spawn CONCRETO de uma parte: ESPERA o inicio absoluto da janela
    (fim_epoch - 210 min), sobe a entrada DEMO-only como filho, amostra
    RAM/CPU pico a cada 30s e IMPOE o fim: filho vivo no limite e
    encerrado e a parte conta como falha (exit != 0). Metricas so entram
    no retorno quando MEDIDAS de fato (nunca zero inventado)."""
    estado = {'procs': []}

    def spawn(parte, fim_epoch):
        inicio = fim_epoch - minutos_parte * 60
        espera = inicio - agora()
        if espera > 0:
            dormir(espera)
        met = {}
        if prova_sem_ordens:
            # Dry SEM ORDENS: um unico filho no modo prova (read-only,
            # sem janela propria); a espera do inicio, a amostragem, o
            # watchdog (com a MESMA sequencia terminate->wait->kill->wait
            # no fim absoluto) e as pendencias sao os da longa.
            cmd = [python, str(Path(runner_root) / 'scripts'
                               / 'longa_demo_portatil.py'),
                   '--runner-root', str(runner_root),
                   '--runner-commit', commit,
                   '--work-root', str(work_root),
                   '--db-path', str(db_path),
                   '--service', service, '--username', username,
                   '--pin', pin,
                   '--llm-service', llm_service,
                   '--llm-username', llm_username,
                   '--max-minutes', str(minutos_parte),
                   '--stop-port', str(stop_port),
                   '--prova-sem-ordens']
            saida = {}
            if log_categorias is not None:
                saida = {'stdout': subprocess.PIPE,
                         'stderr': subprocess.STDOUT, 'text': True}
            # PAUSA_NORMAL gate: antes do Popen da prova, trava novas ordens.
            # O filho ativo e o consumidor sao preservados para dreno/reconexao.
            if _pausa_normal_ativa(work_root):
                return 'PAUSADO', met
            try:
                proc = popen(cmd, cwd=str(runner_root), **saida)
            except OSError:
                return 1, met
            estado['procs'].append(proc)
            cpu0 = parede0 = None
            rc = None
            bruto = ''
            try:
              while proc.poll() is None:
                if agora() >= fim_epoch:
                    try:
                        proc.terminate()
                    except Exception:
                        pass
                    try:
                        proc.wait(timeout=60)
                    except Exception:
                        try:
                            proc.kill()
                        except Exception:
                            pass
                        try:
                            proc.wait(timeout=60)
                        except Exception:
                            pass
                    return 1, met
                try:
                    ram, cpu = mem_cpu(proc.pid,
                                       getattr(proc, '_handle', None))
                except (AttributeError, OSError, ValueError) as exc_am:
                    # amostragem e observabilidade, nunca derruba a prova;
                    # loga SO a categoria (uma vez por spawn, sem valores)
                    ram, cpu = None, None
                    if not met.get('_amostra_omitida'):
                        met['_amostra_omitida'] = True
                        print('amostra=omitida motivo='
                              + ('api_ausente'
                                 if type(exc_am) is AttributeError
                                 else 'leitura_invalida'),
                              file=sys.stderr)
                if ram is not None:
                    ant = met.get('ram_pico_mb')
                    met['ram_pico_mb'] = round(
                        ram if ant is None else max(ant, ram), 1)
                marco = time.monotonic()
                if cpu is not None:
                    if cpu0 is not None and marco > parede0:
                        uso = 100.0 * (cpu - cpu0) / (marco - parede0)
                        ant = met.get('cpu_pico_pct')
                        met['cpu_pico_pct'] = round(
                            uso if ant is None else max(ant, uso), 1)
                    cpu0, parede0 = cpu, marco
                dormir(_AMOSTRA_S)
              rc = proc.poll()
            finally:
                # Ordem do dono: o log resumido sai MESMO em aborto do pai
                # (finally). O read drena ate o filho encerrar — limitado
                # pelo --max-minutes do proprio filho.
                if log_categorias is not None:
                    try:
                        bruto = (proc.stdout.read()
                                 if proc.stdout is not None else '')
                    except Exception:
                        bruto = ''
                    # Dica do dono: o sha do pacote amarra prova e build no
                    # MESMO log do spawn (1a linha, allowlist de hash)
                    if log_prefixo is not None:
                        bruto = log_prefixo + ('\n' + bruto if bruto else '')
                    _grava_log_categorias(log_categorias, bruto)
            if rc != 0:
                return (rc if type(rc) is int else 1), met
            if (log_categorias is not None
                    and ('ordens=0' not in bruto
                         or 'propostas=0' not in bruto)):
                # rc 0 sem a linha positiva de zero ordens/propostas =
                # prova INCOMPLETA, nunca sucesso.
                return 1, met
            if pendencias_intents(Path(db_path)) > 0:
                return 1, met
            return 0, met
        subeps = 0
        # Pendencias ANTES do primeiro filho da parte (resto de sessao
        # anterior nunca e carregado para dentro da janela).
        if pendencias_intents(Path(db_path)) > 0:
            return 1, met
        while agora() < fim_epoch - SUBEP_RESTO_MINIMO_S and subeps < SUBEP_MAX:
            # O ultimo subepisodio desconta a gracia: prazo proprio +
            # 120s de graca cabem SEMPRE dentro do fim absoluto.
            minutos = min(SUBEP_MINUTOS,
                          int((fim_epoch - agora() - _GRACIA_FILHO_S) // 60))
            if minutos < 1:
                break
            cmd = [python, str(Path(runner_root) / 'scripts'
                               / 'longa_demo_portatil.py'),
                   '--runner-root', str(runner_root),
                   '--runner-commit', commit,
                   '--work-root', str(work_root),
                   '--db-path', str(db_path),
                   '--service', service, '--username', username,
                   '--pin', pin,
                   '--llm-service', llm_service,
                   '--llm-username', llm_username,
                   '--max-minutes', str(minutos),
                   '--stop-port', str(stop_port)]
            # PAUSA_NORMAL gate: antes de cada subepisodio, trava novos filhos.
            # Sequencia 2->1->0 antes do STOP: subepisodios drenam ate 0.
            if _pausa_normal_ativa(work_root):
                return 'PAUSADO', met
            try:
                proc = popen(cmd, cwd=str(runner_root))
            except OSError:
                return 1, met
            estado['procs'].append(proc)
            subeps += 1
            # Saida GRACIOSA: o filho termina sozinho no proprio
            # --max-minutes (settlement inline); o watchdog so atua com
            # gracia de 120s depois disso, nunca antes do settlement.
            limite_filho = agora() + minutos * 60 + _GRACIA_FILHO_S
            cpu0 = parede0 = None
            while proc.poll() is None:
                # Gracia NUNCA truncada pelo fim da parte: o tamanho do
                # subepisodio ja desconta os 120s (ver acima), entao o
                # limite aqui e so o do filho.
                if agora() >= limite_filho:
                    # Sequencia fixa: terminate, wait; so entao kill,
                    # e kill SEMPRE seguido de wait (sem filho-zumbi).
                    try:
                        proc.terminate()
                    except Exception:
                        pass
                    try:
                        proc.wait(timeout=60)
                    except Exception:
                        try:
                            proc.kill()
                        except Exception:
                            pass
                        try:
                            proc.wait(timeout=60)
                        except Exception:
                            pass
                    return 1, met
                try:
                    ram, cpu = mem_cpu(proc.pid,
                                       getattr(proc, '_handle', None))
                except (AttributeError, OSError, ValueError) as exc_am:
                    # amostragem e observabilidade, nunca derruba a prova;
                    # loga SO a categoria (uma vez por spawn, sem valores)
                    ram, cpu = None, None
                    if not met.get('_amostra_omitida'):
                        met['_amostra_omitida'] = True
                        print('amostra=omitida motivo='
                              + ('api_ausente'
                                 if type(exc_am) is AttributeError
                                 else 'leitura_invalida'),
                              file=sys.stderr)
                if ram is not None:
                    ant = met.get('ram_pico_mb')
                    met['ram_pico_mb'] = round(
                        ram if ant is None else max(ant, ram), 1)
                marco = time.monotonic()
                if cpu is not None:
                    if cpu0 is not None and marco > parede0:
                        uso = 100.0 * (cpu - cpu0) / (marco - parede0)
                        ant = met.get('cpu_pico_pct')
                        met['cpu_pico_pct'] = round(
                            uso if ant is None else max(ant, uso), 1)
                    cpu0, parede0 = cpu, marco
                dormir(_AMOSTRA_S)
            rc = proc.poll()
            if rc != 0:
                return (rc if type(rc) is int else 1), met
            # Drenou? Nenhum subepisodio novo abre com intent/contrato
            # pendente da longa.
            if pendencias_intents(Path(db_path)) > 0:
                return 1, met
        return 0, met

    spawn.estado = estado
    return spawn


def roda_longa(*, janela_inicio, spawn, agora, work_root, db_path, build,
               exe_sha256, amostrador=None):
    """Roda as partes A e B em cadeia. Retorna evidencia com checkpoints.

    Fail-closed: janela fora da grade/limites (janela()), mercado fechado
    em qualquer M15 da janela (mercado_aberto_suficiente), saida != 0 de
    qualquer parte (ParteFalhou, sem chamar a proxima), intent nao
    terminal (le_totais), profit ilegivel (trades_acertos) ou checkpoint
    da parte A que nao bate bytes/hash antes da B (valida_checkpoint).
    O resumo da parte ja gravada PERMANECE se a parte seguinte falhar.
    O spawn devolve exit_code ou (exit_code, metricas); o amostrador
    injetado (testes) sobrepoe RAM/CPU do spawn quando informado;
    'reconexoes' e SEMPRE medida pelo roteiro (delta do token-probe).

    Retomada: se checkpoint-A.json e resumo-longa.json existirem e forem
    validos (mesmo build/exe/janela), pula A e inicia em B restaurando
    contadores do resumo. Checkpoint de outra execucao ou corrompido =
    ValueError('checkpoint_nao_corresponde_ao_segmento').
    """
    work_root = Path(work_root)
    db_path = Path(db_path)
    inicio, fim = janela(janela_inicio, PARTE_MINUTOS, agora)
    if not mercado_aberto_suficiente(inicio, inicio
                                     + 2 * PARTE_MINUTOS * 60):
        raise ValueError('janela_mercado_fechado')

    # --- Retomada: detecta checkpoint A valido e restaura estado ---
    checkpoint_a_path = work_root / 'checkpoint-A.json'
    resumo_path = work_root / RESUMO_NOME
    checkpoint_b_path = work_root / 'checkpoint-B.json'
    retomar_em_b = False
    hashes = {}
    trades_prev = acertos_prev = rnb_prev = 0
    recon_prev = _reconexoes_token_probe(work_root)

    # Qualquer um dos tres arquivos indica estado anterior:
    # aceite somente A + resumo valido com exatamente uma parte A + ausencia de B.
    # Todo outro estado = erro fechado antes de spawn.
    estado_anterior = checkpoint_a_path.exists() or resumo_path.exists() or checkpoint_b_path.exists()

    if not estado_anterior:
        # Primeira execucao limpa: roda A e B normalmente
        pass
    else:
        # Exige estado exato: A + resumo valido com exatamente uma parte A + ausencia de B.
        if checkpoint_b_path.exists() or not (checkpoint_a_path.exists() and resumo_path.exists()):
            raise ValueError('checkpoint_nao_corresponde_ao_segmento')

        try:
            raw_a = checkpoint_a_path.read_bytes()
            if len(raw_a) > 4096:
                raise ValueError('checkpoint_nao_corresponde_ao_segmento')

            # Janela exata calculada do pedido: A deve comecar no inicio pedido e terminar em inicio+210min
            fim_a_esperado = inicio + PARTE_MINUTOS * 60

            # Le e valida resumo
            resumo = json.loads(resumo_path.read_text())
            partes = resumo.get('partes', [])

            # Exige exatamente uma parte 'A' e nenhuma parte 'B'
            if not (len(partes) == 1 and partes[0].get('parte') == 'A'):
                raise ValueError('checkpoint_nao_corresponde_ao_segmento')
            a = partes[0]

            # Valida hash registrado no resumo
            hash_a_registrado = a.get('checkpoint', '')
            if not hash_a_registrado or type(hash_a_registrado) is not str or len(hash_a_registrado) != 64:
                raise ValueError('checkpoint_nao_corresponde_ao_segmento')

            # Valida contadores/estrutura da parte A no resumo antes de spawn
            for campo in ('trades', 'acertos', 'resolved_no_buy'):
                v = a.get(campo)
                if type(v) is not int or v < 0:
                    raise ValueError('checkpoint_nao_corresponde_ao_segmento')

            # Valida checkpoint A contra hash registrado e janela EXATA:
            # inicio_utc == inicio pedido, fim_utc == inicio + 210*60
            valida_checkpoint(checkpoint_a_path, hash_a_registrado, build, exe_sha256, fim_a_esperado)
            obj = json.loads(raw_a)
            if obj['inicio_utc'] != inicio or obj['fim_utc'] != fim_a_esperado:
                raise ValueError('checkpoint_nao_corresponde_ao_segmento')

            # Checkpoint valido: restaura contadores da parte A do resumo
            trades_prev = a['trades']
            acertos_prev = a['acertos']
            rnb_prev = a['resolved_no_buy']
            hashes['checkpoint_A'] = hash_a_registrado

            # Retoma em B: ajusta inicio/fim para a janela exata de B
            retomar_em_b = True
            inicio = fim_a_esperado
            fim = inicio + PARTE_MINUTOS * 60

        except (ValueError, json.JSONDecodeError, KeyError, OSError):
            # Checkpoint invalido/corrompido/outra execucao: falha fechada
            raise ValueError('checkpoint_nao_corresponde_ao_segmento')
    # Define partes a executar: se retomando, so B; senao A e B
    partes_executar = ('B',) if retomar_em_b else PARTES

    for parte in partes_executar:
        # PAUSA_NORMAL gate na abertura de A/B: trava novo subepisodio/ordem.
        # Preserva filho ativo e consumidor para dreno/reconexao da mesma sessao.
        # Reconciliacao no startup posterior (#437) NAO e confundida com dreno.
        if _pausa_normal_ativa(work_root):
            raise PausaNormal(parte)
        if parte != 'A' or retomar_em_b:
            # Encadeamento por hash: os bytes do checkpoint A precisam
            # bater com o digest anunciado ANTES de rodar B.
            # Em retomada, hashes['checkpoint_A'] ja foi validado e carregado.
            valida_checkpoint(work_root / 'checkpoint-A.json',
                              hashes['checkpoint_A'], build, exe_sha256,
                              inicio)
        r = spawn(parte, fim)
        metricas = None
        if type(r) is tuple:
            r, metricas = r
        if amostrador is not None:
            metricas = amostrador(parte)
        if r == 'PAUSADO':
            raise PausaNormal(parte)
        if r != 0:
            raise ParteFalhou('parte_%s_falhou' % parte)
        totais = le_totais(db_path)
        hashes['checkpoint_' + parte] = checkpoint(
            work_root / ('checkpoint-%s.json' % parte), build=build,
            exe=exe_sha256, inicio=inicio, fim=fim, parte=parte,
            totais=totais)
        trades_ac, acertos_ac = trades_acertos(db_path)
        recon_ac = _reconexoes_token_probe(work_root)
        met = _metricas_limpas(metricas)
        met['reconexoes'] = recon_ac - recon_prev
        entrada = {'parte': parte, 'inicio_utc': inicio, 'fim_utc': fim,
                   'trades': trades_ac - trades_prev,
                   'acertos': acertos_ac - acertos_prev,
                   'resolved_no_buy': totais['resolved_no_buy'] - rnb_prev,
                   'metricas': met,
                   'checkpoint': hashes['checkpoint_' + parte]}
        if parte != 'A':
            entrada['checkpoint_anterior'] = hashes['checkpoint_A']
        hashes['resumo_sha256'] = grava_resumo(work_root / RESUMO_NOME,
                                               entrada)
        trades_prev, acertos_prev = trades_ac, acertos_ac
        rnb_prev = totais['resolved_no_buy']
        recon_prev = recon_ac
        inicio, fim = fim, fim + PARTE_MINUTOS * 60
    return {'partes': list(PARTES), 'totais': totais, **hashes}


def monta_parser():
    p = argparse.ArgumentParser(
        prog='longa_demo_windows',
        description='Roteiro da DEMO longa portatil (2 x 210 min, M15, '
                    'DEMO-only, fail-closed)')
    p.add_argument('--janela', required=True,
                   help='inicio ISO UTC da parte A (grade M15)')
    p.add_argument('--runner-root', required=True)
    p.add_argument('--runner-commit', required=True,
                   help='commit amarrado pelo MANIFEST.sha256 do pacote '
                        'portatil (a evidencia vincula ESTE commit)')
    p.add_argument('--pacote-sha256', required=True,
                   help='sha256 do tar do pacote portatil (saida do '
                        'scripts/empacota_runner.py); NUNCA o instalador')
    p.add_argument('--work-root', required=True)
    p.add_argument('--db-path', required=True)
    p.add_argument('--service', required=True)
    p.add_argument('--username', required=True)
    p.add_argument('--pin', required=True)
    p.add_argument('--llm-service', default='')
    p.add_argument('--llm-username', default='')
    p.add_argument('--stop-port', type=int, required=True)
    p.add_argument('--ensaio-spawn-min', type=int, default=None,
                   help='dry de spawn SEM ORDENS (1..60 min): prova '
                        'a maquina de spawn com o filho em '
                        '--prova-sem-ordens; NAO e sessao longa')
    return p


def _encerramento_final(spawn, args):
    """Encerramento comprovado com os HANDLES reais dos filhos (quando o
    spawn e o concreto) + o DB: nenhum filho ativo, nenhuma pendencia,
    DB ausente distinguido. Em spawn injetado (testes), so o banco."""
    procs = getattr(spawn, 'estado', {}).get('procs', [])
    sessao = bool(procs) or Path(args.db_path).exists()
    for proc in procs or [None]:
        enc = verifica_encerramento(proc, Path(args.db_path),
                                    sessao_houve=sessao)
        if enc != 'ok':
            return enc
    return 'ok'


def _categoria(exc):
    """So categorias curtas conhecidas chegam ao stderr (sem caminho,
    sem segredo, sem texto de erro de IO/rede)."""
    if isinstance(exc, ParteFalhou):
        return str(exc)
    if isinstance(exc, OSError):
        return 'erro_io'
    msg = str(exc)
    return msg if msg in _CATEGORIAS else 'erro_interno'


def main(argv=None, *, spawn=None, amostrador=None, agora=None,
         confere=None):
    """CLI do roteiro. Codigos: 0 = longa concluida; 1 = qualquer recusa
    ou falha (categoria curta em stderr, sem segredo nem caminho)."""
    args = monta_parser().parse_args(argv)
    if confere is None:
        from scripts.launcher_demo_continuo import confere_runner_commit
        from types import SimpleNamespace
        confere = lambda: confere_runner_commit(SimpleNamespace(
            runner_root=args.runner_root, runner_commit=args.runner_commit))
    try:
        # Ordem do dono: a trava de REAL e o PRIMEIRISSIMO passo — antes
        # de janela, env, commit e cofre (mesma regra da entrada portatil).
        from engine.ops import real_config as _real_cfg
        if _real_cfg.ativo_e_valido(_real_cfg.carregar(args.work_root)):
            print('decisao=abortar motivo=real_recusado', file=sys.stderr)
            if args.ensaio_spawn_min is not None:
                # aceite do dry: a linha fica GRAVADA no spawn log,
                # com o sha do pacote amarrando prova e build (dica do dono)
                _grava_log_categorias(
                    Path(args.work_root) / 'ensaio-spawn.log',
                    'pacote_sha256=' + args.pacote_sha256
                    + '\ndecisao=abortar motivo=real_recusado')
            return 1
        if not confere():
            print('decisao=abortar motivo=runner_commit_divergente',
                  file=sys.stderr)
            return 1
        if args.ensaio_spawn_min is not None:
            if not 1 <= args.ensaio_spawn_min <= 60:
                print('decisao=abortar motivo=ensaio_spawn_min_invalido',
                      file=sys.stderr)
                return 1
            if spawn is None:
                spawn = spawn_padrao(
                    runner_root=args.runner_root, commit=args.runner_commit,
                    work_root=args.work_root, db_path=args.db_path,
                    service=args.service, username=args.username,
                    pin=args.pin, llm_service=args.llm_service,
                    llm_username=args.llm_username,
                    stop_port=args.stop_port,
                    minutos_parte=args.ensaio_spawn_min,
                    prova_sem_ordens=True,
                    log_categorias=Path(args.work_root)
                    / 'ensaio-spawn.log',
                    log_prefixo='pacote_sha256=' + args.pacote_sha256)
            t0 = time.monotonic()
            agora_fn = time.time if agora is None else (lambda: agora)
            rc, met = spawn('DRY', agora_fn()
                            + args.ensaio_spawn_min * 60)
            # Evidencia HONESTA: duracao real medida, NUNCA rotulada como
            # sessao de N min; zero ordens = capacidade read-only + DB
            # NAO criado (provado), nao apenas "DB vazio".
            db_criado = Path(args.db_path).exists()
            enc = 'ok'
            for proc in getattr(spawn, 'estado', {}).get('procs', [None]):
                enc = verifica_encerramento(proc, Path(args.db_path),
                                            sessao_houve=False)
                if enc != 'ok':
                    break
            print('decisao=ensaio_spawn resultado=%d duracao_real_s=%.1f'
                  ' db_criado=%s encerramento=%s'
                  % (rc, time.monotonic() - t0, db_criado, enc))
            return (0 if rc == 0 and not db_criado and enc == 'ok'
                    else 1)
        if spawn is None:
            spawn = spawn_padrao(
                runner_root=args.runner_root, commit=args.runner_commit,
                work_root=args.work_root, db_path=args.db_path,
                service=args.service, username=args.username, pin=args.pin,
                llm_service=args.llm_service,
                llm_username=args.llm_username, stop_port=args.stop_port)
        ev = roda_longa(janela_inicio=args.janela, spawn=spawn,
                        agora=time.time() if agora is None else agora,
                        work_root=args.work_root, db_path=args.db_path,
                        build=args.runner_commit,
                        exe_sha256=args.pacote_sha256,
                        amostrador=amostrador)
    except PausaNormal as exc:
        # PAUSA_NORMAL = saida normal (0), distinto de FALHOU (1)
        print('decisao=pausa_normal parte=' + exc.parte
              + ' encerramento=' + _encerramento_final(spawn, args))
        return 0
    except (ParteFalhou, ValueError, OSError) as exc:
        print('decisao=abortar motivo=' + _categoria(exc)
              + ' encerramento=' + _encerramento_final(spawn, args),
              file=sys.stderr)
        return 1
    except Exception:
        print('decisao=abortar motivo=erro_interno encerramento='
              + _encerramento_final(spawn, args), file=sys.stderr)
        return 1
    enc = _encerramento_final(spawn, args)
    if enc != 'ok':
        print('decisao=abortar motivo=' + enc, file=sys.stderr)
        return 1
    print('decisao=concluida partes=' + ','.join(ev['partes'])
          + ' resumo_sha256=' + ev['resumo_sha256']
          + ' encerramento=' + enc)
    return 0


if __name__ == '__main__':
    sys.exit(main())
