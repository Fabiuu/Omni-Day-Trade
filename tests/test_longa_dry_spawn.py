"""Modo dry de spawn (5 min, sem ordens) do orquestrador + modo prova
sem ordens da entrada portatil. Offline, sem broker/PC/credencial."""
import subprocess
import sys
from pathlib import Path


from engine.ops import real_config
from scripts import longa_demo_portatil as portatil
from scripts.evidencia_harness import longa_demo_windows as roteiro
from scripts.evidencia_harness.segmento_demo_windows import ContaNaoVirtual

REPO = Path(__file__).resolve().parents[1]
ENV = {'PYTHONDONTWRITEBYTECODE': '1', 'PATH': '/usr/bin:/bin',
       'PYTHONPATH': str(REPO)}
import os
ENV = {**os.environ, **ENV}


def _head():
    return subprocess.run(['git', '-C', str(REPO), 'rev-parse', 'HEAD'],
                          capture_output=True, text=True, check=True).stdout.strip()


def _argv(tmp_path):
    return ['--runner-root', str(REPO), '--runner-commit', _head(),
            '--work-root', str(tmp_path),
            '--db-path', str(tmp_path / 'db.sqlite'),
            '--service', 'svc', '--username', 'usr', '--pin', 'VRTC123456',
            '--max-minutes', '52', '--stop-port', '49158']


def test_prova_sem_ordens_nunca_chama_o_runner(tmp_path):
    chamadas = []

    async def verifica_ok(session):
        return None

    rc = portatil.main(_argv(tmp_path) + ['--prova-sem-ordens'],
                       run_func=lambda *a: chamadas.append(a),
                       verifica=verifica_ok)
    assert rc == 0 and chamadas == []


def test_prova_sem_ordens_real_ativo_recusado_antes_da_prova(tmp_path, capsys):
    real_config.ativar(1, None, 'CR999', root=tmp_path)
    verificou = []
    rc = portatil.main(_argv(tmp_path) + ['--prova-sem-ordens'],
                       verifica=lambda s: verificou.append(s))
    assert rc == 'real_recusado' and verificou == []
    out = capsys.readouterr()
    assert ('decisao=abortar motivo=real_recusado'
            in (out.out + out.err).splitlines())


def test_prova_sem_ordens_conta_nao_virtual(tmp_path, capsys):
    async def verifica_real(session):
        raise ContaNaoVirtual('sessao_virtual_nao_verificada')
    rc = portatil.main(_argv(tmp_path) + ['--prova-sem-ordens'],
                       verifica=verifica_real)
    assert rc == 'nao_virtual'
    out = capsys.readouterr()
    assert ('decisao=abortar motivo=nao_virtual'
            in (out.out + out.err).splitlines())


def test_prova_sem_ordens_inconclusiva_e_falha(tmp_path):
    async def verifica_erro(session):
        raise TimeoutError('fixture privada')
    rc = portatil.main(_argv(tmp_path) + ['--prova-sem-ordens'],
                       verifica=verifica_erro)
    assert rc == 'nao_confirmado'


def test_cli_real_prova_sem_ordens_com_real_ativo(tmp_path):
    real_config.ativar(1, None, 'CR999', root=tmp_path)
    r = subprocess.run(
        [sys.executable, 'scripts/longa_demo_portatil.py',
         '--runner-root', str(REPO), '--runner-commit', _head(),
         '--work-root', str(tmp_path), '--db-path', str(tmp_path / 'db.sqlite'),
         '--service', 'svc', '--username', 'usr', '--pin', 'VRTC123456',
         '--max-minutes', '52', '--stop-port', '49159', '--prova-sem-ordens'],
        cwd=str(REPO), capture_output=True, text=True, env=ENV)
    assert r.returncode == 1
    assert 'CR999' not in (r.stdout + r.stderr)


def _relogio(t0):
    r = {'t': t0}
    return (lambda: r['t']), (lambda s: r.__setitem__('t', r['t'] + s))


class _FilhoProva:
    def __init__(self, cmd, agora):
        self.cmd = cmd
        self.pid = 11
        self._handle = 0
        self.agora = agora
        self.terminado = False

    def poll(self):
        return 1 if self.terminado else 0  # prova sai na hora

    def terminate(self):
        self.terminado = True

    def wait(self, timeout=None):
        return 0


