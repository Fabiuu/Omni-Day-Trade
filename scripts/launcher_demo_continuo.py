"""v22x5/9d (Driver 04:37 + 04:56, decisão registrada): launcher
continuo DEMO.

DRY limpo no checker libera DEMO contínuo sem novo DRY. Este launcher e
o unico caminho versionado para o modo continuo:

- Forex explicito (--symbols, default frxEURUSD), perfil DEMO 96,
  US$1 fixo por ordem (sem parametro de stake: o runner ja nasce US$1 e
  nada aqui multiplica apos perda - sem martingale por construcao).
- Bordas M15 (900s): o spawn acontece DENTRO da janela que precede a
  borda alvo (alvo-900 <= agora < alvo), para o runner mirar exatamente
  a borda alvo; uma borda com episodio terminal (settled/no_signal)
  NUNCA e respawnada (estado duravel). Crash recuperavel relanca a
  MESMA borda se a janela ainda estiver aberta (o runner dedup a ordem
  pelo ledger - restart nunca duplica).
- Gate de evidencia A CADA EPISODIO (valida_dry_evidence reexecuta o
  post-dry: DRY aceito, MESMO commit, MESMA conta DEMO) + audit de
  intents A CADA EPISODIO (leitura ro do sqlite; intent em
  bought_unrecorded/unknown/uncertain = revisao manual, NUNCA relanca).
- Politica de rc ESPELHO do watchdog (Driver 00:07): relanca SO em
  saida limpa/conhecida (0 settled, 8 no_signal auditado) ou crash
  recuperavel (1, 6, >=128) com limite de taxa; rc 4 (stopped_by_owner)
  sai limpo; 2/3/5/desconhecido/ausente, intent incerto, gate reprovado
  ou limite de taxa = PARA: o launcher GRAVA HALT_SISTEMA com motivo
  JSON (parada automatica do sistema; o Driver pode limpar apos
  diagnosticar) e reporta. STOP_DONO/STOP o launcher JAMAIS cria, move
  ou apaga (sagradas, so dono).
- Vinculo do runner (Driver 04:56 ponto 3): o checkout apontado
  (--runner-root) prova o commit declarado (--runner-commit) por git
  rev-parse HEAD QUANDO ha .git, ou pelo MANIFEST.sha256 do pacote
  (linha 'commit:' + sha256 de TODOS os arquivos, conjunto exato) em
  archive imutavel sem .git. Divergencia = nao roda (fail-closed).
  A evidencia amarra o commit DO RUNNER, nunca o do launcher.
- Logs duraveis por episodio (Driver 04:56 ponto 4): stdout/stderr do
  runner em work_root/episodios/ep-<borda>-a<n>.{stdout,stderr}.txt,
  append-only, REDIGIDOS (pin e valores de env com cara de segredo
  nunca persistem); excecao de spawn vira arquivo com classe+traceback.
- Recusa REAL por construcao: sem flag de conta/ambiente; forma do
  loginid validada (assert_demo_loginid) e o runner recusa REAL de novo
  por conta propria (RealModeBlocked).

Tudo injetavel (agora/dormir/spawn/valida/sentinela/git_head/
intents_pendentes) p/ teste e2e sem rede e sem Deriv.
"""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import traceback
from dataclasses import dataclass, field, replace
from decimal import Decimal

# Bootstrap (Driver 04:56 ponto 5): entrada direta
# "python -I -B scripts/launcher_demo_continuo.py" nao tem a raiz do
# repo no sys.path (modo isolado); insere a partir do PROPRIO arquivo.
_RAIZ = str(Path(__file__).resolve().parent.parent)
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

from engine.ops.demo_guard import assert_demo_loginid
from engine.ops.linkguard import is_link
from engine.risk.forex_stake_cfg import cfg_do_env, parse_stake_usd

JANELA_M15_S = 900
SENTINELAS = ('STOP_DONO', 'STOP', 'HALT_SISTEMA')
RUNNER = 'scripts/aceite_1_live_demo.py'
# Politica de rc ESPELHO do runner_watchdog (Driver 00:07 / v22x3).
_RC_LIMPOS = frozenset({0, 8})     # settled/limpo, no_signal auditado
_RC_CRASH_RELIAVEL = frozenset({1, 6})
_RC_STOP_OWNER = 4
_RC_CONHECIDOS = _RC_LIMPOS | _RC_CRASH_RELIAVEL | frozenset({_RC_STOP_OWNER})
_MAX_RELANCAMENTOS = 5
_JANELA_TAXA_S = 600.0
_REDE_FATIA_S = 10.0
_REDE_LONGA_S = 1800.0


def _resumo_rc(contagem):
    """Resumo ordenado das contagens de rc por episodio."""
    partes = [f'rc{n}={contagem[str(n)]}'
              for n in sorted(_RC_CONHECIDOS)
              if str(n) in contagem]
    if 'outros' in contagem:
        partes.append(f"outros={contagem['outros']}")
    return ' '.join(partes)


@dataclass(frozen=True)
class ConfigContinuo:
    # registro: o runner apontado e um checkout IMUTAVEL SEPARADO
    # (ex.: o commit do DRY, a7be531); o launcher pode viver em outro
    # commit. A evidencia amarra o commit DO RUNNER, nunca o do
    # launcher - evidencia de commit divergente reprova o gate.
    runner_root: str
    runner_commit: str
    work_root: str
    db_path: str
    evidence_path: str
    pin: str = field(repr=False)
    symbols: tuple = ('frxEURUSD',)
    janela_s: int = JANELA_M15_S
    stake_usd: Decimal = field(default_factory=lambda: cfg_do_env(os.environ).stake_usd)
    max_minutes: int = 30  # perfil do DRY a7be531 (Driver 05:21)
    news_db: str = ''
    news_status: str = ''
    stop_port: int = 8137
    service: str = ''
    username: str = ''
    llm_service: str = ''
    llm_username: str = ''
    extra_args: tuple = ()
    # issue 70 fatia 2b (criterio do dono): pares bloqueados por
    # manual_review (intent unknown/uncertain) ficam FORA do universo do
    # episodio (--excluir-symbols). Vazio = comportamento byte-identico.
    excluir_pares: object = ()
    # v22x24 (Driver 09:43): troca versionada do launcher - sai limpo
    # DEPOIS do episodio corrente terminar, sem respawnar a borda.
    exit_after_current: bool = False
    # Janela por variante (opt-in; None = comportamento identico ao
    # anterior). corte = min(inicio + janela, deadline_abs).
    janela_variante_min: object = None
    deadline_abs_epoch: object = None
    # Corte efetivo repassado ao runner por episodio (env
    # ODT_CORTE_DISPATCH_EPOCH); None = runner identico.
    corte_epoch: object = None


def sentinela_presente(work_root):
    """Devolve o NOME da sentinela presente (ou None). Leitura pura:
    STOP_DONO/STOP/HALT_SISTEMA JAMAIS criadas/movidas/apagadas aqui -
    exceto a GRAVACAO de HALT_SISTEMA em parada automatica (_halt)."""
    for nome in SENTINELAS:
        if (Path(work_root) / nome).exists():
            return nome
    return None


def _halt(cfg, motivo, detalhe=None, *, medicao=None):
    """Parada automatica do sistema: grava HALT_SISTEMA com motivo JSON
    (o Driver pode limpar apos diagnosticar). Erro de gravacao NUNCA
    relanca (o desfecho 'halt' segue reportado)."""
    rec = {'motivo': motivo, 'ts': round(time.time(), 3)}
    if detalhe is not None:
        rec['detalhe'] = detalhe
    path = Path(cfg.work_root) / 'HALT_SISTEMA'
    texto = json.dumps(rec, sort_keys=True)
    try:
        path.write_text(texto, encoding='utf-8')
    except OSError:
        gravado = False
    else:
        gravado = True
    if gravado and medicao is not None:
        try:
            from engine.storage.halt_status import write_halt_measurement

            write_halt_measurement(path, texto, medicao)
        except Exception:
            medicao = None
    if medicao is not None:
        rec['medicao'] = medicao
    try:
        _registra(cfg, dict({'evento': 'halt'}, **rec))
    except Exception:
        return 'halt', motivo
    return 'halt', motivo


_CHECKER_SNIPPET = (
    'import importlib.util,json,sys;'
    'sys.path.insert(0,sys.argv[6]);'
    'espec=importlib.util.spec_from_file_location("checker_runner",sys.argv[1]);'
    'm=importlib.util.module_from_spec(espec);espec.loader.exec_module(m);'
    'st,mot=m.valida_dry_evidence(sys.argv[2],pin=sys.argv[3],'
    'code_hash=sys.argv[4],symbol=sys.argv[5]);'
    'print(json.dumps({"status":st,"motivos":list(mot or [])}))')


# Driver 05:18 (equivalencia versionada): a evidencia de commit E so
# vale para runner R se ops/equivalencia-evidencia.json (dentro do
# archive R, coberto pelo MANIFEST) declarar E e a LISTA FECHADA de
# arquivos que mudaram - restrita a feed/launcher/testes; ZERO em
# binder/checker/runner de decisao/supervisor. O arquivo NAO lista o
# proprio R (auto-referencia impossivel); R ja e provado pelo MANIFEST.
# Fonte unica da lista fechada e da leitura: engine/ops/migracao_update
# (bug 17: a pre-checagem do bootstrap usa a MESMA equivalencia, sem
# uma segunda copia divergente).


def _equiv_arquivos_ok(arquivos):
    """Lista fechada de CATEGORIAS: so feed/launcher/testes. Qualquer
    arquivo fora (binder, checker, runner de decisao, supervisor, ...)
    = recusa fail-closed."""
    from engine.ops.migracao_update import equiv_arquivos_ok
    return equiv_arquivos_ok(arquivos)


def _commit_equivalente(cfg):
    """Commit E equivalente aceito para o runner R, ou None. O arquivo
    de equivalencia vem do PROPRIO runner-root (archive R): adultera-lo
    invalida o MANIFEST (sha256), entao a declaracao e a prova."""
    from engine.ops.migracao_update import commit_equivalente_evidencia
    return commit_equivalente_evidencia(cfg.runner_root)



def _python_sem_console():
    # decisão registrada (janela preta no host): no Windows o filho
    # usa o pythonw.exe IRMAO do sys.executable (sem subsistema de
    # console); fora do Windows, o proprio sys.executable.
    if os.name != 'nt':
        return sys.executable
    import ntpath
    alvo = ntpath.join(ntpath.dirname(sys.executable), 'pythonw.exe')
    return alvo if os.path.isfile(alvo) else sys.executable


def _hidden_spawn_kwargs():
    # decisão registrada: CREATE_NO_WINDOW + STARTF_USESHOWWINDOW em TODO
    # subprocess no Windows (runner, checker, stop-server, git); fora
    # do Windows, {}.
    if os.name != 'nt':
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    return dict(creationflags=subprocess.CREATE_NO_WINDOW, startupinfo=si)


EVIDENCIA_NOME = 'ensaio1-dry-evidence.json'   # mesmo nome que o controlador do DRY grava


def caminho_evidencia(work_root, commit):
    """UNICO ponto que define onde mora a evidencia do DRY aceito (o dono
    28/11): launcher (default de --evidence) e controlador do DRY (via
    --imprime-caminho-evidencia) usam ESTA funcao, nunca duas strings.
    <work_root>/evidence/<12 primeiros hex do commit>/ensaio1-dry-evidence.json.
    Uma pasta por commit: o zip da evidencia mora ao lado do manifesto (a
    validacao o acha pelo zip_name) e nao colide entre commits."""
    c = str(commit or '').strip().lower()
    if len(c) < 12 or any(ch not in '0123456789abcdef' for ch in c):
        raise ValueError('commit_invalido')
    return Path(work_root) / 'evidence' / c[:12] / EVIDENCIA_NOME


def _pid_vivo(pid):
    """Processo existe? POSIX: kill 0. Windows: OpenProcess + exit code
    (259 = STILL_ACTIVE); handle invalido = morto."""
    if type(pid) is not int or pid <= 0:
        return False
    if os.name == 'nt':
        try:
            import ctypes
            k32 = ctypes.windll.kernel32
            h = k32.OpenProcess(0x1000, False, pid)
            if not h:
                return False
            code = ctypes.c_ulong()
            ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
            k32.CloseHandle(h)
            return bool(ok) and code.value == 259
        except Exception:
            return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _news_servico_proprio_vivo(cfg):
    """Painel 24/7 (o dono): o news roda como tarefa propria, fora do
    ciclo de vida do launcher/runner. Se o lock/PID do servico (mesmo root
    <work_root>/news-runtime que o irmao usa) aponta processo vivo, o
    launcher NAO sobe irmao (nem religa a cada borda). Qualquer duvida
    (arquivo ausente/ilegivel) = False, e o irmao sobe como antes."""
    try:
        pid_file = (Path(cfg.work_root) / 'news-runtime' / 'news'
                    / 'news_runtime_service.pid')
        pid = int(pid_file.read_text(encoding='ascii').strip())
    except (OSError, ValueError):
        return False
    return _pid_vivo(pid)


def _news_irmao_inicia(cfg):
    """v22x36f (escopo do bloco): sobe o NewsRuntime IRMAO do commit
    ATUAL (scripts/news_runtime_service.py do runner_root conferido
    pelo manifesto), nunca de review velho - a tarefa antiga do
    agendador apontava para um checkout de review e estava parada.
    Instancia unica por root: o lock/PID do proprio servico derruba
    duplicado (rc3). Falha de spawn NUNCA derruba o launcher: news e
    insumo auxiliar e o runner segue com os gates fail-closed."""
    try:
        if _news_servico_proprio_vivo(cfg):
            return None, 'news_servico_proprio_ativo'
        servico = Path(cfg.runner_root) / 'scripts' / \
            'news_runtime_service.py'
        if not servico.is_file():
            return None, 'news_runtime_ausente'
        root = Path(cfg.work_root) / 'news-runtime'
        argv = [_python_sem_console(), '-I', '-B', '-u', str(servico),
                '--execute-approved-sources', '--root', str(root),
                '--include-reviewed-batch-two', '--include-geopolitics',
                '--stop-file',
                str(Path(cfg.work_root) / 'STOP_NEWS_IRMAO')]
        if getattr(cfg, 'news_db', None):
            argv += ['--db', cfg.news_db]
        if getattr(cfg, 'news_status', None):
            argv += ['--status', cfg.news_status]
        # o dono (ativar tudo): o servico busca o FXNewsBias (1 passo
        # por rodada; o fetcher limita a 1 busca/3 h e le a chave do
        # Credential Manager). Chave ausente = alerta no painel, sem erro.
        _env_news = dict(os.environ)
        _env_news['ODT_FXNEWSBIAS_FETCH'] = '1'
        # Lote 2b: GDELT Doc (query forex/moeda/juros), mesmo banco que o
        # runner le (ODT_GDELT_DOC_DB). Um servico, um limitador.
        _env_news['ODT_GDELT_DOC_FETCH'] = '1'
        _env_news['ODT_GDELT_DOC_DB'] = str(
            Path(_news_caminhos(cfg)[1]).parent / 'gdelt_doc.sqlite')
        # GDELT Events/GKG (coleta, nao muda voto): fontes vivas no
        # /saude; o passo respeita 1 ciclo/900 s e folga de 5 s.
        _env_news['ODT_GDELT_EVENTS_FETCH'] = '1'
        proc = subprocess.Popen(argv, cwd=str(cfg.runner_root),
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, env=_env_news,
                                **_hidden_spawn_kwargs())
        return proc, None
    except Exception as exc:
        return None, 'news_spawn_falho:%s' % type(exc).__name__


def _news_irmao_vivo(proc):
    # v22x36f: poll() sem excecao = ciclo de vida do irmao; None = vivo.
    try:
        return proc is not None and proc.poll() is None
    except Exception:
        return False


def _symbol_gate_continuo(cfg):
    """update1 (registro): no continuo o gate aceita evidencia
    de QUALQUER par forex do universo do MESMO commit/pin - o simbolo
    conferido pelo checker e o do proprio manifesto da evidencia (o
    checker segue exigindo par forex conhecido em _FOREX_CHECKER e o
    mesmo code_hash/pin/zip, com reexecucao pos-dry). Sintetico/R_100
    nunca entra por aqui: sem prefixo frx cai no default do perfil e o
    gate reprova como antes. Manifesto ilegivel = default (o checker
    reporta evidencia_ausente/ilegivel)."""
    try:
        with open(cfg.evidence_path, encoding='utf-8') as f:
            man = json.load(f)
    except (OSError, ValueError):
        return cfg.symbols[0]
    sym = man.get('symbol') if type(man) is dict else None
    if type(sym) is str and sym.startswith('frx'):
        return sym
    return cfg.symbols[0]


