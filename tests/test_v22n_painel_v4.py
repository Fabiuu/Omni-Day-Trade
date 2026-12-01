# coding: utf-8
"""v22n f9f / painel v4 (Driver 05:32, achados 1-3; decisão registrada).

1) Race da API readonly eliminada: override de conexao por contextvars
   em main._db — SEM global mutavel, SEM connect() RW durante o
   override, reset exato por token.
2) Parse estrutural de TODOS os .ps1 do repo (parser alternativo em
   python: sem pwsh/powershell no ambiente do dev; o runtime PS5.1 e
   confirmado no host, comdecisão registrada previu) + smoke
   estrutural do bloco de identidade do launcher (a falha real que o
   Driver executou: `n literais virando comando invalido).
3) Handshake deterministico do trial: controlador aceita -TrialDir
   explicito (vazio = comportamento original por timestamp).
"""
from contextlib import closing
import concurrent.futures
import pathlib
import sqlite3
import threading

import pytest
from fastapi.testclient import TestClient

import engine.api.main as m
from engine.api import painel_readonly as p
from engine.storage.db import connect

RAIZ = pathlib.Path(__file__).resolve().parent.parent


@pytest.fixture()
def trial_db(tmp_path):
    alvo = tmp_path / 'trial.sqlite'
    with closing(connect(str(alvo))):
        pass  # conexao fechada explicita (decisão registrada): sem close o checkpoint WAL ocorre em GC arbitrario
    return alvo


def test_chamadas_intercaladas_sem_rw_e_sem_residuo_global(trial_db, tmp_path,
                                                           monkeypatch):
    # Molde da reproducao offline do Driver (05:33): duas chamadas REAIS
    # de status intercaladas. No codigo antigo a segunda caia no
    # connect() RW (criava DB de fallback) e o global nao voltava.
    fallback = tmp_path / 'fallback.sqlite'
    monkeypatch.setattr(m, 'DB_PATH', str(fallback))
    original = m._db
    start_a = threading.Event()
    start_b = threading.Event()
    finish_a = threading.Event()

    def a():
        start_a.set()
        assert start_b.wait(5)
        return m.status()

    def b():
        start_b.set()
        assert finish_a.wait(5)
        return m.status()

    wa = p._embrulhar(a, str(trial_db))
    wb = p._embrulhar(b, str(trial_db))
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        fa = pool.submit(wa)
        assert start_a.wait(5)
        fb = pool.submit(wb)
        ra = fa.result(5)
        finish_a.set()
        rb = fb.result(5)
    assert isinstance(ra, dict) and isinstance(rb, dict)
    assert 'running' in ra and 'running' in rb
    assert not fallback.exists()  # NENHUM connect() RW durante o override
    assert m._db is original      # global de modulo intacto
    assert m._db_override.get() is None


def test_conexao_ro_recusa_escrita(trial_db):
    conn = p._conexao_ro(str(trial_db))
    try:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute(
                "INSERT INTO engine_state(key,value) VALUES('x','1')")
    finally:
        conn.close()


def test_gets_paralelos_http(trial_db, tmp_path):
    app = p.create_app(database_path=str(trial_db), host_root=str(tmp_path))
    client = TestClient(app)

    def hit(_):
        return client.get('/status').status_code

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        codigos = list(pool.map(hit, range(16)))
    assert codigos == [200] * 16
    assert m._db_override.get() is None


def test_create_app_nao_toca_global(trial_db, tmp_path):
    original = m._db
    p.create_app(database_path=str(trial_db), host_root=str(tmp_path))
    assert m._db is original
    assert m._db_override.get() is None


# ---------------------------------------------------------------- .ps1

def _ps1_arquivos():
    return sorted(
        q for q in RAIZ.rglob('*.ps1') if '.git' not in q.parts)


def _strip_ps(src):
    """Remove comentarios de linha (# ...) e literais de string, linha a
    linha: '...' com escape '' e "..." com escape `` (backtick)."""
    linhas_out = []
    for linha in src.split('\n'):
        buf = []
        i = 0
        aspas = None
        while i < len(linha):
            c = linha[i]
            if aspas is None:
                if c == '#':
                    break
                if c in ("'", '"'):
                    aspas = c
                    i += 1
                    continue
                buf.append(c)
                i += 1
            else:
                if (aspas == "'" and c == "'"
                        and i + 1 < len(linha) and linha[i + 1] == "'"):
                    i += 2
                    continue
                if aspas == '"' and c == '`':
                    i += 2
                    continue
                if c == aspas:
                    aspas = None
                i += 1
        linhas_out.append(''.join(buf))
    return linhas_out