def test_dry_spawn_usa_mesma_maquina_com_prova_sem_ordens(tmp_path):
    agora, dormir = _relogio(5000.0)
    cmds = []

    def popen(cmd, cwd=None):
        cmds.append((agora(), cmd))
        return _FilhoProva(cmd, agora)

    rc, met = roteiro.spawn_padrao(
        runner_root='.', commit='c' * 40, work_root=str(tmp_path),
        db_path=str(tmp_path / 'db.sqlite'), service='s', username='u',
        pin='VRTC1', llm_service='l', llm_username='lu', stop_port=49999,
        agora=agora, dormir=dormir, popen=popen,
        minutos_parte=5, prova_sem_ordens=True)('DRY', 5000.0 + 3600 + 300)
    assert rc == 0
    assert cmds[0][0] == 5000.0 + 3600  # esperou o inicio absoluto
    assert '--prova-sem-ordens' in cmds[0][1]
    assert cmds[0][1][cmds[0][1].index('--max-minutes') + 1] == '5'  # contrato real


def _argv_orq(tmp_path):
    return ['--janela', '2027-01-12T00:15:00Z',
            '--runner-root', str(REPO), '--runner-commit', _head(),
            '--pacote-sha256', 'e' * 64,
            '--work-root', str(tmp_path),
            '--db-path', str(tmp_path / 'db.sqlite'),
            '--service', 'svc', '--username', 'usr', '--pin', 'VRTC123456',
            '--stop-port', '49160']


def test_orquestrador_dry_registra_duracao_real_e_db_nao_criado(tmp_path, capsys):
    rc = roteiro.main(_argv_orq(tmp_path) + ['--ensaio-spawn-min', '5'],
                      spawn=lambda *a: (0, {}), agora=1_800_000_000)
    out = capsys.readouterr().out
    assert rc == 0
    assert 'decisao=ensaio_spawn' in out and 'db_criado=False' in out
    assert 'sessao' not in out.split('db_criado')[0].replace('ensaio_spawn', '')


def test_orquestrador_dry_db_criado_e_falha_prova_nao_declara(tmp_path, capsys):
    import sqlite3
    conn = sqlite3.connect(tmp_path / 'db.sqlite')
    conn.execute('CREATE TABLE order_intents (state TEXT, settle_profit TEXT)')
    conn.commit()
    conn.close()
    rc = roteiro.main(_argv_orq(tmp_path) + ['--ensaio-spawn-min', '5'],
                      spawn=lambda *a: (0, {}), agora=1_800_000_000)
    out = capsys.readouterr().out
    assert rc == 1 and 'db_criado=True' in out


def test_orquestrador_dry_min_invalido_recusado(tmp_path):
    rc = roteiro.main(_argv_orq(tmp_path) + ['--ensaio-spawn-min', '0'],
                      spawn=lambda *a: (0, {}), agora=1_800_000_000)
    assert rc == 1


class _SessaoCompravel:
    """Sessao fake COM metodo de compra: prova que a guarda conta/impede."""
    def __init__(self, **kw):
        self.ordens = 0

    async def connect_and_verify(self):
        return {'environment': 'demo', 'account_type': 'demo',
                'verified': True, 'can_buy': False}

    async def close(self):
        return None

    async def buy(self, **kw):
        self.ordens += 1
        return {'contract_id': 1}


def test_prova_sem_ordens_conta_zero_e_exit_zero(tmp_path, capsys):
    async def verifica_ok(session):
        return None
    rc = portatil.main(_argv(tmp_path) + ['--prova-sem-ordens'],
                       verifica=verifica_ok,
                       session_cls=_SessaoCompravel)
    out = capsys.readouterr().out
    assert rc == 0 and 'ordens=0' in out and 'propostas=0' in out


def test_prova_sem_ordens_chamada_de_compra_vira_categoria(tmp_path, capsys):
    async def verifica_compradora(session):
        await session.buy(symbol='frxEURUSD')
    rc = portatil.main(_argv(tmp_path) + ['--prova-sem-ordens'],
                       verifica=verifica_compradora,
                       session_cls=_SessaoCompravel)
    out = capsys.readouterr().out
    assert rc == 'ordem_em_prova' and 'ordens=1' in out