def _roda_checker(cfg, code_hash):
    checker = Path(cfg.runner_root) / 'scripts' / 'check_ensaio1_live_demo.py'
    if not checker.is_file():
        return 'checker_ausente', ['checker_ausente_no_runner_root']
    cmd = [_python_sem_console(), '-I', '-B', '-c', _CHECKER_SNIPPET,
           str(checker), str(cfg.evidence_path), cfg.pin,
           code_hash, _symbol_gate_continuo(cfg), str(Path(cfg.runner_root))]
    try:
        r = subprocess.run(cmd, cwd=str(cfg.runner_root),
                           capture_output=True, text=True, timeout=180,
                           **_hidden_spawn_kwargs())
    except Exception:
        return 'gate_erro', ['checker_falhou']
    if r.returncode != 0:
        return 'gate_erro', ['checker_rc=%d' % r.returncode]
    try:
        d = json.loads(r.stdout.strip().splitlines()[-1])
        return d['status'], list(d.get('motivos') or [])
    except (ValueError, KeyError, IndexError, TypeError):
        return 'gate_erro', ['checker_saida_invalida']


def _valida_default(cfg):
    """Driver 05:13 (revisao 9d, ponto B): o checker e o do RUNNER-ROOT
    (o codigo amarrado ao commit do MANIFEST), NUNCA o do pacote do
    launcher - subprocesso isolado (-I -B) com cwd/sys.path do runner,
    para a arvore do launcher nao contaminar sys.modules.
    registro: evidencia do MESMO commit; sem match, tenta a
    equivalencia versionada (E declarado + lista fechada)."""
    status, motivos = _roda_checker(cfg, cfg.runner_commit)
    if status == 'dry_evidence_ok':
        return status, motivos
    equiv = _commit_equivalente(cfg)
    if equiv is None or equiv == cfg.runner_commit:
        return status, motivos
    status2, motivos2 = _roda_checker(cfg, equiv)
    if status2 == 'dry_evidence_ok':
        return status2, ['equivalencia:%s' % equiv]
    return status, motivos


# Driver 05:19 (H): perfil fixo "demo96-continuo" = configuracao do
# DRY aceito (a7be531 05:15). NENHUM parametro livre aqui: mudanca e
# commit novo + revisao do Driver.
_PERFIL_DEMO96_ARGS = (
    '--feed-reconnect', 'on',
    '--feed-reconnect-infinito',
    '--feed-tick-watchdog-s', '10',
    '--feed-tick-log',
    '--feed-fallback-par',
    '--e4-memory-enabled',
)


def argv_runner(cfg):
    """Comando EXPLICITO do episodio = perfil FIXO "demo96-continuo"
    (Driver 05:19 H): a MESMA linha do DRY a7be531 aceito 05:15, SEM
    --dry-dispatch e SEM --symbols (o universo default completo e
    exigencia do --feed-fallback-par). v22x36i (decisão registrada): SEM
    --par-validado-dry fixo - o continuo usa o SELETOR COMPLETO dos
    pares (decisão registrada
    snapshot fresco e payout comprovado, fail-closed sem as duas
    provas); a flag segue existindo para o DRY via controlador ps1.
    v22x36h fix (decisão registrada): o continuo de PRODUCAO liga os 25
    pares via --universo-forex-25 (e com eles a ancora T-90 do
    runner); sem a flag este caminho caia na PAIRS de 3.
    Sem stake, sem conta, sem ambiente livre: nada aqui pode escalar
    ou sair de DEMO."""
    if type(cfg.stake_usd) is not Decimal:
        raise ValueError("stake_usd_invalido")
    try:
        parse_stake_usd(str(cfg.stake_usd))
    except ValueError:
        raise ValueError("stake_usd_invalido") from None
    if type(cfg.runner_commit) is not str or len(cfg.runner_commit) != 40:
        raise ValueError('runner_commit_invalido')
    if cfg.extra_args:
        raise ValueError('extra_args_proibido_no_perfil_fixo')
    return [_python_sem_console(), '-I', '-B', '-u',
            str(Path(cfg.runner_root) / RUNNER),
            '--aceite1-live-demo',
            '--code-hash', cfg.runner_commit,
            '--max-minutes', str(cfg.max_minutes),
            '--db-path', cfg.db_path,
            '--work-root', cfg.work_root,
            '--service', cfg.service, '--username', cfg.username,
            '--pin', cfg.pin,
            '--llm-service', cfg.llm_service,
            '--llm-username', cfg.llm_username,
            '--feed-reconnect', 'on',
            '--feed-tick-watchdog-s', '10',
            '--e4-memory-enabled',
            '--feed-tick-log',
            # Bug 33: bordas/janelas no relogio do servidor Deriv
            # (offset medido e logado; painel publica o offset).
            '--clock-sync',
            '--export-votes-jsonl',
            '--prompt-variant', 'anti_bias',
            '--feed-reconnect-infinito',
            '--feed-fallback-par',
            '--perfil-demo-96',
            '--universo-forex-25',
            '--persist-panel-json',
            str(Path(cfg.work_root) / 'painel-ciclos.json')] + (
            # issue 70 fatia 2b (criterio do dono): pares bloqueados por
            # manual_review fora do universo; vazio = byte-identico.
            ['--excluir-symbols', ','.join(sorted(cfg.excluir_pares))]
            if getattr(cfg, 'excluir_pares', None) else [])


# ENV fixa do perfil (Driver 05:21): warmup/Atlas ligados, UTF-8, sem
# bytecode; ODT_RUN_ID entra por episodio no spawn; credenciais NUNCA
# em env (so os 5 nomes ODT_CFG_* via argv); pool LLM/herdadas vem do
# ambiente do supervisor. news_db/news_status sao caminhos DA MAQUINA
# (cfg), nunca versionados em codigo.
_PERFIL_ENV_FIXA = {
    # Frente 1: os 11 agentes votam (CALL/PUT/ESPERAR); o seletor nao
    # exclui mais volatilidade/entry_timer/context_score.
    'PYTHONUTF8': '1',
    'PYTHONDONTWRITEBYTECODE': '1',
    'ODT_FEED_WARMUP': '1',
    'ODT_ATLAS_USD_FEED': '1',
    # v22x36 v4 (decisão registrada): aprendizado LLM ON na DEMO
    # (memoria de aprendizado no prompt + pesos aprendidos por
    # agente/par no select; 4 chaves validas confirmadas >= 3).
    'ODT_APRENDIZADO_LLM': '1',
    # decisão registrada + dry 1 verde (876a42cc): cada flag
    # entra no perfil fixo SO depois de passar no dry. Informativas, sem
    # gate: Stooq/F&G no pacote do Fumi e teto do Atlas calibrado.
    'ODT_STOOQ_FNG': '1',
    # DXY: semente historica (candles diarios da Deriv) em tarefa de fundo.
    'ODT_DXY_SEMENTE': '1',
    'ODT_ATLAS_CALIBRA': '1',
    # decisão registrada + dry 2 verde (8077fc8e): Atlas forca
    # por moeda nos 25 pares (pares sem USD ajustam), so modula, sem gate.
    'ODT_ATLAS_MOEDAS': '1',
    # decisão registrada: NUMERICO entra se o dry quente sair verde
    # sem problema de RAM/lag. Aprendizado numerico so modula voto,
    # sem gate. Entrega ao Driver so apos o verde do quente.
    'ODT_APRENDIZADO_NUMERICO': '1',
    # decisão registrada ordem: cada flag entra apos o proprio dry. Dry 4
    # (PRE_TREINO, a53e6542) verde 22:45 na 1a borda de processo novo.
    # GRAFICO segue fora ate o dry 5.
    'ODT_PRE_TREINO': '1',
    # assistente 30/11: borda alem do teto E-8 e encerrada com motivo, sem reentrar
    # na fila (loop de COLETA_DEADLINE 0,25 s no dry 8e30eaed). Nao e gate.
    'ODT_BORDA_ENCERRA_E8': '1',
    # decisão registrada (regra: nada desligado no instalador): restart com
    # contrato aberto reconcilia da Deriv no boot (1 spawn
    # --reconcile-only, settlement read-only, sem ordem) em vez do
    # HALT intents_manual_review (episodio 14:51 BRT). Segue
    # fail-closed: pendencia nao reconciliavel, falha do spawn ou
    # audit sujo = halt manual como antes.
    'ODT_RECONCILIA_NO_BOOT': '1',
    'ODT_MEMORIA_CONSOLIDADA': '1',
    # Ciclo noturno completo (issue 342): reflexao, treino, prova
    # walk-forward e troca so se melhor, com piso de peso 0,90 em
    # todas as rotas. Ligado de fabrica no perfil; o launcher agenda
    # entre episodios e o runner consome os pesos da versao ativa.
    'ODT_CICLO_NOTURNO': '1',
    # assistente 30/11: model = rota real por voto; Raiden como controle.
    'ODT_VOTOS_LOG_REAL': '1',
    'ODT_USO_POR_AGENTE': '1',
    'ODT_FILA_BORDA_RESUMIDA': '1',
    # assistente 30/11: relay do painel Vercel ligado no perfil do DRY. Sem as 3
    # credenciais (Credential Manager ODT_CFG_RELAY) o relay_loop sai 'disabled'.
    'ODT_RELAY_ENABLED': '1',
    # assistente 30/11: candle por ticks em SOMBRA (so grava local vs API).
    'ODT_CANDLE_TICKS': '1',
    # assistente 30/11: t_ciclo_s e restam_borda_s em toda linha do cycle-log.
    'ODT_FASES_LOG': '1',
    # assistente 30/11: log de erros com solucao (errors.jsonl + canal do relay).
    'ODT_ERROS_LOG': '1',
    'ODT_CICLO_PRESO': '1',  # vigia de ciclo preso (so registra)
    # assistente 30/11: resumo final de fim de ciclo (quorum + desfecho).
    'ODT_RESUMO_FINAL': '1',
    # Dry 5 (GRAFICO, 9001aedc) verde 23:00 BRT: velas OHLC + sinais do
    # estudo nos LLMs de direcao. Pacote final do soak DEMO.
    'ODT_GRAFICO': '1',
    # Observabilidade (pacote offline): contagem LLM por ciclo e por
    # provedor no cycle-log. Nao muda decisao; ausente = log legado.
    'ODT_LOG_CONTAGEM_PROVEDOR': '1',
    # Observabilidade (pacote offline): motivo curto por voto e /saude
    # por agente. So log/registro; ausentes = linha e painel legados.
    'ODT_MOTIVO_VOTO': '1',
    'ODT_SAUDE_POR_AGENTE': '1',
    # pacote 7 (ordem do usuario 30/11, para o dry de 2h): flags novas ON no
    # perfil. Todas OFF por padrao no codigo; leitura/log/exibicao, nada
    # chega a ordem REAL. ODT_PARSE_ABSTENCAO fica no pacote final so se o
    # dry passar.
    'ODT_SAUDE_LINHAS': '1',
    'ODT_MACRO_OFICIAL_FETCH': '1',
    'ODT_PARSE_ABSTENCAO': '1',
    'ODT_MEDIDOR_RESERVA': '1',
    'ODT_SALDO_JSON': '1',
    'ODT_SALDO_ULTIMO': '1',
    'ODT_COBERTURA_JANELA': '1',
    # Itens 15 e 16 ligados no perfil do instalador (fabrica tudo ON):
    # redutor de stake por streak (DEMO, nunca aumenta) e bloqueio por
    # exposicao de moeda (fail-closed). Default do codigo segue OFF.
    'ODT_FLAG_STREAK_STAKE': '1',
    'ODT_FLAG_EXPOSICAO_MOEDA': '1',
    # Nada desligado no perfil de fabrica: sombra/diagnostico/backup
    # ligados (somente leitura/log/sombra; default do codigo segue OFF
    # para os testes). Warming-up vai com a migracao da coluna
    # warming_up em supabase/migrations; antes dela o relay refaz o
    # upsert sem a chave aditiva (PGRST204) e volta sozinho depois.
    'ODT_SELETOR_SOMBRA': '1',
    'ODT_GATE_SOMBRA': '1',
    'ODT_WARMING_UP_ESTADO': '1',
    'ODT_BACKUP_LOGS': '1',
    'ODT_NEWS_BOOT_DIAG': '1',
    # Frente 2: analise continua fora da borda ligada de fabrica no
    # perfil do instalador (scheduler escalonado + staging por par
    # consumido pelo dispatch 3B da borda; default do codigo OFF).
    # Protecoes intactas: HALT/PAUSAR barra antes de analisar,
    # stake/limite sao os do dispatch da borda.
    'ODT_ANALISE_CONTINUA': '1',
}

# Driver 05:31 (ponto 2): pool LLM do DRY, SO SE AUSENTE (o plano B
# chama o launcher DIRETO, sem o supervisor que as inicializava;
# nunca presumir env de outro processo, nunca sobrescrever a do op).
# groq por ULTIMO na cadeia (item 418 revogado): alocacao pequena
# de fallback free; sem rota viva, sem voto/falha fechada.
_PERFIL_ENV_POOL_LLM = {
    'AI_PROVIDERS_CHAIN': 'nvidia,gemini,openrouter,groq',
    'AI_LLM_USERNAMES_GEMINI': 'gemini-1,gemini-2',
    'AI_MODELS_GEMINI': 'gemini-3.1-flash-lite,gemini-3.5-flash-lite',
    'AI_LLM_USERNAMES_OPENROUTER': 'openrouter-1',
    'AI_MODELS_OPENROUTER':
        'nvidia/nemotron-3.5-lightning:free,'
        'nvidia/nemotron-3-ultra-550b-a55b:free',
    'AI_LLM_USERNAMES_GROQ': 'groq-1',
    'AI_MODELS_GROQ': 'openai/gpt-oss-20b,openai/gpt-oss-120b,'
                      'qwen/qwen3.8-27b',
}


_QWEN_GROQ = 'qwen/qwen3.8-27b'


def _valida_politica_cadeia(env):
    """ODT_POLICY_CADEIA ligada com caminho inexistente ou JSON invalido
    = falha ALTA na partida (ValueError com motivo claro), nunca queda
    silenciosa para o launcher de hoje. '1'/true/yes/on = JSON padrao do
    checkout do launcher. Nenhum conteudo do arquivo e logado."""
    import json as _json
    bruto = (env.get('ODT_POLICY_CADEIA') or '').strip()
    if bruto.lower() in ('1', 'true', 'yes', 'on'):
        bruto = str(Path(__file__).resolve().parents[1] / 'docs'
                    / 'politica_cadeia_pacote5.json')
    try:
        dados = _json.loads(Path(bruto).read_text(encoding='utf-8'))
    except OSError:
        raise ValueError('ODT_POLICY_CADEIA: arquivo nao encontrado ou '
                         'ilegivel: %s' % bruto) from None
    except ValueError:
        raise ValueError('ODT_POLICY_CADEIA: JSON invalido: %s'
                         % bruto) from None
    if (type(dados) is not dict or type(dados.get('default')) is not dict
            or type(dados.get('roles')) is not dict):
        raise ValueError('ODT_POLICY_CADEIA: politica sem default/roles: %s'
                         % bruto)


def _qwen_no_groq_se_cadeia(env):
    """Pacote 5 (decisão registrada): com ODT_POLICY_CADEIA ligada, o modelo qwen
    entra no AI_MODELS_GROQ (synthesis e analyst_news comecam por ele na
    cadeia). Sem a env, o env fica identico a antes. Nao duplica; so
    nomes de modelo, nenhum segredo."""
    if (env.get('ODT_POLICY_CADEIA') or '').strip().lower() in (
            '', '0', 'false', 'no', 'off'):
        return
    _valida_politica_cadeia(env)
    atual = [m.strip() for m in
             (env.get('AI_MODELS_GROQ') or '').split(',') if m.strip()]
    if _QWEN_GROQ not in atual:
        atual.append(_QWEN_GROQ)
        env['AI_MODELS_GROQ'] = ','.join(atual)


def _git_head_default(runner_root):
    r = subprocess.run(['git', '-C', runner_root, 'rev-parse', 'HEAD'],
                       capture_output=True, text=True,
                       **_hidden_spawn_kwargs())
    if r.returncode != 0:
        return None
    return r.stdout.strip()


def _confere_manifesto(root, runner_commit):
    """Archive imutavel SEM .git (Driver 04:56 ponto 3): a prova de
    commit e o MANIFEST.sha256 do pacote - linha 'commit:' igual ao
    commit declarado, sha256 de TODOS os arquivos listados batendo e
    conjunto EXATO (fora MANIFEST.sha256/GITLEAKS-ARCHIVE.txt).
    Qualquer divergencia = False (fail-closed)."""
    man = root / 'MANIFEST.sha256'
    if not man.is_file():
        return False
    try:
        linhas = man.read_text(encoding='utf-8').splitlines()
    except OSError:
        return False
    commit = None
    esperado = {}
    for linha in linhas:
        if linha.startswith('commit: '):
            commit = linha.split(':', 1)[1].strip()
            continue
        m = re.match(r'^([0-9a-f]{64})  \./(.+)$', linha)
        if m:
            esperado[m.group(2)] = m.group(1)
    if commit != runner_commit or not esperado:
        return False
    extras = {'MANIFEST.sha256', 'GITLEAKS-ARCHIVE.txt'}
    # Driver 05:13 (correcao): caches de ferramenta por LISTA FECHADA -
    # qualquer outro extra segue divergencia (fail-closed).
    caches = {'__pycache__', '.pytest_cache'}
    reais = {}
    for dirpath, _dirs, files in os.walk(root):
        for nome in files:
            p = Path(dirpath) / nome
            rel = p.relative_to(root).as_posix()
            if rel in extras or caches.intersection(p.relative_to(root).parts):
                continue
            reais[rel] = p
    if set(reais) != set(esperado):
        return False
    for rel, p in reais.items():
        try:
            h = hashlib.sha256(p.read_bytes()).hexdigest()
        except OSError:
            return False
        if h != esperado[rel]:
            return False
    return True


