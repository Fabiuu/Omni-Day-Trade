"""Driver da prova de migracao sem perda do item 34 (dry A->B + rollback).

Uso no Windows (dry-windows): o python embed do instalado roda este
script contra o diretorio instalado. Uso no Linux: os testes pytest
importam as funcoes e rodam a mesma prova num diretorio simulado.

Prova: instala a versao A com dados falsos (agents-memory, pair-memory,
recusas, payouts, votos, o banco e a config salva - modo DEMO/REAL em
work/config/real.json e toggles do Ajustes em work/config-local.json,
todos com o layout real), atualiza para B pelo caminho real (zip de
staging + aplica_zip, com backup e rollback) e confere byte a byte que
os dados ficaram; depois um update para C com smoke falho prova o
rollback (codigo volta para B, dados intactos). O caminho de update nao
tem etapa de credencial: o token fica no Credential Manager, fora do
diretorio instalado, entao o update por cima nunca pede token novo.

Nada de REAL: so dados falsos, DEMO, sem rede, sem ordem. O bot tem que
estar parado antes do update (parar_seco prova: nenhum processo do app
e zero contratos abertos no banco, leitura ro). Nada aqui toca o motor:
so installer/ e os arquivos de dados do diretorio instalado.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path


def _carrega_modulo(nome, diretorios):
    """Carrega nome.py do primeiro diretorio que o tiver. Reutiliza o
    modulo se ja estiver em sys.modules. None se nenhum diretorio tiver."""
    if nome in sys.modules:
        return sys.modules[nome]
    for d in diretorios:
        p = Path(d) / (nome + '.py')
        if p.is_file():
            spec = importlib.util.spec_from_file_location(nome, p)
            m = importlib.util.module_from_spec(spec)
            sys.modules[nome] = m
            spec.loader.exec_module(m)
            return m
    return None


_ui_padrao = _carrega_modulo('update_inplace',
                             [Path(__file__).resolve().parent])

MARCADOR_NOME = 'ITEM34_UPDATE_MARKER.txt'
VERSAO_B_PADRAO = '1.0.1'
VERSAO_C_PADRAO = '9.9.9'
PARES_FALSOS = ('frxEURUSD', 'frxGBPUSD')
EPOCA_FALSA = 1796063400  # 2026-12-06 18:30 UTC (borda de teste, DEMO)


class UpdateDryError(Exception):
    """Falha esperada da prova. Mensagem ASCII, sem dados sensiveis."""


# Diretivas ISPP validas (pre-processador do Inno): so na coluna 0 e
# somente estas palavras. Qualquer outra linha cuja primeira letra
# nao-espaco e '#' quebra o ISCC com "Unknown preprocessor directive"
# (achado 09/12: uma string Pascal continuada com #13#10 no inicio da
# linha derrubou o step de compilacao do windows dry).
_DIRETIVAS_ISPP = (
    'define', 'undef', 'ifdef', 'ifndef', 'if', 'elif', 'else', 'endif',
    'ifexist', 'ifnexist', 'include', 'expr', 'emit', 'append', 'pragma',
    'error', 'warning',
)


def verifica_iss(iss_path, iscc=None):
    """Guarda pre-push do .iss (dica do dono 03:37 09/12): pega o erro de
    'Unknown preprocessor directive' ANTES do CI.

    Com iscc disponivel (Windows do host): compila de verdade
    (`iscc /Q`) — prova plena. Sem iscc (Linux da suite/CI): varredura
    estatica equivalente para esta classe de erro — nenhuma linha pode
    comecar (apos espacos) com '#' a menos que seja uma diretiva ISPP
    valida na coluna 0. Levanta UpdateDryError na 1a violacao."""
    import re
    import shutil
    import subprocess

    iss = Path(iss_path)
    if not iss.is_file():
        raise UpdateDryError('iss_ausente:%s' % iss)
    if iscc is None:
        iscc = shutil.which('iscc') or shutil.which('ISCC.exe') or ''
    if iscc:
        r = subprocess.run([iscc, '/Q', str(iss)], capture_output=True,
                           text=True, timeout=300)
        if r.returncode != 0:
            raise UpdateDryError(
                'iscc_falhou:%s' % (r.stdout or r.stderr).strip().splitlines()[0])
        return 'iscc'
    for num, linha in enumerate(
            iss.read_text(encoding='utf-8').splitlines(), 1):
        m = re.match(r'^(\s*)#(\w*)', linha)
        if not m:
            continue
        if m.group(1) == '' and m.group(2).lower() in _DIRETIVAS_ISPP:
            continue
        raise UpdateDryError(
            'iss_linha_%d_comeca_com_tralha' % num)
    return 'scan'


def hash_arquivos(raiz):
    """{rel: sha256} de todos os arquivos sob raiz (posix). Dir ausente={}."""
    return _ui_padrao.hash_arvore(raiz)


def hash_dados(install_dir):
    """Hash byte a byte de tudo em work/ + data/ do diretorio instalado."""
    inst = Path(install_dir)
    out = {}
    for nome in ('work', 'data'):
        for rel, h in hash_arquivos(inst / nome).items():
            out['%s/%s' % (nome, rel)] = h
    return out


def semeia_dados_falsos(install_dir, schema_dir):
    """Cria dados falsos com o layout real (DEMO). Idempotente: se o banco
    ja existe, so adiciona as linhas falsas. Retorna a lista de arquivos
    de dados criados/tocados (relativos a install_dir)."""
    inst = Path(install_dir)
    tocados = []
    work = inst / 'work'
    data = inst / 'data'
    work.mkdir(parents=True, exist_ok=True)
    data.mkdir(parents=True, exist_ok=True)

    # 1. Banco com o esquema real (schema.sql + schema_intents.sql).
    db_path = data / 'omni.db'
    esquema = Path(schema_dir)
    sql = ''
    for nome in ('schema.sql', 'schema_intents.sql'):
        p = esquema / nome
        if not p.is_file():
            raise UpdateDryError('esquema_ausente:%s' % nome)
        sql += p.read_text(encoding='utf-8') + '\n'
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(sql)
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO signals (symbol, epoch, regime, indicators, conta)"
            " VALUES ('frxEURUSD', ?, 'tendencia', '{\"rsi\": 55}', 'DEMO')",
            (EPOCA_FALSA,))
        sig1 = cur.lastrowid
        cur.execute(
            "INSERT INTO signals (symbol, epoch, regime, indicators, conta)"
            " VALUES ('frxGBPUSD', ?, 'lateral', '{\"rsi\": 48}', 'DEMO')",
            (EPOCA_FALSA + 900,))
        sig2 = cur.lastrowid
        for sig, agente, conf in (
                (sig1, 'agente-falso-a', 0.82), (sig1, 'agente-falso-b', 0.61),
                (sig2, 'agente-falso-a', 0.44), (sig2, 'agente-falso-b', 0.77)):
            cur.execute(
                "INSERT INTO votes (signal_id, agent_name, approve,"
                " confidence, rationale, conta) VALUES (?, ?, 1, ?, 'falso',"
                " 'DEMO')", (sig, agente, conf))
        for sig, direcao, payout in (
                (sig1, 'CALL', 1.95), (sig2, 'PUT', 1.80)):
            cur.execute(
                "INSERT INTO decisions (signal_id, direction, payout,"
                " duration_s, approved, stake, reasons, conta) VALUES (?, ?,"
                " ?, 900, 1, 1.0, '[\"falso\"]', 'DEMO')",
                (sig, direcao, payout))
        dec1 = cur.lastrowid - 1
        cur.execute(
            "INSERT INTO orders (decision_id, contract_id, buy_price,"
            " epoch_open, duration_s, status) VALUES (?, 123456789, 1.0, ?,"
            " 900, 'won')", (dec1, EPOCA_FALSA))
        cur.execute(
            "INSERT INTO order_intents (idempotency_key, scope, decision_id,"
            " proposal_id, ask_price, created_ms, state, contract_id)"
            " VALUES ('falso-item34-1', 'DEMO', ?, 'prop-falso-1', 1.0, ?,"
            " 'settled', 123456789)", (dec1, EPOCA_FALSA * 1000))
        for kind, payload in (
                ('signal', '{"falso": 1}'), ('vote', '{"falso": 2}'),
                ('result', '{"falso": 3}')):
            cur.execute(
                "INSERT INTO journal (ts, kind, payload) VALUES (?, ?, ?)",
                (EPOCA_FALSA * 1000, kind, payload))
        for agente, regime, v, d in (
                ('agente-falso-a', 'tendencia', 7, 3),
                ('agente-falso-b', 'lateral', 2, 5)):
            cur.execute(
                "INSERT OR IGNORE INTO agent_scores (agent_name, regime,"
                " wins, losses) VALUES (?, ?, ?, ?)", (agente, regime, v, d))
        cur.execute(
            "INSERT INTO ticks (symbol, epoch, quote, pip_size,"
            " received_ms) VALUES ('frxEURUSD', ?, 1.08765, 0.0001, ?)",
            (EPOCA_FALSA, EPOCA_FALSA * 1000))
        cur.execute(
            "INSERT INTO candles (symbol, granularity_s, epoch, open, high,"
            " low, close) VALUES ('frxEURUSD', 900, ?, 1.0870, 1.0880,"
            " 1.0865, 1.08765)", (EPOCA_FALSA,))
        conn.commit()
        conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        conn.commit()
    finally:
        conn.close()
    for resto in ('omni.db-wal', 'omni.db-shm'):
        if (data / resto).exists():
            raise UpdateDryError('banco_wal_restante:%s' % resto)
    tocados.append('data/omni.db')

    # 2. agents-memory (work/agents-memory/DEMO/*.json).
    am = work / 'agents-memory' / 'DEMO'
    am.mkdir(parents=True, exist_ok=True)
    for nome, conteudo in (
            ('agent_weights.json',
             {'agente-falso-a': {'weight': 0.5, 'hits': 10},
              'agente-falso-b': {'weight': 1.5, 'hits': 4}}),
            ('feature_stats.json',
             {'falso': {'hits': 5, 'misses': 2}}),
            ('learning_state.json',
             {'epoch': 100, 'loss': 0.01})):
        (am / nome).write_text(json.dumps(conteudo, sort_keys=True),
                               encoding='utf-8')
        tocados.append('work/agents-memory/DEMO/%s' % nome)

    # 3. pair-memory (work/pair-memory/pair-<simbolo>.jsonl).
    pm = work / 'pair-memory'
    pm.mkdir(parents=True, exist_ok=True)
    for simbolo in PARES_FALSOS:
        linhas = [
            {'kind': 'decision', 'symbol': simbolo, 'ts': EPOCA_FALSA,
             'gate': 'falso'},
            {'kind': 'vote', 'symbol': simbolo, 'ts': EPOCA_FALSA,
             'agent': 'agente-falso-a'},
            {'kind': 'trade_close', 'symbol': simbolo, 'ts': EPOCA_FALSA,
             'result': 'won'},
        ]
        alvo = pm / ('pair-%s.jsonl' % simbolo)
        alvo.write_text(''.join(json.dumps(l, sort_keys=True) + '\n'
                                for l in linhas), encoding='utf-8')
        tocados.append('work/pair-memory/pair-%s.jsonl' % simbolo)

    # 4. Recusas (work/refusals/DEMO/refusals.memory.json + dia).
    ref = work / 'refusals' / 'DEMO'
    (ref / 'dias').mkdir(parents=True, exist_ok=True)
    (ref / 'refusals.memory.json').write_text(json.dumps(
        {'schema_version': 1, 'conta': 'DEMO',
         'reasons': {'falso-motivo': 3}}, sort_keys=True), encoding='utf-8')
    tocados.append('work/refusals/DEMO/refusals.memory.json')
    (ref / 'dias' / '2026-12-06.json').write_text(json.dumps(
        {'schema_version': 1, 'dia': '2026-12-06',
         'reasons': {'falso-motivo': 3}}, sort_keys=True), encoding='utf-8')
    tocados.append('work/refusals/DEMO/dias/2026-12-06.json')

    # 5. Config salva (update por cima preserva o modo e os toggles).
    # real.json no formato de engine/ops/real_config._config_vazia: modo
    # DEMO salvo (real_ativo False, fail-closed). config-local.json no
    # padrao de fabrica das frentes 5/6 (sem forcadas e Kelly
    # desligados); vol extrema ligada so pra provar preservacao.
    cfg = work / 'config'
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / 'real.json').write_text(json.dumps(
        {'real_ativo': False, 'real_stake': None,
         'real_limite_diario': None, 'real_account_pin': None,
         'sem_limite_diario': False, 'ativado_em': None},
        sort_keys=True), encoding='utf-8')
    tocados.append('work/config/real.json')
    (work / 'config-local.json').write_text(json.dumps(
        {'demo96_sem_entradas_forcadas': False,
         'demo96_vol_extrema_sombra': True,
         'kelly_gate_ativo': False}, sort_keys=True),
        encoding='utf-8')
    tocados.append('work/config-local.json')
    return tocados


def contratos_abertos(db_path):
    """Contratos abertos no ledger (leitura). 0 sem banco; None se o banco
    existe e nao deu para ler (fail-closed). Usa immutable=1: o banco
    semeado e checkpointado antes (sem conteudo no WAL), entao a leitura
    e exata E nao cria -shm/-wal (um modo=ro criaria os sidecars e
    quebraria a comparacao byte a byte da prova). A checagem de producao
    (update_hooks.contratos_abertos_db) usa mode=ro e ve o WAL; aqui o
    driver e dono do banco e o checkpoint garante a exatidao."""
    db = Path(db_path).absolute()
    if not db.exists():
        return 0
    if db.is_symlink() or not db.is_file():
        return None
    try:
        with sqlite3.connect(db.as_uri() + '?immutable=1', uri=True,
                             timeout=1.0) as c:
            c.execute('PRAGMA query_only=ON')
            n = int(c.execute(
                "SELECT count(*) FROM order_intents WHERE state IN"
                " ('bought','bought_unrecorded')").fetchone()[0])
            try:
                n += int(c.execute(
                    "SELECT count(*) FROM orders WHERE status='open'"
                    ).fetchone()[0])
            except sqlite3.Error:
                pass
            return n
    except (sqlite3.Error, ValueError, TypeError):
        return None


def _processos_windows(install_dir):
    """[(pid, nome, linha)] de processos sob install_dir (CIM, leitura)."""
    import subprocess
    alvo = str(Path(install_dir)).replace("'", "''")
    cmd = ("Get-CimInstance Win32_Process | Where-Object { "
           "($_.ExecutablePath -and $_.ExecutablePath.StartsWith('%s', "
           "[StringComparison]::OrdinalIgnoreCase)) -or "
           "($_.CommandLine -and $_.CommandLine.IndexOf('%s', "
           "[StringComparison]::OrdinalIgnoreCase) -ge 0) } | "
           "Select-Object ProcessId,Name,CommandLine | "
           "ConvertTo-Json -Compress" % (alvo, alvo))
    cp = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive',
                         '-Command', cmd], capture_output=True, timeout=60)
    if cp.returncode != 0:
        raise UpdateDryError('lista_processos_rc_%d' % cp.returncode)
    txt = cp.stdout.decode('utf-8', 'replace').strip()
    if not txt:
        return []
    dados = json.loads(txt)
    if isinstance(dados, dict):
        dados = [dados]
    out = []
    for d in dados:
        if int(d['ProcessId']) == os.getpid():
            continue
        cmd = str(d.get('CommandLine') or '')
        # A propria consulta CIM: a linha do powershell que a roda contem
        # o diretorio instalado (esta no texto da consulta), entao ele
        # se listaria. Nenhum processo real do app tem 'Get-CimInstance'
        # na linha de comando.
        if 'Get-CimInstance' in cmd:
            continue
        out.append((int(d['ProcessId']), str(d.get('Name') or ''), cmd))
    return out


def _processos_posix(install_dir):
    """Processos cujo cmdline contem install_dir (leitura de /proc)."""
    alvo = str(Path(install_dir))
    out = []
    proc = Path('/proc')
    if not proc.is_dir():
        return []
    for p in proc.iterdir():
        if not p.name.isdigit():
            continue
        try:
            pid = int(p.name)
            if pid == os.getpid():
                continue
            cmd = (p / 'cmdline').read_bytes().decode('utf-8', 'replace')
        except (OSError, ValueError):
            continue
        if alvo and alvo in cmd:
            out.append((pid, '', cmd.replace('\x00', ' ').strip()))
    return out


def processos_do_app(install_dir):
    """Processos do app sob install_dir (leitura). Windows = CIM."""
    if os.name == 'nt':
        return _processos_windows(install_dir)
    return _processos_posix(install_dir)


def parar_seco(install_dir, db_path, *, listar=None):
    """Prova que o bot esta parado: nenhum processo do app e zero
    contratos abertos no banco. Levanta UpdateDryError se nao provar."""
    listar = listar or processos_do_app
    proc = listar(install_dir)
    if proc:
        raise UpdateDryError('bot_nao_parado:%d_processos' % len(proc))
    abertos = contratos_abertos(db_path)
    if abertos is None:
        raise UpdateDryError('banco_ilegivel')
    if abertos != 0:
        raise UpdateDryError('contratos_abertos:%d' % abertos)


def regenera_manifesto(app_dir, commit):
    """Reescreve app/MANIFEST.sha256 a partir dos arquivos reais (mesmo
    formato do build_payload: 'commit:' + sha256 ordenado por caminho,
    fora o proprio MANIFEST e caches)."""
    app = Path(app_dir)
    if not _ui_padrao._SHA40.match(commit or ''):
        raise UpdateDryError('commit_invalido')
    linhas = ['commit: ' + commit]
    for rel, h in sorted(_ui_padrao.hash_arvore(app).items()):
        if rel == 'MANIFEST.sha256':
            continue
        partes = set(rel.split('/'))
        if {'__pycache__', '.pytest_cache'} & partes:
            continue
        linhas.append('%s  ./%s' % (h, rel))
    (app / 'MANIFEST.sha256').write_text('\n'.join(linhas) + '\n',
                                         encoding='utf-8')


def _copia_itens_codigo(origem, destino):
    """Copia so os itens de codigo (app, painel, COMMIT, VERSION,
    llm-labels.json, evidence) de origem para destino."""
    origem, destino = Path(origem), Path(destino)
    destino.mkdir(parents=True, exist_ok=True)
    for nome in _ui_padrao._itens_codigo(origem):
        alvo = origem / nome
        dst = destino / nome
        if alvo.is_dir():
            shutil.copytree(alvo, dst)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(alvo, dst)


def monta_staging_versao(payload_dir, destino, *, versao, marcador,
                         ui=None):
    """Monta um staging a partir de um payload: copia os itens de codigo,
    troca a VERSION, grava/remove o marcador em app/ e regenera o
    MANIFEST com o mesmo commit. Valida com confere_manifesto_staging
    antes de devolver. marcador None = remove o arquivo se existir."""
    ui = ui or _ui_padrao
    payload, dest = Path(payload_dir), Path(destino)
    if dest.exists():
        shutil.rmtree(dest)
    _copia_itens_codigo(payload, dest)
    (dest / 'VERSION').write_text(versao, encoding='utf-8')
    alvo = dest / 'app' / MARCADOR_NOME
    if marcador is None:
        if alvo.exists():
            alvo.unlink()
    else:
        alvo.write_text(marcador + '\n', encoding='utf-8')
    commit = (dest / 'COMMIT').read_text(encoding='utf-8').strip()
    regenera_manifesto(dest / 'app', commit)
    ui.confere_manifesto_staging(dest)
    return dest


def _zip_de_staging(staging_dir, ui=None):
    """Zip do staging (monta_staging_zip) num temporario. Retorna
    (zip_path, sha256). O chamador apaga o zip."""
    ui = ui or _ui_padrao
    fd, caminho = tempfile.mkstemp(prefix='omni-update-b-', suffix='.zip')
    os.close(fd)
    sha = ui.monta_staging_zip(staging_dir, caminho)
    return caminho, sha


def roda_prova(install_dir, payload_dir, schema_dir, *, versao_b=None,
               versao_c=None, agora=None, ui=None, smoke=None, listar=None,
               log=print):
    """Prova completa A->B + rollback. install_dir ja tem a versao A
    instalada (com work/ e data/ vazios ou nao); payload_dir e o payload
    da versao A (para montar o staging B). Retorna o relatorio (dict).
    Levanta UpdateDryError em qualquer divergencia (fail-closed)."""
    ui = ui or _ui_padrao
    inst = Path(install_dir)
    if not inst.is_dir():
        raise UpdateDryError('install_dir_ausente')
    versao_b = versao_b or VERSAO_B_PADRAO
    versao_c = versao_c or VERSAO_C_PADRAO
    versao_a = (inst / 'VERSION').read_text(encoding='utf-8').strip()
    db_path = inst / 'data' / 'omni.db'

    log('item34: semeia dados falsos (DEMO)')
    semeia_dados_falsos(inst, schema_dir)
    antes = hash_dados(inst)
    if not antes:
        raise UpdateDryError('sem_dados_para_preservar')
    log('item34: dados antes: %d arquivos' % len(antes))

    tmp = Path(tempfile.mkdtemp(prefix='omni-item34-'))
    try:
        stg_b = monta_staging_versao(payload_dir, tmp / 'stg-b',
                                     versao=versao_b, marcador='B', ui=ui)
        zip_b, sha_b = _zip_de_staging(stg_b, ui)
        try:
            log('item34: update A(%s) -> B(%s)' % (versao_a, versao_b))
            parar_seco(inst, db_path, listar=listar)
            iniciado = []
            r = ui.aplica_zip(
                inst, zip_b, sha_b,
                parar=lambda d: parar_seco(inst, db_path, listar=listar),
                iniciar=lambda d: iniciado.append(True),
                smoke=smoke or (lambda d: True), log=log, agora=agora)
        finally:
            os.unlink(zip_b)
        if r['status'] != 'atualizado':
            raise UpdateDryError('update_b_nao_atualizou:%s' % r['status'])
        if not iniciado:
            raise UpdateDryError('update_b_nao_religou')
        depois = hash_dados(inst)
        if depois != antes:
            diff = sorted(set(antes) ^ set(depois))
            raise UpdateDryError('dados_divergem:%s' % ','.join(diff[:5]))
        if (inst / 'VERSION').read_text(encoding='utf-8').strip() != versao_b:
            raise UpdateDryError('versao_nao_mudou_para_b')
        if (inst / 'app' / MARCADOR_NOME).read_text(
                encoding='utf-8').strip() != 'B':
            raise UpdateDryError('marcador_b_ausente')
        log('item34: UPDATE_A_B_OK dados byte a byte (%d arquivos)'
            % len(depois))

        stg_c = monta_staging_versao(payload_dir, tmp / 'stg-c',
                                     versao=versao_c, marcador='C', ui=ui)
        zip_c, sha_c = _zip_de_staging(stg_c, ui)
        try:
            log('item34: update B -> C com smoke falho (rollback esperado)')
            r2 = ui.aplica_zip(
                inst, zip_c, sha_c,
                parar=lambda d: parar_seco(inst, db_path, listar=listar),
                iniciar=lambda d: iniciado.append(True),
                smoke=lambda d: False, log=log, agora=agora)
        finally:
            os.unlink(zip_c)
        if r2['status'] != 'rollback' or r2['motivo'] != 'smoke_falhou':
            raise UpdateDryError('rollback_nao_aconteceu:%s' % r2['status'])
        if (inst / 'VERSION').read_text(encoding='utf-8').strip() != versao_b:
            raise UpdateDryError('rollback_nao_restaurou_versao')
        if (inst / 'app' / MARCADOR_NOME).read_text(
                encoding='utf-8').strip() != 'B':
            raise UpdateDryError('rollback_nao_restaurou_app')
        apos_rb = hash_dados(inst)
        if apos_rb != antes:
            raise UpdateDryError('dados_divergem_apos_rollback')
        log('item34: ROLLBACK_OK dados byte a byte (%d arquivos)'
            % len(apos_rb))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    return {'status': 'ok', 'versao_a': versao_a, 'versao_b': versao_b,
            'versao_c': versao_c, 'arquivos_dados': len(antes),
            'backup': r['backup'], 'commit_novo': r['commit_novo']}


def main(argv=None):
    """CLI do dry: python update_dry.py --install-dir D --payload-dir P
    --schema-dir S [--versao-b 1.0.1] [--versao-c 9.9.9]. Usa o
    update_inplace e o update_hooks do diretorio INSTALADO quando
    existirem (o codigo que roda no PC); senao os irmaos em installer/.
    Imprime o relatorio JSON e sai 0 (ok) ou 1 (falha)."""
    import argparse
    ap = argparse.ArgumentParser(description='Prova item 34 (dry A->B + rollback)')
    ap.add_argument('--install-dir', required=True)
    ap.add_argument('--payload-dir', required=True)
    ap.add_argument('--schema-dir', required=True)
    ap.add_argument('--versao-b', default=VERSAO_B_PADRAO)
    ap.add_argument('--versao-c', default=VERSAO_C_PADRAO)
    ap.add_argument('--smoke', choices=('real', 'sempre-ok'),
                    default='real',
                    help='real = smoke_real do update_hooks (padrao,'
                    ' fail-closed); sempre-ok = lambda True, so para'
                    ' teste local sem o python embed')
    args = ap.parse_args(argv)
    inst = Path(args.install_dir)
    ui = (_carrega_modulo('update_inplace', [inst, Path(__file__).parent])
          or _ui_padrao)
    hooks = _carrega_modulo('update_hooks', [inst, Path(__file__).parent])
    smoke = None
    if args.smoke == 'real':
        if hooks is None:
            print(json.dumps({'status': 'falha',
                              'motivo': 'update_hooks_ausente'},
                             sort_keys=True))
            return 1
        try:
            smoke = hooks.Prims().smoke
        except Exception:
            smoke = None
        if smoke is None:
            print(json.dumps({'status': 'falha',
                              'motivo': 'smoke_real_indisponivel'},
                             sort_keys=True))
            return 1
    else:
        smoke = lambda d: True
    try:
        rel = roda_prova(inst, args.payload_dir, args.schema_dir,
                         versao_b=args.versao_b, versao_c=args.versao_c,
                         ui=ui, smoke=smoke)
    except (UpdateDryError, _ui_padrao.UpdateError) as exc:
        print(json.dumps({'status': 'falha', 'motivo': str(exc)},
                         sort_keys=True))
        return 1
    print(json.dumps(rel, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