def test_dry_grava_log_de_categorias(tmp_path):
    agora, dormir = _relogio(5000.0)
    log = tmp_path / 'ensaio-spawn.log'

    class FilhoComSaida(_FilhoProva):
        pass

    saidas = ['decisao=virtual ordens=0 propostas=0\n',
              'token=fixture_sem_forma secreto\n', 'livre texto qualquer\n']

    def popen(cmd, cwd=None, stdout=None, stderr=None, text=None):
        import io
        f = _FilhoProva(cmd, agora)
        f.stdout = io.StringIO(''.join(saidas))
        return f

    rc, met = roteiro.spawn_padrao(
        runner_root='.', commit='c' * 40, work_root=str(tmp_path),
        db_path=str(tmp_path / 'db.sqlite'), service='s', username='u',
        pin='VRTC1', llm_service='l', llm_username='lu', stop_port=49999,
        agora=agora, dormir=dormir, popen=popen,
        minutos_parte=5, prova_sem_ordens=True,
        log_categorias=log)('DRY', 5000.0 + 3600 + 300)
    assert rc == 0
    conteudo = log.read_text(encoding='utf-8')
    assert 'decisao=virtual' in conteudo
    assert 'fixture_sem_forma' not in conteudo and 'livre texto' not in conteudo
    # Prova do descarte: a linha suja casa com o padrao removido e SOME;
    # a posicao dela vira exatamente '[linha-descartada]'.
    linhas = conteudo.splitlines()
    assert linhas[1] == '[linha-descartada]' and linhas[2] == '[linha-descartada]'
    assert conteudo.count('[linha-descartada]') == 2


def test_prova_falha_apos_verificacao_se_ordem_foi_suprimida(tmp_path, capsys):
    async def verifica_supressora(session):
        try:
            await session.buy(symbol='frxEURUSD')
        except Exception:
            pass  # excecao suprimida pelo verificador
    rc = portatil.main(_argv(tmp_path) + ['--prova-sem-ordens'],
                       verifica=verifica_supressora,
                       session_cls=_SessaoCompravel)
    out = capsys.readouterr().out
    assert rc == 'ordem_em_prova' and 'ordens=1' in out


def test_dry_rc0_sem_linha_positiva_falha(tmp_path):
    agora, dormir = _relogio(5000.0)

    def popen(cmd, cwd=None, stdout=None, stderr=None, text=None):
        import io
        f = _FilhoProva(cmd, agora)
        f.stdout = io.StringIO('decisao=virtual\n')  # SEM ordens=0/propostas=0
        return f

    rc, met = roteiro.spawn_padrao(
        runner_root='.', commit='c' * 40, work_root=str(tmp_path),
        db_path=str(tmp_path / 'db.sqlite'), service='s', username='u',
        pin='VRTC1', llm_service='l', llm_username='lu', stop_port=49999,
        agora=agora, dormir=dormir, popen=popen,
        minutos_parte=5, prova_sem_ordens=True,
        log_categorias=tmp_path / 'ensaio-spawn.log')('DRY', 5000.0 + 3600 + 300)
    assert rc != 0


def test_e2e_cli_real_popen_contrato_inteiro_sem_credencial(tmp_path):
    """Orquestrador real (subprocesso) -> filho real (subprocesso) com
    fixture REAL ativa no work_root do dry: exit 1, categoria curta, log
    so com categorias e zero filho residual. Sem cofre nem credencial."""
    real_config.ativar(1, None, 'CR999', root=tmp_path)
    r = subprocess.run(
        [sys.executable, 'scripts/evidencia_harness/longa_demo_windows.py',
         '--janela', '2027-01-12T00:15:00Z',
         '--runner-root', str(REPO), '--runner-commit', _head(),
         '--pacote-sha256', 'e' * 64,
         '--work-root', str(tmp_path), '--db-path', str(tmp_path / 'db.sqlite'),
         '--service', 'svc', '--username', 'usr', '--pin', 'VRTC123456',
         '--stop-port', '49164', '--ensaio-spawn-min', '1'],
        cwd=str(REPO), capture_output=True, text=True, env=ENV, timeout=180)
    assert r.returncode == 1
    # a trava de REAL e o PRIMEIRISSIMO passo do orquestrador (ordem do
    # dono): linha exata no stderr, sem spawn nem filho
    assert ('decisao=abortar motivo=real_recusado'
            in r.stderr.splitlines())
    assert 'CR999' not in (r.stdout + r.stderr)
    assert 'ModuleNotFoundError' not in (r.stdout + r.stderr)
    assert 'ImportError' not in (r.stdout + r.stderr)
    log = tmp_path / 'ensaio-spawn.log'
    if log.exists():
        for linha in log.read_text(encoding='utf-8').splitlines():
            assert linha == '[linha-descartada]' or '=' in linha.replace(' ', '')
    assert not (tmp_path / 'db.sqlite').exists()