def confere_runner_commit(cfg, *, git_head=None, manifesto=None):
    """O checkout apontado PRECISA provar o commit declarado (que e o
    commit amarrado pela evidencia): git rev-parse HEAD com .git, ou
    MANIFEST.sha256 integro em archive sem .git. Divergencia = nao roda."""
    root = Path(cfg.runner_root)
    if (root / '.git').exists():
        if git_head is None:
            git_head = _git_head_default
        return git_head(str(root)) == cfg.runner_commit
    if manifesto is None:
        manifesto = _confere_manifesto
    return manifesto(root, cfg.runner_commit)


_RE_SEGREDO_ENV = re.compile(r'TOKEN|SECRET|PASSWORD|_KEY|_PIN\b')


def _redige(texto, cfg):
    """Redacao ANTES de persistir (Driver 04:56 ponto 4): pin e valores
    de env com cara de segredo nunca viram arquivo."""
    if not texto:
        return texto
    out = texto
    if cfg.pin:
        out = out.replace(cfg.pin, '<pin>')
    for k, v in os.environ.items():
        if v and len(v) >= 8 and _RE_SEGREDO_ENV.search(k):
            out = out.replace(v, '<redigido>')
    return out


def _news_caminhos(cfg):
    """(db, status) de noticias do episodio: o de cfg quando informado,
    senao o layout padrao do servico irmao sob work_root."""
    base = Path(cfg.work_root) / 'news-runtime' / 'news'
    db = getattr(cfg, 'news_db', None) or str(base / 'news.sqlite')
    st = (getattr(cfg, 'news_status', None)
          or str(base / 'news_runtime_status.json'))
    return db, st


def guarda_news_db(env):
    """Guarda de partida: o perfil espera noticias (analyst_news). Devolve
    None se ODT_FOREX_NEWS_DB aponta para um arquivo existente, senao a
    mensagem de ERRO (sem caminho completo de usuario alem do indicado).
    So informa: nunca derruba o runner."""
    db = (env.get('ODT_FOREX_NEWS_DB') or '').strip()
    if not db:
        return 'ERRO news: ODT_FOREX_NEWS_DB ausente, analyst_news ficara missing'
    if not Path(db).is_file():
        return ('ERRO news: arquivo do banco de noticias nao existe (%s), '
                'analyst_news ficara missing' % db)
    return None


# Falhas ao emitir a linha de boot efetiva (so contador; a linha NUNCA muda o
# spawn: argv, env e cwd passados ao run() sao os mesmos com ou sem ela).
_BOOT_LINHA_FALHAS = 0


def linha_runner_efetivo(env, argv):
    """Linha de log (so leitura) do que o runner VAI receber: valor LITERAL de
    ODT_DEBATE_GROQ_PRIMEIRO no env do filho e modo de universo lido do argv
    real. Nao muta env/argv; sem segredo (valor curto e saneado)."""
    bruto = env.get('ODT_DEBATE_GROQ_PRIMEIRO') if hasattr(env, 'get') else None
    if bruto is None:
        literal = 'ausente'
    else:
        literal = ''.join(c for c in str(bruto)[:16]
                          if c.isalnum() or c in '_.-') or 'vazia'
    av = [str(x) for x in (argv or [])]
    u25 = '--universo-forex-25' in av
    return {'launcher_continuo': 'runner_efetivo',
            'ODT_DEBATE_GROQ_PRIMEIRO': literal,
            'universo_forex_25': u25,
            'universo': 'forex25' if u25 else 'default'}


def _emite_linha_runner_efetivo(env, argv, escreve=None):
    """Imprime a linha de boot efetiva. Falha de saida vira contador, nunca
    excecao: log nao pode impedir o episodio."""
    global _BOOT_LINHA_FALHAS
    try:
        linha = json.dumps(linha_runner_efetivo(env, argv), sort_keys=True)
        (escreve or print)(linha)
    except (OSError, ValueError):
        _BOOT_LINHA_FALHAS += 1


def _spawn_default(cfg, borda_s, *, run=subprocess.run, reconcile=False):
    """Spawn bloqueante do episodio com log DURAVEL append-only
    (stdout/stderr redigidos em episodios/ep-<borda>-a<n>.*; excecao
    vira arquivo com classe + traceback)."""
    ep_dir = Path(cfg.work_root) / 'episodios'
    ep_dir.mkdir(parents=True, exist_ok=True)
    n = 1
    while (ep_dir / ('ep-%d-a%d.stdout.txt' % (borda_s, n))).exists():
        n += 1
    base = ep_dir / ('ep-%d-a%d' % (borda_s, n))
    # Driver 05:18 (E): run_id UNICO por episodio - o motivo de crash so
    # vale se for DESTE episodio (nunca erro antigo do cycle-log).
    run_id = 'ep-%d-a%d-l%d' % (borda_s, n, os.getpid())
    env = dict(os.environ)
    env.update(_PERFIL_ENV_FIXA)
    for _k, _v in _PERFIL_ENV_POOL_LLM.items():
        env.setdefault(_k, _v)
    # Frente 1 (fallback free no caminho vivo): o pool define os
    # usernames de gemini/openrouter/groq, mas o da nvidia caia no
    # --llm-username do bootstrap, que pode ser QUALQUER label vivo
    # do pool (ex.: so a chave gemini configurada). Com label do pool
    # diferente de nvidia-1, a rota nvidia usaria a chave errada;
    # fixa o username dela. Label customizado fora do pool segue
    # valendo como username da nvidia (legado).
    if getattr(cfg, 'llm_username', '') in (
            'gemini-1', 'gemini-2', 'openrouter-1', 'groq-1'):
        env.setdefault('AI_LLM_USERNAMES', 'nvidia-1')
    _qwen_no_groq_se_cadeia(env)
    # decisão registrada: o soak lancado sem news_db/news_status deixava o
    # runner sem injecao de noticias (Fumi 'missing'). Sem caminho em
    # cfg, usa o MESMO layout do servico irmao (--root work_root/
    # news-runtime: news/news.sqlite e news/news_runtime_status.json).
    _news_db, _news_status = _news_caminhos(cfg)
    env['ODT_FOREX_NEWS_DB'] = _news_db
    env['ODT_FOREX_NEWS_STATUS'] = _news_status
    _alerta_news = guarda_news_db(env)
    if _alerta_news:
        import logging
        logging.getLogger('launcher').error(_alerta_news)
        try:
            with open(str(base) + '.alerta-news.txt', 'a',
                      encoding='utf-8') as _fh:
                _fh.write(_alerta_news + '\n')
        except OSError:
            pass
    # JSON do FXNewsBias gravado pelo servico irmao na pasta do status
    # (arquivo ausente = contexto None, fail-closed).
    env['ODT_FXNEWSBIAS_JSON'] = str(Path(_news_status).parent
                                     / 'fxnewsbias.json')
    # Lote 2b: o runner le gdelt_doc_articles do MESMO banco que o servico grava.
    env['ODT_GDELT_DOC_DB'] = str(Path(_news_status).parent / 'gdelt_doc.sqlite')
    # decisão registrada (item 2): teto do fallback em E-12 so no soak (perfil
    # de producao); sem a env o runner segue com o E-8 legado.
    env['ODT_TETO_FALLBACK_E12'] = '1'
    # Issue #268 (decisão registrada 09/12): cancelamento antecipado E-20 do
    # pipeline para a reserva do FALLBACK_FORCADO (frente a), com candidato
    # pronto. Precedencia sobre o teto E-12/E-8, que segue como rede; sem a
    # env o runner segue so com o cancelamento legado.
    env['ODT_FALLBACK_ANTECIPADO_E20'] = '1'
    env['ODT_SONDA_PAYOUT_ROD'] = '1'
    # decisão registrada (P0+P1'): sonda CALL+PUT, payout = minimo, log completo.
    env['ODT_PAYOUT_DIRECAO'] = '1'
    env['ODT_SONDA_PAUSA_CURTA'] = '1'
    env['ODT_SONDA_GUARDA_SESSAO'] = '1'
    env['ODT_SONDA_SESSAO_PROPRIA'] = '1'
    env['ODT_PAR_TROCA_EXCLUI_OCUPADOS'] = '1'
    env['ODT_QUORUM_5DE8'] = '1'
    env['ODT_CANDLE_REVISAO_SEM_STOP'] = '1'
    env['ODT_SINTESE_RAPIDA_PRIMEIRO'] = '1'
    env['ODT_SINTESE_TIMEOUT_ROTA_S'] = '8'
    env['ODT_DEBATE_GROQ_PRIMEIRO'] = '1'
    # Ciclo 40s: analyst_news na cadeia free rapida ja existente
    # (gpt-oss-20b -> 120b -> flash-lite -> lightning, nvidia fora:
    # ReadTimeout cronico provado); chaves existentes, nada novo.
    env['ODT_NEWS_CADEIA'] = '1'
    env['ODT_PARCIAL_PRIMEIRA_MERCADO_ABERTO'] = '1'
    env['ODT_RUN_ID'] = run_id
    if getattr(cfg, 'corte_epoch', None) is not None:
        env['ODT_CORTE_DISPATCH_EPOCH'] = str(int(cfg.corte_epoch))
    else:
        env.pop('ODT_CORTE_DISPATCH_EPOCH', None)
    try:
        # Driver 05:13 (revisao 9d, ponto A): stdout/stderr DIRETO para
        # arquivo append - duravel DURANTE o episodio (sobrevive a queda
        # do launcher); redacao POSTERIOR em disco ao fim do processo.
        with open(str(base) + '.stdout.txt', 'ab') as fo, \
             open(str(base) + '.stderr.txt', 'ab') as fe:
            _argv = argv_runner(cfg)
            if reconcile:
                # v22x37zz28s: so settlement, sem analise nem ordem.
                _argv = _argv + ['--reconcile-only']
            _emite_linha_runner_efetivo(env, _argv)
            proc = run(_argv, cwd=cfg.runner_root,
                       stdout=fo, stderr=fe, env=env,
                       **_hidden_spawn_kwargs())
        for suf in ('.stdout.txt', '.stderr.txt'):
            arq = Path(str(base) + suf)
            try:
                arq.write_text(
                    _redige(arq.read_text(encoding='utf-8',
                                          errors='replace'), cfg),
                    encoding='utf-8')
            except OSError:
                pass
        try:
            proc.odt_run_id = run_id
        except (AttributeError, TypeError):
            pass
        return proc
    except Exception as exc:
        # NUNCA str(exc) crua de fonte externa: classe + traceback
        # (mesmo padrao _diag_exc do runner).
        with open(str(base) + '.stderr.txt', 'a', encoding='utf-8') as f:
            # Driver 05:18 (F): traceback REDIGIDO - a excecao de spawn
            # pode carregar o argv (com o pin) no texto.
            f.write(_redige('spawn_excecao: %s\n' % type(exc).__name__,
                            cfg))
            f.write(_redige(''.join(traceback.format_exception(exc)),
                            cfg))
        return type('SpawnFalho', (), {'returncode': None,
                                       'stdout': '', 'stderr': ''})()


_ESTADOS_INTENT_TERMINAIS = ('settled', 'resolved_no_buy', 'no_signal')
_STATUS_ORDER_TERMINAIS = ('won', 'lost', 'sold')


