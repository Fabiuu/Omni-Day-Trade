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
    assert 'resultado=1' in r.stdout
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