def test_filtro_log_allowlist_exata():
    grava = roteiro._linha_permitida
    assert grava('decisao=ensaio_spawn resultado=0 duracao_real_s=4.8 db_criado=False encerramento=ok')
    assert grava('prova_sem_ordens=virtual ordens=0 propostas=0')
    assert grava('decisao=abortar motivo=nao_virtual encerramento=ok')
    assert not grava('token=fixture_sem_forma')
    assert not grava('path=C:/Users/x')
    assert not grava('decisao=virtual_mas_mentira')
    assert not grava('resultado=abc')
    assert not grava('motivo=injetado_fora_da_lista')
    assert not grava('duracao_real_s=4.8; rm -rf /')


def test_trava_real_primeiro_passo_do_orquestrador(tmp_path, capsys):
    # Ordem do dono: a checagem de REAL e o PRIMEIRISSIMO passo — antes de
    # janela, env, commit e cofre. Janela lixo + commit zerado + confere e
    # spawn PROIBIDOS de rodar: a linha exata e a de REAL.
    real_config.ativar(1, None, 'CR999', root=tmp_path)

    def proibido():
        raise AssertionError('confere chamado antes da trava REAL')

    def spawn_proibido(*a, **k):
        raise AssertionError('spawn chamado com REAL ativo')

    rc = roteiro.main(
        ['--janela', 'lixo', '--runner-root', str(REPO),
         '--runner-commit', '0' * 40, '--pacote-sha256', 'e' * 64,
         '--work-root', str(tmp_path),
         '--db-path', str(tmp_path / 'db.sqlite'),
         '--service', 'svc', '--username', 'usr', '--pin', 'VRTC123456',
         '--stop-port', '49160', '--ensaio-spawn-min', '5'],
        confere=proibido, spawn=spawn_proibido, agora=1_800_000_000)
    err = capsys.readouterr().err
    assert rc == 1
    assert 'decisao=abortar motivo=real_recusado' in err.splitlines()
    # aceite do dry (ordem do dono): a linha fica GRAVADA no spawn log,
    # com o sha do pacote na 1a linha amarrando prova e build
    linhas = (tmp_path / 'ensaio-spawn.log').read_text(
        encoding='utf-8').splitlines()
    assert linhas[0] == 'pacote_sha256=' + 'e' * 64
    assert 'decisao=abortar motivo=real_recusado' in linhas


def test_mem_cpu_windows_resolve_prefixo_k32(tmp_path):
    # kernel32 SEM o nome classico (GetProcessMemoryInfo) mas COM o
    # prefixo K32 (Windows moderno): resolve pelo prefixo, nunca quebra.
    import ctypes
    from ctypes import wintypes

    class PMC(ctypes.Structure):
        _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD),
                    ('PeakWorkingSetSize', ctypes.c_size_t),
                    ('WorkingSetSize', ctypes.c_size_t),
                    ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
                    ('PagefileUsage', ctypes.c_size_t),
                    ('PeakPagefileUsage', ctypes.c_size_t)]

    class FT(ctypes.Structure):
        _fields_ = [('a', wintypes.DWORD), ('b', wintypes.DWORD)]

    pmc = PMC()
    pmc.cb = ctypes.sizeof(PMC)
    pmc.PeakWorkingSetSize = 300 * 1048576
    cemns = 25 * 10_000_000

    class K32Falso:
        @staticmethod
        def K32GetProcessMemoryInfo(handle, p_out, cb):
            ctypes.memmove(p_out, ctypes.addressof(pmc), cb)
            return 1

        @staticmethod
        def GetProcessTimes(handle, c, e, k, u):
            alvo = FT()
            alvo.a = cemns & 0xFFFFFFFF
            alvo.b = (cemns >> 32) & 0xFFFFFFFF
            ctypes.memmove(k, ctypes.addressof(alvo), ctypes.sizeof(FT))
            return 1

    ram, cpu = roteiro._mem_cpu_windows(4321, 999, k32=K32Falso)
    assert ram == 300.0 and cpu == 25.0


def test_mem_cpu_windows_sem_api_conhecida_omite_metrica():
    # Nem nome classico, nem prefixo K32, nem psapi: (None, None) —
    # metrica omitida, NUNCA excecao subindo para o spawn.
    class K32Vazio:
        pass

    ram, cpu = roteiro._mem_cpu_windows(4321, 999, k32=K32Vazio)
    assert (ram, cpu) == (None, None)


class _FilhoLinha:
    def __init__(self, linha, rc_final=1):
        import io
        self.pid = 11
        self._handle = 0
        self._polls = 0
        self._rc = rc_final
        self.stdout = io.StringIO(linha + '\n')

    def poll(self):
        self._polls += 1
        return None if self._polls == 1 else self._rc

    def terminate(self):
        self._polls = 99

    def kill(self):
        self._polls = 99

    def wait(self, timeout=None):
        return self._rc