def _audit_episodio_limpo(db_path, *, exige_db=False):
    """Driver 05:31 (9d3 ponto 3): audit por ALLOWLIST - so estados
    TERMINAIS conhecidos contam como limpo (intents:
    settled/resolved_no_buy/no_signal; orders: won/lost/sold);
    QUALQUER outro estado (uncertain, intent, bought, desconhecido
    futuro) = NAO limpo. Ordens fora de estado terminal tambem
    bloqueiam. exige_db=True (prova terminal de rc 0/8): DB ausente
    ou sem as tabelas = NAO limpo (HALT). exige_db=False (boot,
    pre-episodio): ausente = limpo. Somente leitura (uri ro); erro
    = NAO limpo.
    issue 70 fatia 2b (criterio do dono): 'unknown'/'uncertain' NAO
    sujam mais o audit - sao os marcadores PERSISTENTES do bloqueio
    por par (recibo perdido sem achado; so saem por reconciliacao
    provada, nunca por tempo). Um unknown NOVO nunca escapa: e pego
    pelo rc 3 do proprio episodio e pela prova_terminal (intents do
    episodio fora de estado terminal = HALT). bought_unrecorded SEGUE
    sujando (dinheiro possivel = HALT)."""
    import contextlib
    import sqlite3
    if not db_path:
        return not exige_db
    p = Path(db_path)
    if not p.exists():
        return not exige_db
    try:
        with contextlib.closing(sqlite3.connect(
                'file:%s?mode=ro' % p, uri=True)) as c:
            tabelas = {r[0] for r in c.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            if 'order_intents' not in tabelas:
                return not exige_db
            marks = ','.join('?' * len(_ESTADOS_INTENT_TERMINAIS))
            n = c.execute(
                'SELECT count(*) FROM order_intents WHERE state NOT IN (%s)'
                " AND state NOT IN ('unknown','uncertain')"
                % marks, _ESTADOS_INTENT_TERMINAIS).fetchone()[0]
            if n:
                return False
            if 'orders' not in tabelas:
                return not exige_db
            marks2 = ','.join('?' * len(_STATUS_ORDER_TERMINAIS))
            n2 = c.execute(
                'SELECT count(*) FROM orders WHERE status NOT IN (%s)'
                % marks2, _STATUS_ORDER_TERMINAIS).fetchone()[0]
        return n2 == 0
    except Exception:
        return False


def _status_final_episodio(cfg, run_id=None):
    """Driver 05:54 (9d4): o status terminal do episodio e a ULTIMA
    linha JSON com chave 'status' do arquivo EXATO do episodio
    (episodios/<base do run_id>.stdout.txt - o run_id
    'ep-<borda>-a<n>-l<pid>' amarra o arquivo). Arquivo ausente,
    run_id invalido ou nenhuma linha de status = None (fail-closed:
    HALT). NUNCA le status de outro episodio."""
    if not run_id or not run_id.startswith('ep-') or '-l' not in run_id:
        return None
    base = run_id.rsplit('-l', 1)[0]
    arq = Path(cfg.work_root) / 'episodios' / (base + '.stdout.txt')
    try:
        texto = arq.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return None
    status = None
    for ln in texto.splitlines():
        ln = ln.strip()
        if not ln.startswith('{'):
            continue
        try:
            rec = json.loads(ln)
        except ValueError:
            continue
        if type(rec) is dict and type(rec.get('status')) is str:
            status = rec['status']
    return status


def _prova_terminal_db(db_path, *, rc, desde_s):
    """Driver 05:54 (9d4) + 06:01 (9d5, kernel Forex REAL): prova
    terminal DO EPISODIO no DB (linhas criadas desde o spawn).
    rc0 (settled): >=1 intent 'settled' DO EPISODIO com contract_id
    VINCULADO a linha da forex_demo_terminal_outbox (mesmo
    intent_key + contract_id - o kernel Forex NAO cria linha em
    orders: record_buy_receipt marca o intent bought_unrecorded com
    contract_id e apply_demo_profit_table marca settled + outbox);
    INTEGRIDADE: NENHUM intent do episodio fora de estado terminal
    (intent/unknown/bought_unrecorded/bought/futuro desconhecido);
    ordens do episodio (QUANDO existirem - a tabela pode ficar
    vazia no caminho Forex) TODAS terminais. rc8
    (no_signal_documented): NENHUMA ordem do episodio E NENHUM
    intent do episodio fora de estado terminal. DB ou tabela
    necessaria ausente, ou erro de leitura = False (fail-closed;
    NADA fabricado)."""
    import contextlib
    import sqlite3
    try:
        if not db_path:
            return False
        p = Path(db_path)
        if not p.exists():
            return False
        desde_i = int(desde_s)
        desde_ms = desde_i * 1000
        with contextlib.closing(sqlite3.connect(
                'file:%s?mode=ro' % p, uri=True)) as c:
            tabelas = {r[0] for r in c.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            if 'order_intents' not in tabelas:
                return False
            marks = ','.join('?' * len(_ESTADOS_INTENT_TERMINAIS))
            n_abertos = c.execute(
                'SELECT count(*) FROM order_intents WHERE created_ms >= ?'
                ' AND state NOT IN (%s)' % marks,
                (desde_ms,) + _ESTADOS_INTENT_TERMINAIS).fetchone()[0]
            if n_abertos:
                return False
            if 'orders' in tabelas:
                n_ord = c.execute(
                    'SELECT count(*) FROM orders WHERE epoch_open >= ?',
                    (desde_i,)).fetchone()[0]
                marks2 = ','.join('?' * len(_STATUS_ORDER_TERMINAIS))
                n_ord_term = c.execute(
                    'SELECT count(*) FROM orders WHERE epoch_open >= ?'
                    ' AND status IN (%s)' % marks2,
                    (desde_i,) + _STATUS_ORDER_TERMINAIS).fetchone()[0]
                if n_ord_term != n_ord:
                    return False
            else:
                n_ord = 0
            if rc == 8:
                return n_ord == 0
            if 'forex_demo_terminal_outbox' not in tabelas:
                return False
            rows = c.execute(
                "SELECT idempotency_key, contract_id FROM order_intents"
                " WHERE created_ms >= ? AND state = 'settled'",
                (desde_ms,)).fetchall()
            if not rows:
                return False
            for key, cid in rows:
                if cid is None:
                    return False
                vinc = c.execute(
                    'SELECT count(*) FROM forex_demo_terminal_outbox'
                    ' WHERE intent_key = ? AND contract_id = ?',
                    (key, cid)).fetchone()[0]
                if not vinc:
                    return False
        return True
    except Exception:
        return False


_DURACAO_CONTRATO_S = 900
_ESPERA_EXTRA_S = 300
_ANOMALIA_ARQ = 'ANOMALIA_ESPERA_CONTRATO.json'


def resolve_corte(inicio_s, janela_min, deadline_abs):
    """Corte da variante em epoch (ou None). deadline_abs = ISO com fuso
    OBRIGATORIO (sem fuso = ValueError, fail-closed). janela 1..1440."""
    from datetime import datetime
    cand = []
    if janela_min is not None:
        if type(janela_min) is not int or not 1 <= janela_min <= 1440:
            raise ValueError('janela_variante_invalida')
        cand.append(inicio_s + janela_min * 60)
    if deadline_abs is not None:
        if type(deadline_abs) is float:
            cand.append(deadline_abs)
        else:
            dt = datetime.fromisoformat(deadline_abs)
            if dt.tzinfo is None:
                raise ValueError('deadline_abs_sem_fuso')
            cand.append(dt.timestamp())
    return min(cand) if cand else None


_FOLGA_BOOTSTRAP_S = 120


def max_minutes_do_episodio(cfg, corte_s, agora_s):
    """Com corte, o --max-minutes do episodio nunca passa do corte: o
    loop do runner nao abre janela de entrada depois do deadline.
    Arredonda para BAIXO e desconta folga de bootstrap (o deadline do
    runner nasce depois do bootstrap; folga e premissa, nao medida).
    Devolve None se nao cabe 1 minuto: o chamador NAO spawna."""
    if corte_s is None:
        return cfg.max_minutes
    mm = int((corte_s - agora_s - _FOLGA_BOOTSTRAP_S) // 60)
    if mm < 1:
        return None
    return min(cfg.max_minutes, mm)


def prazos_posicoes_abertas(db_path, desde_s):
    """Prazo (epoch) de cada contrato aberto DESTE episodio: criacao do
    intent + 900 s + 300 s. Leitura somente-leitura; qualquer falha =
    lista vazia (o limite global do corte segue valendo)."""
    import contextlib
    import sqlite3
    try:
        with contextlib.closing(sqlite3.connect(
                Path(db_path).resolve().as_uri() + '?mode=ro',
                uri=True, timeout=1.0)) as c:
            rows = c.execute(
                "SELECT created_ms FROM order_intents"
                " WHERE state='bought_unrecorded'"
                " AND contract_id IS NOT NULL"
                " AND created_ms >= ?", (int(desde_s) * 1000,)).fetchall()
        return [r[0] / 1000.0 + _DURACAO_CONTRATO_S + _ESPERA_EXTRA_S
                for r in rows]
    except Exception:
        return []


_PASSO_VIGIA_S = 5.0


def _vigia_espera(cfg, limite_s, agora, *, passo_s=None, posicoes=None):
    """Vigia o contrato aberto depois do corte: passou do limite global
    (corte + 900 + 300) OU do prazo de alguma posicao aberta
    (abertura + 900 + 300, lida do DB por posicoes()) com o episodio
    ainda vivo = ANOMALIA registrada e arquivo visivel. Nao mata nada.
    Devolve (fim, disparou): o chamador seta fim ao fim do spawn e le
    disparou para saber se houve anomalia."""
    import threading
    fim = threading.Event()
    disparou = threading.Event()
    if passo_s is None:
        passo_s = _PASSO_VIGIA_S

    def _roda():
        while not fim.is_set():
            resta = limite_s - agora()
            vencida = False
            if posicoes is not None:
                try:
                    vencida = any(d <= agora() for d in posicoes())
                except Exception:
                    vencida = False
            if resta <= 0 or vencida:
                disparou.set()
                try:
                    _registra(cfg, {'evento': 'anomalia_espera_contrato',
                                    'limite_epoch': int(limite_s),
                                    'por_posicao': bool(vencida)})
                    (Path(cfg.work_root) / _ANOMALIA_ARQ).write_text(
                        json.dumps({'anomalia': 'espera_contrato',
                                    'limite_epoch': int(limite_s),
                                    'por_posicao': bool(vencida)}),
                        encoding='utf-8')
                except OSError:
                    pass
                return
            fim.wait(min(passo_s, max(0.001, resta)))
    threading.Thread(target=_roda, daemon=True).start()
    return fim, disparou


def perfil_feed(cfg):
    """Caminho de feed ativo no argv do episodio (sem segredo)."""
    av = argv_runner(cfg)
    mod = None
    if '--llm-model' in av:
        i = av.index('--llm-model')
        mod = av[i + 1] if i + 1 < len(av) else None
    return {'feed_fallback_par': '--feed-fallback-par' in av,
            'universo_forex_25': '--universo-forex-25' in av,
            'llm_model_arg': mod}


def _simbolo_do_scope(scope):
    # Simbolo de um escopo 'conta:<classe>:<simbolo>'; None se a forma
    # nao e reconhecida (fail-closed: o chamador NAO bloqueia nada e
    # mantem o HALT - nunca exclui nem libera por engano).
    if type(scope) is not str:
        return None
    for sep in (':forex:', ':synthetic_index:'):
        head, found, tail = scope.partition(sep)
        if found and head and tail:
            return tail
    return None


def _pares_bloqueados_manual_review(db_path):
    """issue 70 fatia 2b (criterio do dono): (pares, tem_bought_unrecorded,
    erro) somente-leitura.
    pares = simbolos com intent pendente 'unknown'/'uncertain' - o
    bloqueio por par PERSISTENTE (recibo perdido sem achado). O
    desbloqueio e SO por reconciliacao provada (o intent sai desse
    estado), NUNCA por tempo. bought_unrecorded (qualquer um) = dinheiro
    possivel: NAO e par bloqueado, e HALT (o chamador mantem o caminho
    de hoje). DB/tabela ausente = sem bloqueados (primeiro boot); escopo
    ilegivel ou falha de leitura = erro (fail-closed: o chamador NAO
    spawna e NAO libera o rc 3)."""
    import contextlib
    import sqlite3
    vazio = (frozenset(), False, False)
    if not db_path:
        return vazio
    p = Path(db_path)
    if not p.exists():
        return vazio
    try:
        with contextlib.closing(sqlite3.connect(
                'file:%s?mode=ro' % p, uri=True)) as c:
            tabelas = {r[0] for r in c.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            if 'order_intents' not in tabelas:
                return vazio
            tem_bu = c.execute(
                "SELECT count(*) FROM order_intents"
                " WHERE state='bought_unrecorded'").fetchone()[0] > 0
            pares = set()
            for (scope,) in c.execute(
                    "SELECT DISTINCT scope FROM order_intents"
                    " WHERE state IN ('unknown','uncertain')"):
                sym = _simbolo_do_scope(scope)
                if sym is None:
                    return (frozenset(), False, True)
                pares.add(sym)
        return (frozenset(pares), tem_bu, False)
    except Exception:
        return (frozenset(), False, True)


def _registra(cfg, evento):
    """Trilha de auditoria append-only (nunca regravada)."""
    alvo = Path(cfg.work_root) / 'launcher-continuo.jsonl'
    from engine.ops.jsonl_seguro import append_linha
    append_linha(alvo, evento)


_CICLO_HORA_LOCAL = (2, 30)
_CICLO_INTERVALO_S = 10.0
_CICLO_RETRY_BASE_S = 60.0
_CICLO_RETRY_MAX_S = 900.0
_CICLO_STATUS_ERRO = frozenset({'erro_casos', 'erro_estado'})
_CICLO_ADIADO_LOGADO = set()
_CICLO_ADIADO_LOCK = threading.Lock()


def _agora_local_ciclo(agora_s):
    from datetime import datetime, timedelta, timezone
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo('America/Sao_Paulo')
    except Exception:
        tz = timezone(timedelta(hours=-3))
    return datetime.fromtimestamp(agora_s, tz)


def _data_local_ciclo(agora_s):
    """Data local do ciclo noturno (issue 342), sem importar o motor."""
    return _agora_local_ciclo(agora_s).date().isoformat()


def _ciclo_vencido(agora_s):
    """(data local, ja passou da hora do ciclo) da issue 342."""
    local = _agora_local_ciclo(agora_s)
    return (local.date().isoformat(),
            (local.hour, local.minute) >= _CICLO_HORA_LOCAL)


def _ciclo_ultima_data(work):
    """Data da ultima execucao gravada no estado (issue 342), lida sem
    importar o motor; estado ausente/ilegivel = None."""
    try:
        estado = json.loads(
            (Path(work) / 'cerebro_estado.json').read_text(
                encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if type(estado) is not dict:
        return None
    valor = estado.get('ultima_execucao_data')
    return valor if type(valor) is str else None


def _registra_ciclo_adiado(cfg, data_local, motivo):
    """Motivo do None com o ciclo vencido (issue 342), uma vez por
    data/motivo neste processo: a checagem periodica nao inunda a
    trilha, mas o adiamento nunca fica invisivel."""
    chave = (str(cfg.work_root), data_local, motivo)
    with _CICLO_ADIADO_LOCK:
        if chave in _CICLO_ADIADO_LOGADO:
            return
        _CICLO_ADIADO_LOGADO.add(chave)
    try:
        _registra(cfg, {'evento': 'ciclo_noturno_adiado',
                        'motivo': motivo, 'data_local': data_local})
    except OSError as exc:
        with _CICLO_ADIADO_LOCK:
            _CICLO_ADIADO_LOGADO.discard(chave)
        print('ciclo_noturno_adiado nao registrado: %s motivo=%s'
              % (type(exc).__name__, motivo), file=sys.stderr)


def _ciclo_noturno_default(cfg, agora_s):
    """Ciclo noturno completo (issue 342) quando vencido na data local.

    Ligado de fabrica: so o opt-out explicito ODT_CICLO_NOTURNO=0 no
    processo do launcher desliga. Antes da hora, ou ja executado na
    data, devolve None sem registrar. Vencido mas bloqueado (opt-out,
    sem banco, sem memoria de agentes) devolve None COM o motivo
    registrado uma vez por data/motivo. Vencido e livre, roda uma vez
    (idempotente no estado) e devolve o registro auditavel.
    """
    data_local, vencido = _ciclo_vencido(agora_s)
    if not vencido:
        return None
    work = Path(cfg.work_root)
    if _ciclo_ultima_data(work) == data_local:
        return None
    if os.environ.get('ODT_CICLO_NOTURNO') == '0':
        _registra_ciclo_adiado(cfg, data_local, 'opt_out')
        return None
    if not Path(cfg.db_path).is_file():
        _registra_ciclo_adiado(cfg, data_local, 'sem_banco')
        return None
    if not (work / 'agents-memory').is_dir():
        _registra_ciclo_adiado(cfg, data_local, 'sem_memoria_agentes')
        return None
    from engine.agents.memory_runtime import (
        nightly_account_ref, nightly_due, nightly_last_run_date,
        run_nightly_cycle)
    agora_i = int(agora_s)
    if not nightly_due(agora_i, nightly_last_run_date(work)):
        return None
    return run_nightly_cycle(
        work, cfg.db_path, environment='demo',
        account_ref=nightly_account_ref(cfg.pin), now_epoch=agora_i)


class _AgendaCicloNoturno:
    """Timer do ciclo noturno no processo pai (issue 342).

    A checagem so no topo do loop perdia a hora quando um episodio
    atravessava o horario ou quando um loop de pausa nao voltava ao
    topo. Esta agenda checa periodicamente numa thread propria, sem
    interromper episodio nem pausa: idempotente por data local (uma
    execucao em andamento ou concluida por data; o estado duravel do
    ciclo cobre reinicio do processo), None reavalia na proxima
    checagem e erro (excecao ou status de erro do registro) agenda
    retry com backoff no mesmo dia em vez de suprimir a data.
    """

    def __init__(self, cfg, ciclo, agora,
                 intervalo_s=_CICLO_INTERVALO_S):
        self._cfg = cfg
        self._ciclo = ciclo
        self._agora = agora
        self._intervalo_s = max(0.01, float(intervalo_s))
        self._lock = threading.Lock()
        self._feitas = set()
        self._em_andamento = set()
        self._falhas = {}
        self._proxima = {}
        self._parar = threading.Event()
        self._thread = None

    def _registra_seguro(self, evento):
        try:
            _registra(self._cfg, evento)
        except OSError as exc:
            print('evento %s nao registrado: %s'
                  % (evento.get('evento'), type(exc).__name__),
                  file=sys.stderr)

    def _agenda_retry(self, data_local, agora_s, detalhe):
        with self._lock:
            self._em_andamento.discard(data_local)
            tentativas = self._falhas.get(data_local, 0) + 1
            self._falhas[data_local] = tentativas
            espera = min(
                _CICLO_RETRY_BASE_S * (2 ** (tentativas - 1)),
                _CICLO_RETRY_MAX_S)
            self._proxima[data_local] = agora_s + espera
        self._registra_seguro(dict(
            evento='ciclo_noturno_erro', data_local=data_local,
            tentativa=tentativas, retry_em_s=int(espera), **detalhe))

    def checa(self):
        """Uma checagem sincrona; devolve o registro ou None."""
        agora_s = self._agora()
        data_local = _data_local_ciclo(agora_s)
        with self._lock:
            if data_local in self._feitas \
                    or data_local in self._em_andamento \
                    or agora_s < self._proxima.get(data_local, 0.0):
                return None
            self._em_andamento.add(data_local)
        try:
            resultado = self._ciclo(self._cfg, agora_s)
        except Exception as exc:
            self._agenda_retry(data_local, agora_s,
                               {'erro': type(exc).__name__})
            return None
        if resultado is None:
            with self._lock:
                self._em_andamento.discard(data_local)
            return None
        status = (resultado.get('status')
                  if type(resultado) is dict else None)
        if status in _CICLO_STATUS_ERRO:
            self._agenda_retry(data_local, agora_s,
                               {'erro': status,
                                'motivo': resultado.get('motivo')})
            return None
        with self._lock:
            self._em_andamento.discard(data_local)
            self._feitas.add(data_local)
            self._falhas.pop(data_local, None)
            self._proxima.pop(data_local, None)
        self._registra_seguro({
            'evento': 'ciclo_noturno', 'data_local': data_local,
            'status': status,
            'troca': (resultado.get('troca')
                      if type(resultado) is dict else None),
            'motivo': (resultado.get('motivo')
                       if type(resultado) is dict else None)})
        return resultado

    def inicia(self):
        if self._thread is not None and self._thread.is_alive():
            return

        def _roda():
            while not self._parar.wait(self._intervalo_s):
                try:
                    self.checa()
                except Exception as exc:
                    print('checagem do ciclo noturno falhou: %s'
                          % type(exc).__name__, file=sys.stderr)

        self._thread = threading.Thread(
            target=_roda, name='ciclo-noturno', daemon=True)
        self._thread.start()

    def para(self):
        self._parar.set()
        if self._thread is not None:
            # Espera a checagem em andamento terminar para nao truncar
            # a auditoria do ciclo no encerramento (issue 342).
            self._thread.join(timeout=300)
            if self._thread.is_alive():
                print('thread do ciclo noturno ainda viva apos espera',
                      file=sys.stderr)


def _estado_path(cfg):
    return Path(cfg.work_root) / 'launcher-continuo-estado.json'


def _carrega_estado(cfg):
    """Estado duravel: ultimo_terminal = ultima borda com episodio
    TERMINAL (settled/no_signal) - nunca respawnada."""
    try:
        d = json.loads(_estado_path(cfg).read_text(encoding='utf-8'))
        if type(d) is dict and type(d.get('ultimo_terminal')) is int:
            return d
    except (OSError, ValueError):
        pass
    return {'ultimo_terminal': None}


def _grava_estado(cfg, estado):
    alvo = _estado_path(cfg)
    tmp = alvo.with_suffix('.tmp')
    tmp.write_text(json.dumps(estado, sort_keys=True), encoding='utf-8')
    os.replace(tmp, alvo)


def _rc_signed(rc):
    """v22x36f (Driver 11:47): rc unsigned do Windows (ex.: 4294967295)
    normalizado para signed (-1); demais valores passam intactos."""
    if type(rc) is not int or isinstance(rc, bool):
        return rc
    if rc >= 2 ** 31:
        return rc - 2 ** 32
    return rc


def _rc_sinal(rc_signed):
    # v22x36f: rc signed negativo (POSIX) = morto por sinal; nome do
    # sinal quando conhecido. None quando nao ha sinal.
    if type(rc_signed) is not int or isinstance(rc_signed, bool) \
            or rc_signed >= 0:
        return None
    try:
        import signal as _sig
        return _sig.Signals(-rc_signed).name
    except Exception:
        return 'SIG%d' % (-rc_signed)


def _faulthandler_tail(cfg, desde_s, limite=800):
    """v22x36f: tail do crash-faulthandler.log do work_root SE fresco
    (mtime >= spawn do episodio) - a pilha Python de um crash duro
    (RC -1/4294967295 sem traceback, anomalia do Driver 11:47)."""
    try:
        p = Path(cfg.work_root) / 'crash-faulthandler.log'
        if not p.exists() or p.stat().st_mtime < desde_s:
            return None
        txt = p.read_text(encoding='utf-8', errors='replace')
        return txt[-limite:]
    except Exception:
        return None


def _motivo_crash(cfg, run_id=None):
    """Classe + motivo do crash a partir do cycle-log do runner:
    traceback estruturado do fatal_error, ou o ultimo gate/status/diag
    registrado. Driver 05:18 (E): com run_id do episodio, SO linhas
    DESSE episodio contam - erro antigo nunca justifica relancamento.
    Nada encontrado = None (crash desconhecido NAO relanca)."""
    clog = Path(cfg.work_root) / 'cycle-log.jsonl'
    try:
        linhas = clog.read_text(encoding='utf-8').splitlines()
    except Exception:
        return None
    if run_id is not None:
        linhas = [l for l in linhas
                  if '"run_id"' in l and run_id in l]
    for linha in reversed(linhas[-50:]):
        try:
            rec = json.loads(linha)
        except (ValueError, TypeError):
            continue
        if type(rec) is not dict:
            continue
        if run_id is not None and rec.get('run_id') != run_id:
            continue
        tb = rec.get('traceback')
        if type(tb) is str and tb:
            return tb[:500]
        for chave in ('feed_diag', 'gate_reason', 'status', 'outcome'):
            v = rec.get(chave)
            if type(v) is str and v:
                return '%s=%s' % (chave, v)
            if type(v) is dict and v:
                return '%s=%s' % (chave, json.dumps(v, sort_keys=True,
                                                    allow_nan=False)[:400])
    return None


def resolve_max_minutes(cli, environ=None):
    """--max-minutes explicito manda; senao env ODT_EPISODIO_MAX_MINUTOS
    (inteiro 1..60); senao 30 (legado). Invalido = None (fail-closed)."""
    import os
    if cli is not None:
        return cli if type(cli) is int and 1 <= cli <= 60 else None
    raw = (environ if environ is not None else os.environ).get(
        'ODT_EPISODIO_MAX_MINUTOS')
    if raw is None or raw == '':
        return 30
    try:
        v = int(raw)
    except ValueError:
        return None
    return v if 1 <= v <= 60 else None


def _proxima_borda(agora_s, janela):
    return (int(agora_s // janela) + 1) * janela


def _porta_livre(porta):
    import socket
    s = socket.socket()
    try:
        s.settimeout(0.5)
        s.connect(('127.0.0.1', int(porta)))
    except OSError:
        return True
    finally:
        s.close()
    return False


def _stop_server_saude(proc, cfg, *, tentativas=50, intervalo=0.1,
                       dormir=None):
    """Bind REAL: a porta aceita conexao E o processo segue vivo."""
    import socket
    import time as _t
    dormir = dormir or _t.sleep
    for _ in range(tentativas):
        if proc.poll() is not None:
            return False
        s = socket.socket()
        try:
            s.settimeout(0.5)
            s.connect(('127.0.0.1', int(cfg.stop_port)))
            return True
        except OSError:
            dormir(intervalo)
        finally:
            s.close()
    return False


def _stop_child_args(pid):
    """Read process identity. No shell, no process enumeration output in logs."""
    import subprocess
    if os.name == 'nt':
        cmd = ('$p=Get-CimInstance Win32_Process -Filter "ProcessId=%d"; '
               'if($p){$p.CommandLine|ConvertTo-Json -Compress}' % pid)
        out = subprocess.run(
            ['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', cmd],
            capture_output=True, text=True, timeout=5, check=True,
            **_hidden_spawn_kwargs()).stdout.strip()
        if not out:
            return None
        # Parse the exact Windows argument vector, not substring matches.
        import ctypes
        argc = ctypes.c_int()
        api = ctypes.windll.shell32.CommandLineToArgvW
        local_free = ctypes.windll.kernel32.LocalFree
        prev_argtypes, prev_restype = api.argtypes, api.restype
        prev_lf_argtypes = local_free.argtypes
        api.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_int)]
        api.restype = ctypes.POINTER(ctypes.c_wchar_p)
        local_free.argtypes = [ctypes.c_void_p]
        try:
            ptr = api(json.loads(out), ctypes.byref(argc))
            if not ptr:
                return None
            try:
                return [ptr[n] for n in range(argc.value)]
            finally:
                local_free(ptr)
        finally:
            # windll e processo-global: restaura os prototipos originais
            api.argtypes = prev_argtypes
            api.restype = prev_restype
            local_free.argtypes = prev_lf_argtypes
    return Path('/proc/%d/cmdline' % pid).read_bytes().decode().rstrip('\0').split('\0')


def _stop_child_matches(args, cfg):
    if type(args) is not list or len(args) < 7:
        return False
    try:
        c = args.index('-c')
        return ("from engine.application import forex_demo_stop_server as m;"
                in args[c + 1]
                and Path(args[c + 2]).resolve() == Path(cfg.runner_root).resolve()
                and args[c + 3:] == ['--work-root', str(cfg.work_root),
                                      '--port', str(cfg.stop_port)]
                and Path(args[0]).resolve() == Path(_python_sem_console()).resolve())
    except (ValueError, IndexError, OSError):
        return False


def _stop_server_reap_proprio(cfg, *, args_reader=None, terminate=None,
                               porta_livre=None, dormir=None):
    """Only a PID with exact executable, module, root and port may be reaped.
    PID file alone is never authority. Unknown ownership stays fail-closed.
    """
    import signal
    from engine.ops.linkguard import is_link
    path = Path(cfg.work_root) / 'stop-server.pid'
    args_reader = args_reader or _stop_child_args
    terminate = terminate or (lambda pid: os.kill(pid, signal.SIGTERM))
    porta_livre = porta_livre or _porta_livre
    dormir = dormir or time.sleep
    try:
        if any(is_link(p) for p in (path, *path.parents)):
            return False
        raw = path.read_text(encoding='utf-8').strip()
        if not raw.isdigit() or len(raw) > 10:
            return False
        pid = int(raw)
        if pid <= 0 or pid == os.getpid():
            return False
        if not _stop_child_matches(args_reader(pid), cfg):
            return False
        # Recheck immediately before the signal to reduce PID reuse risk.
        if not _stop_child_matches(args_reader(pid), cfg):
            return False
        terminate(pid)
        for _ in range(30):
            if porta_livre(cfg.stop_port):
                path.unlink(missing_ok=True)
                _registra(cfg, {'evento': 'stop_server_orfao_proprio_encerrado'})
                return True
            dormir(0.1)
        return False
    except Exception as exc:
        _registra(cfg, {'evento': 'stop_server_orfao_verificacao_falhou',
                        'exception_class': type(exc).__name__})
        return False


def _stop_server_sobe(cfg, *, popen=None, porta_livre=None, saude=None, reap=None):
    """Driver 05:21 (I) + 05:31 (9d3 ponto 1): stop-server dedicado do
    PARAR TUDO (porta 8137). SOBE so com a porta LIVRE; o snippet chama
    main(sys.argv[2:]) (o runner-root NAO vaza para o argparse); saude
    = bind real + processo vivo antes de liberar o runner. Sem bind ou
    porta ocupada = (None, motivo) - o launcher faz HALT (sem PARAR
    TUDO funcional NAO sobe, decisão registrada). NUNCA toca processo
    alheio; o encerramento (so do PID proprio) fica no finally."""
    porta_livre = porta_livre or _porta_livre
    saude = saude or _stop_server_saude
    if not porta_livre(cfg.stop_port):
        reap = reap or _stop_server_reap_proprio
        if not reap(cfg) or not porta_livre(cfg.stop_port):
            return None, 'porta_ocupada'
    import subprocess as _sp
    popen = popen or _sp.Popen
    snippet = (
        'import sys;sys.path.insert(0,sys.argv[1]);'
        'from engine.application import forex_demo_stop_server as m;'
        'm.main(sys.argv[2:])')
    proc = popen([_python_sem_console(), '-I', '-B', '-u', '-c', snippet,
                  str(Path(cfg.runner_root)),
                  '--work-root', str(cfg.work_root),
                  '--port', str(cfg.stop_port)],
                 cwd=str(cfg.runner_root), **_hidden_spawn_kwargs())
    if not saude(proc, cfg):
        try:
            proc.terminate()  # SOMENTE o PID que EU criei
        except Exception:
            pass
        return None, 'sem_bind'
    try:
        (Path(cfg.work_root) / 'stop-server.pid').write_text(
            str(proc.pid), encoding='utf-8')
    except OSError:
        pass
    return proc, None


def _lock_exclusivo(cfg):
    """Driver 05:18 (G): UM launcher por work_root. Lock exclusivo
    nao-bloqueante em arquivo proprio (NUNCA sentinela); se outro
    launcher segura, devolve None (fail-closed). O handle fica aberto
    ate o processo morrer (o SO solta)."""
    arq = Path(cfg.work_root) / 'launcher-continuo.lock'
    try:
        fd = open(str(arq), 'a+b')
    except OSError:
        return None
    try:
        try:
            import fcntl
            fcntl.flock(fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except ImportError:
            import msvcrt
            fd.seek(0)
            msvcrt.locking(fd.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        fd.close()
        return None
    return fd


_LOCK_VIVO = []  # mantem o handle fora do alcance do GC


_STATE_JSON_INTERVALO_S = 5.0


_STATE_CANDLES_MAX = 60


def _dia0_brasilia(agora_s):
    """v22x35.1 (decisão registrada): epoch da ultima virada 00:00
    America/Sao_Paulo. O Placar do Dia (e todo o bloco stats_dia, que
    usa a mesma borda) vira na meia-noite de BRASILIA, nao na virada
    UTC (21:00 BRT). zoneinfo + pacote tzdata (Windows nao tem base
    de fusos do sistema)."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    sp = ZoneInfo('America/Sao_Paulo')
    local = datetime.fromtimestamp(agora_s, tz=timezone.utc).astimezone(sp)
    return int(local.replace(hour=0, minute=0, second=0,
                             microsecond=0).timestamp())


def _le_candles_dia(cfg, *, agora=time.time):
    """v22x26 (decisão registrada item 2): candles M15 REAIS e stats do
    dia do DB do runner, SEMPRE read-only. Falha/ausencia = None (o
    relay e a UI rotulam 'sem dado', NUNCA inventam). Limite diario e
    parada automatica NAO constam do DB do runner: ficam None ate
    existir fonte real."""
    import sqlite3
    from urllib.parse import quote
    db = Path(cfg.db_path).absolute()
    if not db.is_file() or is_link(db):
        return None, None
    try:
        with closing(sqlite3.connect('file:' + quote(str(db), safe='/') + '?mode=ro',
                             uri=True, timeout=0.5)) as conn:
            conn.execute('PRAGMA query_only=ON')
            candles = {}
            # O painel segue o par dos agentes (seletor dos 25 pares);
            # publicar so cfg.symbols (default um par) deixava o
            # grafico em preparacao sempre que o par exibido era
            # outro. Publica o universo forex inteiro do DB.
            from engine.data.forex_universe_20261112 import (
                FOREX_UNIVERSE_20261112)
            for symbol in sorted(set(cfg.symbols)
                                 | set(FOREX_UNIVERSE_20261112)):
                rows = conn.execute(
                    'SELECT epoch,open,high,low,close FROM candles'
                    ' WHERE symbol=? AND granularity_s=900'
                    ' ORDER BY epoch DESC LIMIT ?',
                    (symbol, _STATE_CANDLES_MAX)).fetchall()
                serie = [
                    [int(e), float(o), float(h), float(l), float(c)]
                    for e, o, h, l, c in reversed(rows)]
                # bug 10: so o ultimo trecho CONTIGUO M15 (diff==900).
                # Gap de horas/dias (motor parado, fim de semana) nao
                # pode misturar velas velhas com as novas como se a
                # serie fosse continua no grafico (espaco por indice).
                inicio = len(serie)
                while inicio > 1 and serie[inicio - 1][0] \
                        - serie[inicio - 2][0] == 900:
                    inicio -= 1
                candles[str(symbol)] = serie[inicio - 1:] if serie else []
            agora_s = int(agora())
            # v22x35.1 (decisão registrada): a borda do dia e a meia-noite de
            # Brasilia, NAO o piso UTC (agora_s % 86400).
            dia0 = _dia0_brasilia(agora_s)
            lucro = 0.0
            n = 0
            wins_d = 0
            losses_d = 0
            for (sp,) in conn.execute(
                    "SELECT settle_profit FROM order_intents"
                    " WHERE state='settled' AND settle_epoch >= ?",
                    (dia0,)):
                try:
                    v = float(sp)
                except (TypeError, ValueError):
                    continue
                lucro += v
                n += 1
                # v22x36b (decisão registrada): placar WIN/LOSS do dia
                if v > 0:
                    wins_d += 1
                elif v < 0:
                    losses_d += 1
            # v22x36b (decisão registrada): total historico p/ acerto %
            wins_t = 0
            losses_t = 0
            for (sp,) in conn.execute(
                    "SELECT settle_profit FROM order_intents"
                    " WHERE state='settled'"):
                try:
                    v = float(sp)
                except (TypeError, ValueError):
                    continue
                if v > 0:
                    wins_t += 1
                elif v < 0:
                    losses_t += 1
            stats = {'resultado_dia': round(lucro, 2), 'trades_dia': n,
                     'limite_diario': None, 'parada_automatica': None,
                     'wins_dia': wins_d, 'losses_dia': losses_d,
                     'wins_total': wins_t, 'losses_total': losses_t}
            return candles, stats
    except (sqlite3.Error, OSError, ValueError):
        return None, None


def _db_real_cfg(cfg):
    """v22x37zj: sqlite da conta REAL = irmao <stem>-real<sufixo> do db."""
    p = Path(cfg.db_path)
    return p.with_name(p.stem + '-real' + p.suffix)


def _le_stats_real(cfg, *, agora=time.time):
    """v22x37zj (decisão registrada): stats do dia da conta REAL, do sqlite
    -real, SEMPRE read-only e SEPARADO do DEMO. Ausente/falha = None."""
    import sqlite3
    from urllib.parse import quote
    db = _db_real_cfg(cfg).absolute()
    if not db.is_file() or is_link(db):
        return None
    try:
        with closing(sqlite3.connect('file:' + quote(str(db), safe='/') + '?mode=ro',
                             uri=True, timeout=0.5)) as conn:
            conn.execute('PRAGMA query_only=ON')
            dia0 = _dia0_brasilia(int(agora()))
            lucro = 0.0
            n = wins_d = losses_d = wins_t = losses_t = 0
            for sp, ep in conn.execute(
                    "SELECT settle_profit, settle_epoch FROM order_intents"
                    " WHERE state='settled'"):
                try:
                    v = float(sp)
                except (TypeError, ValueError):
                    continue
                if v > 0:
                    wins_t += 1
                elif v < 0:
                    losses_t += 1
                if type(ep) in (int, float) and ep >= dia0:
                    lucro += v
                    n += 1
                    if v > 0:
                        wins_d += 1
                    elif v < 0:
                        losses_d += 1
            return {'resultado_dia': round(lucro, 2), 'trades_dia': n,
                    'limite_diario': None, 'parada_automatica': None,
                    'wins_dia': wins_d, 'losses_dia': losses_d,
                    'wins_total': wins_t, 'losses_total': losses_t}
    except (sqlite3.Error, OSError, ValueError):
        return None


_FALHAS_SALDO_ULT = {'n': 0}


def _montar_state_payload(cfg, *, agora=time.time):
    """v22x24 (decisão registrada): o LAUNCHER publica o estado
    observavel do continuo (runner INTOCADO). contrato_aberto sai do
    ledger em leitura + recibo REAL do buy (helper do relay); ausencia
    = None, NUNCA inventado. ts_epoch fresco = processo vivo; o relay
    trata arquivo ausente/velho como sem_dado. v22x26: candles M15 e
    stats do dia (mesma leitura ro)."""
    from engine.application.forex_demo_relay import (_contrato_aberto,
                                                     _contratos_abertos,
                                                     _ultimo_buy)
    try:
        aberto = _contrato_aberto(cfg.work_root, db_path=cfg.db_path)
    except Exception:
        aberto = None
    # v22x36zj (decisão registrada): perfil DEMO 96/dia tem ate 2 contratos
    # abertos; campo ADITIVO lista os 2 (contrato_aberto segue como
    # esta, schema_version inalterado).
    try:
        abertos = _contratos_abertos(cfg.work_root, db_path=cfg.db_path)
    except Exception:
        abertos = []
    candles, stats = _le_candles_dia(cfg, agora=agora)
    stats_real = _le_stats_real(cfg, agora=agora)
    try:
        aberto_real = _contrato_aberto(
            cfg.work_root, db_path=_db_real_cfg(cfg), filtrar_conta=False)
    except Exception:
        aberto_real = None
    # v22x29 (decisão registrada): saldo DEMO = balance_after do recibo do
    # ultimo BUY (fonte real); sem recibo = None (UI rotula sem dado).
    # v22x35.1 (Driver 21:48): + sell_price dos settles POSTERIORES ao
    # ultimo buy (creditados na conta mas ausentes do recibo); sem isso
    # o painel ficava no saldo pos-BUY ate a proxima compra.
    saldo = None
    compra_ts = None
    credito_ts = None
    try:
        ultimo = _ultimo_buy(cfg.work_root) or {}
        v = ultimo.get('balance_after')
        if type(v) in (int, float) and not isinstance(v, bool):
            compra_ts = ultimo.get('purchase_time')
            creditos, credito_ts = _creditos_pos_ultimo_buy(cfg, compra_ts)
            saldo = round(float(v) + creditos, 2)
    except Exception:
        saldo = None
    saldo_ts = None
    if os.environ.get('ODT_SALDO_ULTIMO') == '1':
        # pacote 7: ultimo saldo conhecido (saldo.json) com horario; so
        # exibicao. Bug 16: a precedencia e a MESMA do relay - saldo.json
        # anterior ao ultimo buy NAO sobrescreve o saldo calculado do
        # recibo + creditos pos-buy (antes sobrescrevia sempre, e o
        # painel local divergia do relay e pulava sem trade no dia).
        try:
            from engine.ops.saldo_json import ultimo_saldo
            _u = ultimo_saldo(cfg.work_root)
            _base_ts = max([x for x in (compra_ts, credito_ts)
                            if type(x) is int], default=None)
            if _u is not None and (saldo is None or _base_ts is None
                                   or int(_u[1]) >= _base_ts):
                saldo, saldo_ts = round(_u[0], 2), int(_u[1])
        except Exception:
            _FALHAS_SALDO_ULT['n'] += 1
    # v22x36d (decisão registrada): pausa NORMAL (botao PAUSAR do painel,
    # arquivo PAUSA_NORMAL) aparece no state.json como 'pausado';
    # removido (RETOMAR), volta a 'operando'. STOP_DONO segue via
    # sentinela sagrada, intocado.
    pausado = (Path(cfg.work_root) / 'PAUSA_NORMAL').exists()
    # rede (follow-up da #295, spec no corpo dela): estado de rede do
    # continuo (backoff da #214) copiado do launcher-continuo-estado.json
    # (escrita atomica do _grava_estado; leitura ro = thread-safe, sem
    # compartilhar o dict com o escritor em fundo). Ausente/invalido =
    # None, NUNCA inventado; migration do Supabase vai junto na PR.
    rede = None
    rede_desde = None
    try:
        _est = json.loads(_estado_path(cfg).read_text(encoding='utf-8'))
        if type(_est) is dict:
            if _est.get('rede') == 'sem rede, tentando de novo':
                rede = _est['rede']
            _rd = _est.get('rede_desde')
            if (type(_rd) in (int, float) and not isinstance(_rd, bool)
                    and _rd > 0):
                rede_desde = int(_rd)
    except (OSError, ValueError):
        pass
    return {'schema_version': 1, 'ts_epoch': int(agora()),
            'pid': os.getpid(),
            'status': 'pausado' if pausado else 'operando', 'conta': 'DEMO',
            'contrato_aberto': aberto, 'contratos_abertos': abertos,
            'db_path': str(cfg.db_path),
            'candles': candles, 'stats_dia': stats, 'saldo_demo': saldo,
            'saldo_demo_ts': saldo_ts,
            'stats_dia_real': stats_real,
            'contrato_aberto_real': aberto_real,
            'rede': rede, 'rede_desde': rede_desde}


def _creditos_pos_ultimo_buy(cfg, purchase_time):
    """(soma sell_price, ultimo settle_epoch) dos settles com
    settle_epoch > purchase_time do ultimo buy (outbox terminal,
    leitura ro). Sem base = (0.0, None). Bug 16: o epoch entra na
    precedencia contra o saldo.json."""
    if type(purchase_time) not in (int, float) or isinstance(
            purchase_time, bool):
        return 0.0, None
    import sqlite3 as _sq
    total = 0.0
    ultimo_epoch = None
    try:
        conn = _sq.connect('file:%s?mode=ro' % cfg.db_path, uri=True)
        try:
            rows = conn.execute(
                "SELECT t.payload, o.settle_epoch FROM order_intents o"
                " JOIN forex_demo_terminal_outbox t"
                " ON t.intent_key = o.idempotency_key"
                " WHERE o.state = 'settled' AND o.settle_epoch > ?",
                (int(purchase_time),)).fetchall()
        finally:
            conn.close()
    except Exception:
        return 0.0, None
    import json as _json
    for (payload, epoch) in rows:
        try:
            sp = _json.loads(payload)['settlement']['sell_price']
            total += float(sp)
        except Exception:
            continue
        if type(epoch) is int and (ultimo_epoch is None
                                   or epoch > ultimo_epoch):
            ultimo_epoch = epoch
    return total, ultimo_epoch


def _grava_state_json(work_root, payload):
    # Atomico (tmp + replace): o relay NUNCA le meio arquivo.
    destino = Path(work_root) / 'state.json'
    tmp = destino.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(payload, ensure_ascii=True,
                              sort_keys=True), encoding='utf-8')
    tmp.replace(destino)
    return destino


_ALERTA_QUEDA_INTERVALO_S = 900


def _alerta_queda_tick(cfg, estado, *, agora=time.time):
    """Aviso de queda (decisão registrada, so aviso, nunca trava): a cada ~15
    min recalcula o alerta do relatorio de desempenho, grava
    work/alerta-queda.json (a bandeja le) e registra o evento na trilha
    quando muda. Best effort: falha NUNCA derruba o continuo."""
    try:
        t = agora()
        if (estado.get('mono') is not None
                and t - estado['mono'] < _ALERTA_QUEDA_INTERVALO_S):
            return
        estado['mono'] = t
        from engine import reporting_desempenho as rd
        doc = rd.grava_alerta(cfg.work_root, agora=int(t))
        if doc is not None and doc['alerta'] != estado.get('ultimo'):
            estado['ultimo'] = doc['alerta']
            _registra(cfg, {'evento': 'alerta_queda',
                            'alerta': doc['alerta'],
                            'ts_epoch': int(t)})
    except Exception:
        return


def _state_writer_inicia(cfg, *, agora=time.time, dormir=time.sleep,
                         thread_factory=None):
    """v22x24: escritor em fundo do state.json. Falha NUNCA derruba o
    continuo (best effort; o relay degrada para sem_dado)."""
    import threading
    parar = {'stop': False}

    alerta = {'ultimo': None, 'mono': None}

    def _fundo():
        while not parar['stop']:
            try:
                _grava_state_json(cfg.work_root,
                                  _montar_state_payload(cfg, agora=agora))
            except Exception:
                pass
            _alerta_queda_tick(cfg, alerta, agora=agora)
            dormir(_STATE_JSON_INTERVALO_S)

    if thread_factory is None:
        thread_factory = lambda: threading.Thread(
            target=_fundo, name='odt-state-json', daemon=True)
    t = thread_factory()
    t.start()
    return parar


def classifica_pendencias(db_path):
    """Leitura (uri ro) do que o audit recusou. 'reconciliavel' SO quando
    todo intent nao terminal e bought_unrecorded COM contract_id ou
    intent orfa SEM contract_id (crash/update no meio do slot; o
    --reconcile-only decide pela leitura read-only da conta DEMO:
    liquidada vira settled, nunca existiu vira resolved_no_buy, o
    resto segue pendente e o audit pos-reconciliacao barra) e nao ha
    ordem nao terminal; qualquer outro caso = 'bloqueado' (unknown,
    uncertain, reserved, bought, erro de leitura)."""
    import contextlib
    import sqlite3
    try:
        with contextlib.closing(sqlite3.connect(
                'file:%s?mode=ro' % Path(db_path), uri=True)) as c:
            marks = ','.join('?' * len(_ESTADOS_INTENT_TERMINAIS))
            linhas = c.execute(
                'SELECT state, contract_id FROM order_intents '
                'WHERE state NOT IN (%s)' % marks,
                _ESTADOS_INTENT_TERMINAIS).fetchall()
            tabelas = {r[0] for r in c.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            n_ord = 0
            if 'orders' in tabelas:
                marks2 = ','.join('?' * len(_STATUS_ORDER_TERMINAIS))
                n_ord = c.execute(
                    'SELECT count(*) FROM orders WHERE status NOT IN (%s)'
                    % marks2, _STATUS_ORDER_TERMINAIS).fetchone()[0]
    except Exception:
        return 'bloqueado'
    if n_ord:
        return 'bloqueado'
    if not linhas:
        return 'limpo'
    if all((st == 'bought_unrecorded' and cid is not None)
           or (st == 'intent' and cid is None)
           for st, cid in linhas):
        return 'reconciliavel'
    return 'bloqueado'


def _pendentes_bought_conhecidos(db_path):
    """Bug 17: created_ms dos intents bought_unrecorded COM contrato
    quando eles sao a UNICA sujeira do audit (sem ordem aberta e sem
    outro intent nao terminal alem de unknown/uncertain). Outro caso
    = None (fail-closed: o HALT de hoje segue). Somente leitura; o
    contract_id nunca sai daqui (so a idade do intent)."""
    import contextlib
    import sqlite3
    try:
        with contextlib.closing(sqlite3.connect(
                'file:%s?mode=ro' % Path(db_path), uri=True)) as c:
            tabelas = {r[0] for r in c.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            if 'order_intents' not in tabelas:
                return None
            marks = ','.join('?' * len(_ESTADOS_INTENT_TERMINAIS))
            linhas = c.execute(
                'SELECT state, contract_id, created_ms FROM order_intents '
                'WHERE state NOT IN (%s)' % marks,
                _ESTADOS_INTENT_TERMINAIS).fetchall()
            if 'orders' in tabelas:
                marks2 = ','.join('?' * len(_STATUS_ORDER_TERMINAIS))
                if c.execute(
                        'SELECT count(*) FROM orders '
                        'WHERE status NOT IN (%s)' % marks2,
                        _STATUS_ORDER_TERMINAIS).fetchone()[0]:
                    return None
    except Exception:
        return None
    pendentes = []
    for st, cid, created_ms in linhas:
        if st != 'bought_unrecorded' or cid is None:
            return None
        pendentes.append(int(created_ms))
    return sorted(pendentes) or None


def reconcilia_no_boot(cfg, *, agora, spawn, status_final, audit_limpo,
                       classifica=None, environ=None):
    """v22x37zz28s (decisão registrada, aprovado apos medicao): opt-in
    ODT_RECONCILIA_NO_BOOT=1. Em vez do halt manual, UM spawn do runner com
    --reconcile-only (settlement read-only na Deriv, sem ordem). Exige rc 0,
    status 'reconcile_only' do arquivo do episodio e audit limpo depois.
    Devolve (ok, motivo). Sem environ explicito vale o perfil fixo do
    instalador (a flag mora nele; ler so o ambiente do processo do
    launcher deixava a reconciliacao desligada no app instalado)."""
    if environ is None:
        env = dict(os.environ)
        env.update(_PERFIL_ENV_FIXA)
    else:
        env = environ
    if env.get('ODT_RECONCILIA_NO_BOOT') != '1':
        return False, 'reconcilia_desligado'
    classifica = classifica or classifica_pendencias
    if classifica(cfg.db_path) != 'reconciliavel':
        return False, 'pendencia_nao_reconciliavel'
    _registra(cfg, {'evento': 'reconcilia_boot_inicio'})
    resultado = spawn(cfg, int(agora()), reconcile=True)
    rc = getattr(resultado, 'returncode', None)
    st = status_final(cfg, run_id=getattr(resultado, 'odt_run_id', None))
    _registra(cfg, {'evento': 'reconcilia_boot_fim', 'returncode': rc,
                    'status': st})
    if rc != 0 or st != 'reconcile_only':
        return False, 'reconcilia_falhou'
    if not audit_limpo(cfg.db_path):
        return False, 'reconcilia_audit_sujo'
    return True, None


def _migracao_halt_legado(cfg, *, agora, valida, audit_limpo, spawn,
                          status_final):
    """Migracao segura de update no boot (bugs 1 e 7): HALT legado de
    motivo migravel so e arquivado (sem apagar) com prova atual --
    evidencia DRY valida do commit atual E audit limpo, reconciliando
    antes intent orfa/bought_unrecorded pela conta DEMO quando for o
    caso. Sem prova, com parada do dono ou com motivo fora da lista,
    nada muda: o loop para na sentinela como antes. Evidencia legada
    reprovada e copiada para o arquivo de migracao (original intacto,
    gate intacto). Nunca levanta."""
    try:
        from engine.ops import migracao_update as mig
        work = Path(cfg.work_root)
        if (work / 'STOP').exists() or (work / 'STOP_DONO').exists():
            return
        halt = mig.ler_halt(work)
        if halt is None or not halt['migravel']:
            return
        status, motivos = valida(cfg)
        if status != 'dry_evidence_ok':
            copia = mig.arquivar_copia_evidencia(
                cfg.evidence_path, work, agora=int(agora()))
            _registra(cfg, {'evento': 'migracao_halt_bloqueada',
                            'motivo': halt['motivo'],
                            'causa': 'evidencia_nao_valida',
                            'evidencia_arquivada': bool(
                                copia and copia['novo'])})
            return
        provas = ['evidencia_dry_valida']
        if not audit_limpo(cfg.db_path):
            ok, _motivo = reconcilia_no_boot(
                cfg, agora=agora, spawn=spawn,
                status_final=status_final, audit_limpo=audit_limpo)
            if not ok:
                _registra(cfg, {'evento': 'migracao_halt_bloqueada',
                                'motivo': halt['motivo'],
                                'causa': 'pendencia_sem_prova_demo'})
                return
            provas.append('reconciliacao_boot_demo')
        provas.append('audit_limpo')
        arquivado = mig.arquivar_halt(
            work, motivo_esperado=halt['motivo'],
            sha256_esperado=halt['sha256'], provas=provas,
            agora=int(agora()))
        _registra(cfg, {'evento': ('migracao_halt_arquivado'
                                   if arquivado else
                                   'migracao_halt_bloqueada'),
                        'motivo': halt['motivo'],
                        'causa': None if arquivado else 'arquivar_falhou'})
    except Exception:
        # Migracao e best-effort fail-closed: o HALT fica e o loop
        # para na sentinela; nunca derruba o launcher nem opera.
        try:
            _registra(cfg, {'evento': 'migracao_halt_bloqueada',
                            'causa': 'falha_interna'})
        except Exception:
            pass


def loop_continuo(cfg, *, agora=time.time, dormir=time.sleep,
                  spawn=None, valida=None, sentinela=None,
                  git_head=None, audit_limpo=None,
                  manifesto=None, stop_server=None,
                  status_final=None, prova_terminal=None,
                  state_writer=None, ciclo_noturno=None,
                  ciclo_intervalo_s=_CICLO_INTERVALO_S):
    """Loop continuo. Desfechos: 'stop' (sentinela/stopped_by_owner),
    'gate_evidencia', 'runner_commit_diverge', 'halt' (parada
    automatica com HALT_SISTEMA gravado), 'exit_after_current'
    (v22x24: troca versionada - saiu limpo apos episodio terminal)."""
    if spawn is None:
        spawn = _spawn_default
    if valida is None:
        valida = _valida_default
    if sentinela is None:
        sentinela = sentinela_presente
    if stop_server is None:
        stop_server = _stop_server_sobe
    if status_final is None:
        status_final = _status_final_episodio
    if prova_terminal is None:
        prova_terminal = _prova_terminal_db
    if audit_limpo is None:
        audit_limpo = _audit_episodio_limpo
    if ciclo_noturno is None:
        ciclo_noturno = _ciclo_noturno_default
    # Recusa REAL por construcao (forma do loginid; a prova autenticada
    # e do runner a cada spawn).
    assert_demo_loginid(cfg.pin)
    argv_runner(cfg)  # valida stake fixo + commit ANTES de qualquer gate
    # Driver 05:18 (G): dois launchers NUNCA rodam juntos.
    lock = _lock_exclusivo(cfg)
    if lock is None:
        _registra(cfg, {'evento': 'lock_concorrente'})
        return 'lock_concorrente', []
    _LOCK_VIVO.clear()
    _LOCK_VIVO.append(lock)
    # v22x24: state.json passa a ser gravado por ESTE launcher.
    if state_writer is None:
        state_writer = _state_writer_inicia
    state_writer = state_writer(cfg)
    # Driver 05:21 (I): PARAR TUDO via stop-server dedicado (sobe so
    # com a porta livre; ocupada = segue sem servidor, sem matar
    # ninguem - a sentinela por arquivo continua valendo).
    # v22x37zc (decisão registrada): sessao nova a CADA start do launcher: REAL
    # desligado e qualquer clique anterior invalido. Falha = nao sobe.
    try:
        from engine.ops import real_config as _rc
        _rc.nova_sessao(cfg.work_root)
    except Exception:
        return _halt(cfg, 'real_sessao_indisponivel', 'falha_nova_sessao')
    stop_srv, stop_erro = stop_server(cfg)
    if stop_srv is None:
        # decisão registrada: sem PARAR TUDO funcional NAO sobe.
        return _halt(cfg, 'stop_server_indisponivel', stop_erro)
    _registra(cfg, {'evento': 'stop_server_ativo',
                    'porta': cfg.stop_port})
    # v22x36f: NewsRuntime irmao do commit ATUAL (o servico do
    # agendador apontava para review velho e estava parado - fetched_at
    # >1h derrubava o Fumi). Irmao = morre com o launcher.
    news_irmao, news_erro = _news_irmao_inicia(cfg)
    _registra(cfg, {'evento': ('news_irmao_ativo' if news_irmao
                               else 'news_irmao_indisponivel'),
                    'motivo': news_erro})
    # Ciclo noturno (issue 342): timer no processo pai checa durante o
    # episodio e nos loops de pausa, nao so no topo entre episodios.
    agenda_ciclo = _AgendaCicloNoturno(
        cfg, ciclo_noturno, agora, intervalo_s=ciclo_intervalo_s)
    try:
        agenda_ciclo.inicia()
        if not confere_runner_commit(cfg, git_head=git_head,
                                     manifesto=manifesto):
            _registra(cfg, {'evento': 'runner_commit_diverge'})
            return 'runner_commit_diverge', []
        # Migracao segura de update: arquiva HALT legado migravel so
        # com evidencia valida + audit limpo (reconciliando intent
        # orfa na DEMO antes, quando houver). Sem prova, o HALT fica
        # e o topo do loop para na sentinela, como antes.
        _migracao_halt_legado(cfg, agora=agora, valida=valida,
                              audit_limpo=audit_limpo, spawn=spawn,
                              status_final=status_final)
        estado = _carrega_estado(cfg)
        corte = resolve_corte(agora(), cfg.janela_variante_min,
                              cfg.deadline_abs_epoch)
        contagem_rc = {}
        _registra(cfg, {'evento': 'perfil_feed', 'corte_epoch': (
            int(corte) if corte is not None else None),
            **perfil_feed(cfg)})
        anomalia_espera = False
        quedas = []
        rede_falhas = 0
        rede_longa_avisada = False
        episodio = 0

        def _tenta_reconciliar_bought(episodio_, alvo_, rc_):
            # Bug 17: audit sujo SO por bought_unrecorded com contrato
            # conhecido (settle em task paralela nao aplicado no fim do
            # episodio) nao e HALT imediato: reconcilia em runtime pelo
            # caminho --reconcile-only (somente leitura na conta DEMO,
            # nenhuma ordem nova; fail-closed pra entrada nova ate o
            # audit limpar). Uma tentativa por conjunto de pendentes;
            # persistiu = False e o chamador HALTA como hoje. O motivo
            # fica registrado sem contract_id.
            pendentes = _pendentes_bought_conhecidos(cfg.db_path)
            if not pendentes:
                return False
            if estado.get('drain_bought_tentado') == pendentes:
                _registra(cfg, {
                    'evento': 'bought_unrecorded_drain_persistiu',
                    'episodio': episodio_, 'borda_alvo': alvo_,
                    'returncode': rc_, 'pendentes': len(pendentes),
                    'criados_ms': pendentes})
                return False
            estado['drain_bought_tentado'] = pendentes
            _grava_estado(cfg, estado)
            _registra(cfg, {
                'evento': 'bought_unrecorded_drain_inicio',
                'episodio': episodio_, 'borda_alvo': alvo_,
                'returncode': rc_, 'pendentes': len(pendentes),
                'criados_ms': pendentes,
                'motivo': 'settle_nao_aplicado_no_fim_do_episodio'})
            ok, motivo_rec = reconcilia_no_boot(
                cfg, agora=agora, spawn=spawn,
                status_final=status_final, audit_limpo=audit_limpo)
            _registra(cfg, {
                'evento': 'bought_unrecorded_drain_fim',
                'episodio': episodio_, 'ok': bool(ok),
                'motivo': motivo_rec})
            if ok:
                estado.pop('drain_bought_tentado', None)
                _grava_estado(cfg, estado)
            return bool(ok)

        piso = None  # 9d4: market_closed reagenda a borda SEM gravar terminal
        terminou_episodio = False  # v22x24: saida versionada so ENTRE episodios
        while True:
            nome = sentinela(cfg.work_root)
            if nome is not None:
                _registra(cfg, {'evento': 'stop', 'sentinela': nome,
                                'episodios': episodio})
                return 'stop', nome
            # Ciclo noturno completo (issue 342): checagem no topo e,
            # em paralelo, o timer da agenda durante episodio/pausa.
            # Idempotente por data; erro agenda retry no mesmo dia e
            # nunca derruba o loop nem troca versao sozinho.
            agenda_ciclo.checa()
            # Anomalia de espera de contrato: nenhum spawn novo, saida
            # limpa e visivel (nada e morto; o episodio ja retornou).
            if anomalia_espera:
                _registra(cfg, {'evento': 'saida_por_anomalia_espera',
                                'episodios': episodio})
                return 'anomalia_espera_contrato', []
            # v22x24 (Driver 09:43): --exit-after-current sai LIMPO
            # aqui - lock/sentinela preservados, nenhum spawn novo,
            # nenhum filho vivo, estado terminal ja gravado.
            if cfg.exit_after_current and terminou_episodio:
                _registra(cfg, {'evento': 'exit_after_current',
                                'episodios': episodio})
                return 'exit_after_current', []
            # Gate de evidencia A CADA EPISODIO (Driver 04:56 ponto 1).
            status, motivos = valida(cfg)
            if status != 'dry_evidence_ok':
                # Evidencia legada preservada em copia antes do HALT
                # (original intacto; o gate segue reprovando).
                try:
                    from engine.ops import migracao_update as _mig
                    _mig.arquivar_copia_evidencia(
                        cfg.evidence_path, cfg.work_root,
                        agora=int(agora()))
                except Exception:
                    pass
                return _halt(cfg, 'gate_evidencia', list(motivos))
            # Audit-empty COMPLETO A CADA EPISODIO (Driver 05:13 C; leitura
            # ro; intent ativo/pendente NUNCA relanca - reconciliacao
            # manual, Driver 00:07).
            if not audit_limpo(cfg.db_path):
                _rec_ok, _rec_motivo = reconcilia_no_boot(
                    cfg, agora=agora, spawn=spawn, status_final=status_final,
                    audit_limpo=audit_limpo)
                if not _rec_ok:
                    if _rec_motivo in ('reconcilia_falhou',
                                       'reconcilia_audit_sujo'):
                        return _halt(cfg, 'intents_manual_review',
                                     _rec_motivo)
                    return _halt(cfg, 'intents_manual_review')
            episodio += 1
            # Alinhamento M15 (Driver 04:56 ponto 2): a borda alvo e a
            # proxima borda livre; o spawn acontece DENTRO da janela que a
            # precede, para o runner mirar exatamente ela.
            alvo = _proxima_borda(agora(), cfg.janela_s)
            if estado['ultimo_terminal'] is not None:
                alvo = max(alvo, estado['ultimo_terminal'] + cfg.janela_s)
            if piso is not None:
                alvo = max(alvo, piso)
            esperar_ate = alvo - cfg.janela_s
            while agora() < esperar_ate:
                nome = sentinela(cfg.work_root)
                if nome is not None:
                    _registra(cfg, {'evento': 'stop', 'sentinela': nome,
                                    'episodios': episodio})
                    return 'stop', nome
                # v22x36d (decisão registrada): pausa NORMAL (PAUSA_NORMAL via
                # botao PAUSAR do painel/relay): NENHUM episodio novo
                # spawna enquanto o arquivo existir; removido (RETOMAR),
                # a borda e recalculada e o fluxo segue. Episodio em
                # curso (settlement) NUNCA e interrompido - este gate so
                # existe ANTES do spawn. Sentinelas sagradas acima.
                if (Path(cfg.work_root) / 'PAUSA_NORMAL').exists():
                    dormir(min(5.0, max(0.5, esperar_ate - agora())))
                    alvo = _proxima_borda(agora(), cfg.janela_s)
                    if estado['ultimo_terminal'] is not None:
                        alvo = max(alvo,
                                   estado['ultimo_terminal'] + cfg.janela_s)
                    if piso is not None:
                        alvo = max(alvo, piso)
                    esperar_ate = alvo - cfg.janela_s
                    continue
                dormir(min(5.0, esperar_ate - agora()))
            # Bug da pausa (Driver 00:46, ep4): se o episodio anterior
            # terminou DEPOIS de esperar_ate, o while acima nem executa e
            # o gate PAUSA_NORMAL era pulado (spawn imediato). Gate extra
            # logo antes do spawn: com PAUSA_NORMAL presente NENHUM
            # episodio novo spawna; removida, a borda e recalculada e a
            # espera ate a janela segue. Sentinelas sagradas primeiro.
            while (Path(cfg.work_root) / 'PAUSA_NORMAL').exists():
                nome = sentinela(cfg.work_root)
                if nome is not None:
                    _registra(cfg, {'evento': 'stop', 'sentinela': nome,
                                    'episodios': episodio})
                    return 'stop', nome
                dormir(5.0)
                alvo = _proxima_borda(agora(), cfg.janela_s)
                if estado['ultimo_terminal'] is not None:
                    alvo = max(alvo,
                               estado['ultimo_terminal'] + cfg.janela_s)
                if piso is not None:
                    alvo = max(alvo, piso)
                esperar_ate = alvo - cfg.janela_s
                while agora() < esperar_ate:
                    nome = sentinela(cfg.work_root)
                    if nome is not None:
                        _registra(cfg, {'evento': 'stop',
                                        'sentinela': nome,
                                        'episodios': episodio})
                        return 'stop', nome
                    if (Path(cfg.work_root) / 'PAUSA_NORMAL').exists():
                        break
                    dormir(min(5.0, esperar_ate - agora()))
            # v22x36f: irmao do news morto no meio do caminho =
            # religa UMA vez por borda (o lock do servico impede
            # duplicado; o alerta de fetch velho >1h no runner cobre
            # a janela ate a coleta voltar).
            if not _news_irmao_vivo(news_irmao):
                news_irmao, news_erro = _news_irmao_inicia(cfg)
                _registra(cfg, {'evento': (
                    'news_irmao_ativo' if news_irmao
                    else 'news_irmao_indisponivel'),
                    'motivo': news_erro, 'relaunch': True})
            # Corte da variante: a borda alvo depois do corte nunca
            # spawna (checado de novo APOS pausas e esperas).
            if corte is not None and alvo >= corte:
                _registra(cfg, {'evento': 'corte_variante',
                                'episodios': episodio - 1,
                                'borda_alvo': alvo,
                                'corte_epoch': int(corte)})
                return 'corte_variante', []
            # issue 70 fatia 2b (criterio do dono): par com intent
            # unknown/uncertain (manual_review) fica FORA do universo do
            # episodio - o bloqueio vem do DB (verdade) e so sai por
            # reconciliacao provada, NUNCA por tempo. Falha de leitura =
            # HALT (fail-closed: sem prova do conjunto bloqueado, nao
            # spawna). 3+ pares bloqueados = HALT geral (limite do dono).
            # bought_unrecorded NUNCA vira exclusao: os gates existentes
            # (audit/reconcilia) o tratam como HALT.
            _bl_pares, _bl_bu, _bl_erro = _pares_bloqueados_manual_review(
                cfg.db_path)
            if _bl_erro:
                return _halt(cfg, 'pares_bloqueados_leitura_falhou',
                             'episodio=%d' % episodio)
            if len(_bl_pares) >= 3:
                return _halt(cfg, 'pares_bloqueados_limite',
                             ','.join(sorted(_bl_pares)),
                             medicao=dict(valor=len(_bl_pares), limite=3, unidade='pares'))
            _hoje_sp = time.strftime('%Y-%m-%d',
                                     time.localtime(agora()))
            _bd = estado.get('bloqueios_dia')
            if (type(_bd) is not dict or _bd.get('dia') != _hoje_sp
                    or type(_bd.get('pares')) is not dict):
                _bd = {'dia': _hoje_sp, 'pares': {}, 'pendentes': []}
            # Contagem diaria por par (limite do dono: 2x no dia = HALT):
            # par NOVO no conjunto pendente = 1 bloqueio observado; par
            # reconciliado some do conjunto e, se bloquear de novo no
            # dia, conta a 2a vez. Observacao nos spawns (cada episodio).
            _ant_sp = set(_bd.get('pendentes') or ())
            _mudou_sp = False
            for _sym_sp in sorted(_bl_pares):
                if _sym_sp not in _ant_sp:
                    _bd['pares'][_sym_sp] = int(
                        _bd['pares'].get(_sym_sp, 0)) + 1
                    _mudou_sp = True
            _bd['pendentes'] = sorted(_bl_pares)
            estado['bloqueios_dia'] = _bd
            # So grava quando uma contagem real aconteceu: halt antes do
            # episodio NAO pode criar arquivo de estado (invariante dos
            # testes de prova terminal: borda so avanca com terminal).
            if _mudou_sp:
                _grava_estado(cfg, estado)
            # Mantem o curto-circuito da regra: registra a primeira
            # contagem que disparou, sem ler as seguintes.
            for _n_sp in _bd['pares'].values():
                _contagem_sp = int(_n_sp)
                if _contagem_sp >= 2:
                    return _halt(cfg, 'par_bloqueado_2x_dia',
                                 json.dumps(_bd['pares'], sort_keys=True),
                                 medicao=dict(valor=_contagem_sp, limite=2,
                                              unidade='bloqueios_no_dia'))
            # Condicao do dono 20:32: exclusao visivel no log (par +
            # motivo + hora do registro, gravado por _registra).
            _ev_spawn = {'evento': 'spawn', 'episodio': episodio,
                         'borda_alvo': alvo}
            if _bl_pares:
                _ev_spawn['excluidos'] = sorted(_bl_pares)
                _ev_spawn['motivo'] = 'par_bloqueado_manual_review'
                _ev_spawn['ts'] = round(time.time(), 3)
            _registra(cfg, _ev_spawn)
            t_spawn = agora()
            _cfg_ep = cfg
            _vigia = None
            _disp = None
            if corte is not None:
                _mm = max_minutes_do_episodio(cfg, corte, t_spawn)
                if _mm is None:
                    _registra(cfg, {'evento': 'corte_variante',
                                    'episodios': episodio - 1,
                                    'borda_alvo': alvo,
                                    'corte_epoch': int(corte),
                                    'motivo': 'sem_minuto_viavel'})
                    return 'corte_variante', []
                _cfg_ep = replace(cfg, max_minutes=_mm,
                                  corte_epoch=corte)
                # Nenhuma entrada abre depois do deadline do runner
                # (<= corte) e o runner nao compra depois do corte
                # (guard no dispatch): toda posicao vence ate
                # corte + 900 s; mais 300 s de margem. Alem do global,
                # o prazo POR POSICAO (abertura + 900 + 300) vem do DB.
                _vigia, _disp = _vigia_espera(
                    cfg, corte + _DURACAO_CONTRATO_S + _ESPERA_EXTRA_S,
                    agora,
                    posicoes=lambda _t=t_spawn: prazos_posicoes_abertas(
                        cfg.db_path, _t))
            if _bl_pares:
                _cfg_ep = replace(_cfg_ep,
                                  excluir_pares=frozenset(_bl_pares))
            root_runner = Path(cfg.runner_root)
            if (root_runner / '.git').exists():
                try:
                    _le_git_head = (git_head if git_head is not None
                                    else _git_head_default)
                    atual_commit = _le_git_head(str(root_runner))
                    atual_commit = (str(atual_commit)[:12]
                                    if atual_commit is not None else None)
                except Exception:
                    atual_commit = None
            else:
                # Archive sem .git so chega aqui com manifesto aprovado.
                atual_commit = str(cfg.runner_commit)[:12]
            try:
                _ok = confere_runner_commit(cfg, git_head=git_head,
                                            manifesto=manifesto)
            except Exception:
                _ok = False
            diverge = not _ok
            _registra(cfg, {'evento': 'runner_commit_episodio',
                            'episodio': episodio,
                            'declarado': str(cfg.runner_commit)[:12],
                            'atual': atual_commit,
                            'diverge': not _ok,
                            'pid': os.getpid(),
                            'ts': round(agora(), 3)})
            if diverge:
                _registra(cfg, {'evento': 'runner_commit_diverge'})
                return 'runner_commit_diverge', []
            try:
                resultado = spawn(_cfg_ep, alvo)
            finally:
                if _vigia is not None:
                    _vigia.set()
            anomalia_espera = anomalia_espera or (
                _disp is not None and _disp.is_set())
            rc = getattr(resultado, 'returncode', None)
            _registra(cfg, {'evento': 'saida', 'episodio': episodio,
                            'borda_alvo': alvo, 'returncode': rc})
            _chave_rc = (str(rc) if type(rc) is int and rc in _RC_CONHECIDOS
                         else 'outros')
            contagem_rc[_chave_rc] = contagem_rc.get(_chave_rc, 0) + 1
            _registra(cfg, {'evento': 'saida_rc_contagem',
                            'episodio': episodio,
                            'returncode': rc,
                            'contagem_rc': dict(contagem_rc),
                            'resumo': _resumo_rc(contagem_rc),
                            'pid': os.getpid(),
                            'ts': round(agora(), 3)})
            if rc == _RC_STOP_OWNER:
                # v22x16 (decisão registrada): rc 4 com HALT_SISTEMA
                # presente = parada automatica do sistema, NAO do
                # dono - o rotulo stopped_by_owner confunde o
                # historico. STOP_DONO/STOP seguem stopped_by_owner.
                if (Path(cfg.work_root) / 'HALT_SISTEMA').exists():
                    _registra(cfg, {'evento': 'stop',
                                    'sentinela': 'HALT_SISTEMA',
                                    'episodios': episodio})
                    return 'stop', 'halt_sistema'
                _registra(cfg, {'evento': 'stop', 'sentinela': 'runner_rc4',
                                'episodios': episodio})
                return 'stop', 'stopped_by_owner'
            if rc in _RC_LIMPOS and rede_falhas:
                rede_falhas = 0
                rede_longa_avisada = False
                estado.pop('rede', None)
                estado.pop('rede_desde', None)
                _grava_estado(cfg, estado)

            if rc in _RC_LIMPOS:
                # Driver 05:54 (9d4, gate terminal): o status JSON FINAL
                # do arquivo EXATO do episodio (vinculado ao run_id)
                # manda: rc0 so avanca com 'settled'; rc8 so com
                # 'no_signal_documented'; 'market_closed' = politica
                # explicita - REAGENDA a borda (piso local, NAO grava
                # terminal); qualquer outro status (disabled,
                # config_valid, v20_smoke_done, dry_dispatch_validated
                # do SAFE_STATUS) ou arquivo ausente = HALT. Depois a
                # prova por estado real do DB: audit por allowlist
                # (05:13 C) + prova DO EPISODIO (intent settled
                # vinculado ao outbox/contract_id - o kernel Forex
                # nao grava orders, 9d5 -, ordens so quando
                # existirem; nada de episodios antigos).
                st = status_final(cfg, run_id=getattr(
                    resultado, 'odt_run_id', None))
                if rc == 0 and st == 'market_closed':
                    _registra(cfg, {'evento': 'market_closed_reagenda',
                                    'episodio': episodio,
                                    'borda_alvo': alvo})
                    piso = alvo + cfg.janela_s
                    quedas = []
                    terminou_episodio = True
                    dormir(1)
                    continue
                esperado = 'settled' if rc == 0 else 'no_signal_documented'
                if st != esperado:
                    return _halt(cfg, 'terminal_sem_prova',
                                 'rc=%s status=%r episodio=%d'
                                 % (rc, st, episodio))
                if not audit_limpo(cfg.db_path, exige_db=True):
                    # Bug 17: sujeira so de bought_unrecorded conhecido
                    # reconcilia em runtime antes do HALT.
                    if not _tenta_reconciliar_bought(episodio, alvo, rc):
                        return _halt(cfg, 'terminal_sem_prova',
                                     'rc=%s audit episodio=%d'
                                     % (rc, episodio))
                if not prova_terminal(cfg.db_path, rc=rc, desde_s=t_spawn):
                    return _halt(cfg, 'terminal_sem_prova',
                                 'rc=%s prova_db episodio=%d'
                                 % (rc, episodio))
                # Episodio TERMINAL: a borda NUNCA mais e respawnada.
                estado['ultimo_terminal'] = alvo
                _grava_estado(cfg, estado)
                quedas = []
                terminou_episodio = True
                dormir(1)
                continue
            if rc is None or (rc < 128 and rc not in _RC_CRASH_RELIAVEL):
                # issue 70 fatia 2b (criterio do dono): rc 3
                # (manual_review_unknown) com intents unknown/uncertain
                # pendentes = recibo perdido sem achado -> bloqueia SO O
                # PAR, o sistema segue (a borda NUNCA respawna). Limites
                # do dono: 3+ pares bloqueados ou o MESMO par 2x no dia
                # = HALT geral; desbloqueio so por reconciliacao provada.
                # bought_unrecorded, leitura falha ou DB SEM pendente
                # (divergencia sem par a bloquear) = HALT como hoje.
                if rc == 3:
                    _p3, _bu3, _erro3 = _pares_bloqueados_manual_review(
                        cfg.db_path)
                    # Bug 17: rc 3 so por bought_unrecorded conhecido
                    # reconcilia em runtime; reconciliado, a borda
                    # avanca sem HALT e sem ordem nova.
                    if (not _erro3 and _bu3 and not _p3
                            and _tenta_reconciliar_bought(
                                episodio, alvo, rc)):
                        estado['ultimo_terminal'] = alvo
                        _grava_estado(cfg, estado)
                        piso = alvo + cfg.janela_s
                        quedas = []
                        terminou_episodio = True
                        dormir(1)
                        continue
                    if not _erro3 and not _bu3 and _p3:
                        _registra(cfg, {
                            'evento': 'par_bloqueado_manual_review',
                            'episodio': episodio, 'borda_alvo': alvo,
                            'returncode': rc, 'pares': sorted(_p3),
                            'ts': round(time.time(), 3)})
                        piso = alvo + cfg.janela_s
                        quedas = []
                        terminou_episodio = True
                        dormir(1)
                        continue
                # Denylist de seguranca (2/3/5), rc DESCONHECIDO ou spawn
                # falho (None): PARA e escala - erro de seguranca NUNCA
                # relanca (Driver 00:07).
                return _halt(cfg, 'rc_manual_review',
                             'rc=%s episodio=%d' % (rc, episodio))
            # Crash recuperavel (1/6/>=128): SO relanca com a classe e o
            # motivo registrados no log duravel (ressalva do Driver 05:03);
            # crash sem motivo identificavel = desconhecido = HALT.
            motivo = _motivo_crash(cfg, run_id=getattr(resultado,
                                                       'odt_run_id', None))
            if motivo is None:
                return _halt(cfg, 'crash_sem_motivo', 'rc=%s' % rc)
            # v22x32 (Driver 13:31 / decisão registrada): --exit-after-current
            # tambem honra crash recuperavel (ex.: RC 1 pos-
            # dispatch_validated): sem respawn de episodio novo, saida
            # limpa versionada com o motivo registrado. Crash sem
            # motivo identificavel segue HALT acima (nunca sai cego).
            if cfg.exit_after_current:
                _registra(cfg, {'evento': 'exit_after_current',
                                'episodios': episodio,
                                'motivo': 'runner_crash',
                                'returncode': rc,
                                'crash_motivo': motivo})
                return 'exit_after_current', []
            # Queda de REDE (causa gravada pelo runner antes do
            # session_failed): espera e tenta de novo, SEM limite e sem
            # contar em quedas; nunca opera desconectado (o runner novo
            # refaz o drain de partida). Outras causas seguem o limite.
            if motivo.startswith('gate_reason=session_failed_rede'):
                rede_falhas += 1
                if rede_falhas == 1:
                    estado['rede_desde'] = round(agora(), 3)
                espera = 30.0 * (2 ** min(rede_falhas - 1, 10))
                espera = min(espera, 300.0)
                estado['rede'] = 'sem rede, tentando de novo'
                _grava_estado(cfg, estado)
                _desde = estado.get('rede_desde')
                if (not rede_longa_avisada and type(_desde) in (int, float)
                        and agora() - _desde >= _REDE_LONGA_S):
                    rede_longa_avisada = True
                    _registra(cfg, {'evento': 'sem_rede_longa',
                                    'episodio': episodio,
                                    'desde': _desde,
                                    'segundos': round(agora() - _desde, 3)})
                _registra(cfg, {'evento': 'sem_rede', 'episodio': episodio,
                                'borda_alvo': alvo, 'returncode': rc,
                                'tentativa': rede_falhas,
                                'espera_s': espera,
                                'estado': 'sem rede, tentando de novo'})
                print('launcher: sem rede, tentando de novo em %.0fs'
                      % espera, file=sys.stderr)
                restante = espera
                while restante > 0:
                    fatia = min(_REDE_FATIA_S, restante)
                    dormir(fatia)
                    restante -= fatia
                    if sentinela(cfg.work_root) is not None:
                        break
                continue

            # v22x36f (Driver 11:47): exit code NORMALIZADO (signed +
            # nome do sinal quando houver) e o tail do faulthandler (a
            # pilha do crash duro) junto do motivo - a anomalia RC
            # 4294967295 chegava sem nenhuma das duas visoes.
            _rcn = _rc_signed(rc)
            _crash_rec = {'evento': 'crash', 'episodio': episodio,
                          'borda_alvo': alvo, 'returncode': rc,
                          'returncode_signed': _rcn,
                          'motivo': motivo}
            _sn = _rc_sinal(_rcn)
            if _sn is not None:
                _crash_rec['sinal'] = _sn
            _fh = _faulthandler_tail(cfg, t_spawn)
            if _fh is not None:
                _crash_rec['faulthandler_tail'] = _fh
            _registra(cfg, _crash_rec)
            quedas.append(agora())
            quedas = [q for q in quedas if agora() - q <= _JANELA_TAXA_S]
            if len(quedas) > _MAX_RELANCAMENTOS:
                return _halt(cfg, 'rate_limited',
                             '%d quedas em %.0fs' % (len(quedas),
                                                     _JANELA_TAXA_S),
                             medicao=dict(valor=len(quedas), limite=_MAX_RELANCAMENTOS,
                                          unidade='quedas_na_janela'))
            dormir(min(2.0 * (2 ** (len(quedas) - 1)), 60.0))


    finally:
        agenda_ciclo.para()
        state_writer['stop'] = True
        _LOCK_VIVO.clear()
        try:
            lock.close()
        except Exception:
            pass
        if stop_srv is not None:
            try:
                stop_srv.terminate()  # SOMENTE o PID proprio
                wait = getattr(stop_srv, 'wait', None)
                if callable(wait):
                    wait(timeout=5)
                (Path(cfg.work_root) / 'stop-server.pid').unlink(missing_ok=True)
            except Exception as exc:
                _registra(cfg, {'evento': 'stop_server_cleanup_falhou',
                                'exception_class': type(exc).__name__})
        # v22x36f: o irmao do news morre com o launcher (SOMENTE o
        # PID proprio; instancia de outra origem nao e tocada).
        if news_irmao is not None:
            try:
                news_irmao.terminate()
            except Exception:
                pass

from engine.data.saude_fontes import FLAGS_ODT_LOGAVEIS, odt_efetivas  # noqa: F401,E402


def main(argv=None):
    import argparse
    _av = sys.argv[1:] if argv is None else list(argv)
    if '--imprime-caminho-evidencia' in _av:
        # Modo so-leitura para o controlador do DRY (ps1): imprime o
        # caminho canonico e sai; nao toca em nada.
        _q = argparse.ArgumentParser()
        _q.add_argument('--imprime-caminho-evidencia', action='store_true')
        _q.add_argument('--work-root', required=True)
        _q.add_argument('--runner-commit', required=True)
        _a = _q.parse_args(_av)
        try:
            print(caminho_evidencia(_a.work_root, _a.runner_commit))
        except ValueError:
            return 'config_invalid'
        return 'caminho_impresso'
    p = argparse.ArgumentParser(description='Launcher continuo DEMO '
                                            '(forex, DEMO 96, US$1, M15)')
    p.add_argument('--runner-root', required=True,
                   help='checkout IMUTAVEL do runner (ex.: commit do DRY)')
    p.add_argument('--runner-commit', required=True,
                   help='commit exato do runner_root (40 hex); a evidencia '
                        'amarra ESTE commit')
    p.add_argument('--work-root', required=True)
    p.add_argument('--db-path', required=True)
    p.add_argument('--evidence', default='',
                   help='JSON de evidencia DRY aceita pelo checker; vazio = '
                        'caminho_evidencia(work_root, runner_commit)')
    p.add_argument('--pin')
    p.add_argument('--pin-dpapi', default='',
                   help='blob DPAPI (CurrentUser) com o PIN; exclusivo com '
                        '--pin; falha de leitura = nao sobe')
    p.add_argument('--symbols', default='frxEURUSD')
    p.add_argument('--service', default='')
    p.add_argument('--username', default='')
    p.add_argument('--llm-service', default='')
    p.add_argument('--llm-username', default='')
    p.add_argument('--max-minutes', type=int, default=None)
    p.add_argument('--news-db', default='')
    p.add_argument('--news-status', default='')
    p.add_argument('--stop-port', type=int, default=8137)
    p.add_argument('--exit-after-current', action='store_true',
                   help='v22x24: sai limpo apos o episodio corrente '
                        '(troca versionada do launcher)')
    p.add_argument('--janela-variante-min', type=int, default=None,
                   help='opt-in: corte da variante em minutos (1..1440)')
    p.add_argument('--deadline-abs', default=None,
                   help='opt-in: corte absoluto ISO com fuso '
                        '(ex.: 2026-11-30T01:00:00-03:00)')
    args = p.parse_args(argv)
    if not args.evidence:
        try:
            args.evidence = str(caminho_evidencia(args.work_root,
                                                  args.runner_commit))
        except ValueError:
            return 'config_invalid'
    symbols = tuple(s.strip() for s in args.symbols.split(',') if s.strip())
    if not symbols:
        return 'config_invalid'
    # v22x37zz28q (decisão registrada): opt-in ODT_EPISODIO_MAX_MINUTOS (1..60) para
    # episodios mais longos; sem env e sem --max-minutes segue o legado 30.
    if bool(args.pin) == bool(args.pin_dpapi):
        return 'config_invalid'
    if args.pin_dpapi:
        from scripts.pin_dpapi import PinDpapiFalhou, le_pin_dpapi
        try:
            args.pin = le_pin_dpapi(args.pin_dpapi)
        except PinDpapiFalhou as exc:
            print(json.dumps({'launcher_continuo': 'pin_dpapi_falhou',
                              'codigo': str(exc.args[0] if exc.args else '')},
                             sort_keys=True))
            return 'pin_dpapi_falhou'
    args.max_minutes = resolve_max_minutes(args.max_minutes)
    if args.max_minutes is None:
        return 'config_invalid'
    try:
        resolve_corte(time.time(), args.janela_variante_min,
                      args.deadline_abs)
    except ValueError:
        return 'config_invalid'
    cfg = ConfigContinuo(
        runner_root=args.runner_root, runner_commit=args.runner_commit,
        work_root=args.work_root, db_path=args.db_path,
        evidence_path=args.evidence, pin=args.pin, symbols=symbols,
        max_minutes=args.max_minutes, service=args.service,
        username=args.username, llm_service=args.llm_service,
        llm_username=args.llm_username, news_db=args.news_db,
        news_status=args.news_status, stop_port=args.stop_port,
        exit_after_current=args.exit_after_current,
        janela_variante_min=args.janela_variante_min,
        deadline_abs_epoch=(resolve_corte(0, None, args.deadline_abs)
                            if args.deadline_abs else None))
    print(json.dumps({'launcher_continuo': 'odt_efetivas',
                      'odt': odt_efetivas()}, sort_keys=True))
    desfecho, detalhe = loop_continuo(cfg)
    print(json.dumps({'launcher_continuo': desfecho, 'detalhe': detalhe},
                     sort_keys=True))
    return desfecho


if __name__ == '__main__':
    main()