# Os 5 legados sem BOM com em-dash em comentario foram corrigidos com
# autorizacao expressa ddecisão registrada (troca por hifen ASCII, so
# esse caractere, commit separado fora do teste 5). O conjunto fica
# VAZIO de proposito: qualquer NOVO .ps1 sem BOM e com nao-ASCII
# reprova este gate.
LEGADO_SEM_BOM = set()


def test_ps1_bom_ou_ascii():
    # A invariante de seguranca do PS5.1: sem BOM ele decodifica como
    # ANSI e quebra acentos — entao todo .ps1 novo ou comeca com BOM
    # UTF-8 ou e ASCII puro.
    arquivos = _ps1_arquivos()
    assert len(arquivos) >= 16
    violadores = set()
    for q in arquivos:
        cru = q.read_bytes()
        if cru.startswith(b'\xef\xbb\xbf'):
            continue
        src = cru.decode('utf-8')
        if any(ord(c) > 127 for c in src):
            violadores.add(q.relative_to(RAIZ).as_posix())
    assert violadores <= LEGADO_SEM_BOM, violadores - LEGADO_SEM_BOM


def test_ps1_backtick_apenas_continuacao_de_linha():
    # decisão registrada + registro: a falha real foi `n literal em
    # codigo. Backtick fora de string/comentario so e valido como
    # ULTIMO caractere da linha (continuacao).
    for q in _ps1_arquivos():
        src = q.read_text(encoding='utf-8-sig')
        for n, linha in enumerate(_strip_ps(src), 1):
            sem = linha.rstrip()
            if '`' in sem:
                assert sem.endswith('`'), '%s:%d %r' % (q, n, linha)


def test_ps1_blocos_balanceados():
    for q in _ps1_arquivos():
        src = q.read_text(encoding='utf-8-sig')
        texto = '\n'.join(_strip_ps(src))
        for abre, fecha in (('(', ')'), ('{', '}'), ('[', ']')):
            assert texto.count(abre) == texto.count(fecha), (
                '%s: %s%d x %s%d' % (q, abre, texto.count(abre),
                                     fecha, texto.count(fecha)))


def test_launcher_bloco_identidade_smoke():
    # Smoke estrutural do trecho que o Driver executou com stubs
    # (linha 124 no v3): 3 statements REAIS e completos, sem escapes
    # literais. O runtime PS5.1 e confirmado no host.
    src = (RAIZ / 'ops/painel/iniciar-painel.ps1').read_text(
        encoding='utf-8-sig')
    assert '`n' not in src
    linhas = src.split('\n')
    idx = next(i for i, l in enumerate(linhas) if l.strip() == '$apiPid=0')
    s1 = linhas[idx].strip()
    s2 = linhas[idx + 1].strip()
    # o dict de identidade pode ocupar varias linhas: junta ate
    # balancear as chaves — o statement TEM que fechar.
    # f9s: entre s2 e o dict pode haver o bloco $nodePid (modo
    # estatico sem node) - o dict comeca na linha do $ident
    j = next(i for i in range(idx + 2, len(linhas))
             if linhas[i].strip().startswith('$ident='))
    partes = []
    saldo = 0
    for l in linhas[j:]:
        partes.append(l.strip())
        saldo += l.count('{') - l.count('}')
        if saldo <= 0:
            break
    s3 = ''.join(partes)
    assert s1 == '$apiPid=0'
    assert s2 == 'if($null -ne $api){$apiPid=[int]$api.Id}'
    assert s3.startswith('$ident=[ordered]@{launcher_pid=$PID;')
    assert 'node_pid=$nodePid' in s3
    assert 'if($null -ne $node){$nodePid=[int]$node.Id}' in src
    assert 'api_pid=$apiPid' in s3
    assert saldo == 0
    for stmt in (s1, s2, s3):
        for abre, fecha in (('(', ')'), ('{', '}'), ('[', ']')):
            assert stmt.count(abre) == stmt.count(fecha), stmt


def test_controlador_trialdir_explicito():
    src = (RAIZ / 'ops/host/controlador-ensaio5-recursos-v22m.ps1'
           ).read_text(encoding='utf-8-sig')
    assert "[string]$TrialDir=''" in src
    assert "if($TrialDir -eq ''){$TrialDir=Join-Path $OutDir" in src
    # comportamento original preservado quando o parametro vem vazio
    assert 'trial_ensaio5_$ts' in src