def test_amostragem_quebrada_nao_derruba_a_prova(tmp_path, capsys):
    # AttributeError na amostragem (API de RAM/CPU ausente no Windows):
    # metrica omitida e a prova segue ate o fim — amostragem NUNCA derruba.
    agora, dormir = _relogio(5000.0)

    def mem_cpu_quebrada(pid, handle=None):
        raise AttributeError('GetProcessMemoryInfo')

    def popen(cmd, cwd=None, **_saida):
        return _FilhoLinha('prova_sem_ordens=virtual ordens=0 propostas=0',
                           rc_final=0)

    log = tmp_path / 'ensaio-spawn.log'
    rc, met = roteiro.spawn_padrao(
        runner_root='.', commit='c' * 40, work_root=str(tmp_path),
        db_path=str(tmp_path / 'db.sqlite'), service='s', username='u',
        pin='VRTC1', llm_service='l', llm_username='lu', stop_port=49999,
        agora=agora, dormir=dormir, popen=popen,
        mem_cpu=mem_cpu_quebrada,
        minutos_parte=5, prova_sem_ordens=True,
        log_categorias=log)('DRY', 5000.0 + 300)
    assert rc == 0
    assert 'ram_pico_mb' not in met and 'cpu_pico_pct' not in met
    # loga SO a categoria, uma unica vez (sem valores da excecao)
    err = capsys.readouterr().err
    assert err.count('amostra=omitida motivo=api_ausente') == 1
    assert 'GetProcessMemoryInfo' not in err
    assert ('prova_sem_ordens=virtual ordens=0 propostas=0'
            in log.read_text().splitlines())


def test_log_resumido_gravado_mesmo_em_aborto_do_pai(tmp_path):
    # Ordem do dono: o log de spawn sai num FINALLY — mesmo o pai morrendo
    # no meio da prova, o resumo do filho fica gravado (e a categoria da
    # excecao vai para o stderr, sem valores).
    import pytest as _pt
    agora, _ = _relogio(5000.0)

    def dormir_quebrado(segundos):
        raise RuntimeError('relogio_quebrou')

    def popen(cmd, cwd=None, **_saida):
        return _FilhoLinha('decisao=abortar motivo=real_recusado')

    log = tmp_path / 'ensaio-spawn.log'
    with _pt.raises(RuntimeError, match='relogio_quebrou'):
        roteiro.spawn_padrao(
            runner_root='.', commit='c' * 40, work_root=str(tmp_path),
            db_path=str(tmp_path / 'db.sqlite'), service='s', username='u',
            pin='VRTC1', llm_service='l', llm_username='lu', stop_port=49999,
            agora=agora, dormir=dormir_quebrado, popen=popen,
            minutos_parte=5, prova_sem_ordens=True,
            log_categorias=log)('DRY', 5000.0 + 300)
    assert ('decisao=abortar motivo=real_recusado'
            in log.read_text().splitlines())


def test_filtro_aceita_pacote_sha256_hex64():
    grava = roteiro._linha_permitida
    assert grava('pacote_sha256=' + 'f' * 64)
    assert not grava('pacote_sha256=curto')
    assert not grava('pacote_sha256=' + 'f' * 63)
    assert not grava('pacote_sha256=' + 'F' * 64)  # so hex minusculo


def test_log_do_dry_amarrado_ao_pacote(tmp_path):
    # Dica do dono: o sha do pacote vai para a 1a linha do MESMO log do
    # spawn, amarrando prova e build — no caminho feliz e em aborto do pai.
    agora, dormir = _relogio(5000.0)

    def popen(cmd, cwd=None, **_saida):
        return _FilhoLinha('prova_sem_ordens=virtual ordens=0 propostas=0',
                           rc_final=0)

    log = tmp_path / 'ensaio-spawn.log'
    rc, met = roteiro.spawn_padrao(
        runner_root='.', commit='c' * 40, work_root=str(tmp_path),
        db_path=str(tmp_path / 'db.sqlite'), service='s', username='u',
        pin='VRTC1', llm_service='l', llm_username='lu', stop_port=49999,
        agora=agora, dormir=dormir, popen=popen,
        minutos_parte=5, prova_sem_ordens=True,
        log_categorias=log,
        log_prefixo='pacote_sha256=' + 'a' * 64)('DRY', 5000.0 + 300)
    assert rc == 0
    linhas = log.read_text().splitlines()
    assert linhas[0] == 'pacote_sha256=' + 'a' * 64
    assert 'prova_sem_ordens=virtual ordens=0 propostas=0' in linhas
