"""issue 70 fatia 2b (metade launcher): manual_review_unknown (rc 3 com
intents unknown/uncertain) bloqueia SO O PAR em vez de derrubar o
sistema; bought_unrecorded segue HALT. Limites do dono: 3+ pares
bloqueados ou o MESMO par 2x no dia = HALT geral; desbloqueio SO por
reconciliacao provada (o intent sai de unknown/uncertain), NUNCA por
tempo. O runner recebe o universo sem os pares bloqueados via
--excluir-symbols (flag ADITIVA; sem ela o argv fica byte-identico).
"""
import json
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

import scripts.aceite_1_live_demo as runner  # noqa: E402
from scripts.launcher_demo_continuo import argv_runner  # noqa: E402
from scripts.runner_watchdog import _intents_pendentes  # noqa: E402
from test_launcher_demo_continuo import (  # noqa: E402
    Relogio, _cfg, _loop, _para_apos)
from scripts.launcher_demo_continuo import sentinela_presente  # noqa: E402

CONTA = 'VRTC123456'  # forma valida de loginid demo (NUNCA conta real)


def _mkdb(path, rows):
    """order_intents minima: (idempotency_key, scope, state, contract_id,
    created_ms)."""
    conn = sqlite3.connect(str(path))
    conn.execute('DROP TABLE IF EXISTS order_intents')
    conn.execute('CREATE TABLE order_intents('
                 'idempotency_key TEXT, scope TEXT, state TEXT,'
                 ' contract_id INTEGER, created_ms INTEGER)')
    for i, (symbol, state, cid) in enumerate(rows):
        scope = None if symbol is None else '%s:forex:%s' % (CONTA, symbol)
        conn.execute('INSERT INTO order_intents VALUES(?,?,?,?,?)',
                     ('k%d' % i, scope, state, cid, 1000000))
    conn.commit()
    conn.close()


def _eventos(cfg):
    arq = Path(cfg.work_root) / 'launcher-continuo.jsonl'
    if not arq.exists():
        return []
    return [json.loads(ln) for ln in arq.read_text(encoding='utf-8')
            .splitlines() if ln.strip().startswith('{')]


class SpawnRc:
    """Spawn falso que devolve os rc programados, registra o
    excluir_pares do cfg do episodio e roda um gancho entre chamadas."""

    def __init__(self, relogio, rcs, gancho=None):
        self.relogio = relogio
        self.rcs = list(rcs)
        self.gancho = gancho
        self.chamadas = []
        self.exclusoes = []

    def __call__(self, cfg, borda):
        self.chamadas.append(borda)
        self.exclusoes.append(frozenset(getattr(cfg, 'excluir_pares', ())))
        if self.gancho is not None:
            self.gancho(len(self.chamadas))
        rc = self.rcs.pop(0) if self.rcs else 0
        return type('RC', (), {'returncode': rc})()


def test_rc3_unknown_bloqueia_so_o_par(tmp_path):
    cfg = _cfg(tmp_path)
    _mkdb(tmp_path / 'db.sqlite', [])

    def bloqueia_durante_episodio(n):
        if n == 1:
            # O recibo se perde DURANTE o episodio 1 (a intent fica
            # unknown): o rc 3 bloqueia so o par a partir do proximo.
            _mkdb(tmp_path / 'db.sqlite',
                  [('frxGBPNZD', 'unknown', None)])

    relogio = Relogio(1000000.0)
    spawn = SpawnRc(relogio, [3, 0], gancho=bloqueia_durante_episodio)
    d, motivo = _loop(cfg, relogio, spawn,
                      sentinela=_para_apos(2, spawn,
                                           Path(cfg.work_root)))
    assert (d, motivo) == ('stop', 'STOP_DONO'), (d, motivo)
    assert len(spawn.chamadas) == 2
    # O episodio seguinte spawna SEM o par bloqueado; NUNCA halt.
    assert spawn.exclusoes[0] == frozenset()
    assert spawn.exclusoes[1] == frozenset({'frxGBPNZD'})
    evs = _eventos(cfg)
    bloqueio = [e for e in evs
                if e.get('evento') == 'par_bloqueado_manual_review']
    assert len(bloqueio) == 1 and bloqueio[0]['pares'] == ['frxGBPNZD']
    assert not (Path(cfg.work_root) / 'HALT_SISTEMA').exists()


def test_rc3_com_bought_unrecorded_mantem_halt(tmp_path):
    cfg = _cfg(tmp_path)
    _mkdb(tmp_path / 'db.sqlite', [('frxGBPNZD', 'bought_unrecorded', 804),
                                   ('frxEURUSD', 'unknown', None)])
    relogio = Relogio(1000000.0)
    spawn = SpawnRc(relogio, [3])
    d, motivo = _loop(cfg, relogio, spawn,
                      sentinela=_para_apos(9, spawn, Path(cfg.work_root)))
    assert (d, motivo) == ('halt', 'rc_manual_review'), (d, motivo)


def test_rc3_sem_intent_pendente_mantem_halt(tmp_path):
    # rc 3 com DB limpo: divergencia SEM par a bloquear = halt como hoje.
    cfg = _cfg(tmp_path)
    _mkdb(tmp_path / 'db.sqlite', [])
    relogio = Relogio(1000000.0)
    spawn = SpawnRc(relogio, [3])
    d, motivo = _loop(cfg, relogio, spawn,
                      sentinela=_para_apos(9, spawn, Path(cfg.work_root)))
    assert (d, motivo) == ('halt', 'rc_manual_review'), (d, motivo)


def test_3_pares_bloqueados_vira_halt_geral(tmp_path):
    cfg = _cfg(tmp_path)
    _mkdb(tmp_path / 'db.sqlite', [('frxGBPNZD', 'unknown', None),
                                   ('frxEURCAD', 'unknown', None),
                                   ('frxAUDJPY', 'uncertain', None)])
    relogio = Relogio(1000000.0)
    spawn = SpawnRc(relogio, [3])
    d, motivo = _loop(cfg, relogio, spawn,
                      sentinela=_para_apos(9, spawn, Path(cfg.work_root)))
    assert (d, motivo) == ('halt', 'pares_bloqueados_limite'), (d, motivo)


def test_mesmo_par_2x_no_dia_vira_halt_geral(tmp_path):
    cfg = _cfg(tmp_path)
    db = tmp_path / 'db.sqlite'
    _mkdb(db, [('frxGBPNZD', 'unknown', None)])

    relogio = Relogio(1000000.0)

    def rebloqueia(n):
        # O par bloqueia DE NOVO no MESMO dia durante o episodio 2
        # (depois de reconciliado): a 2a contagem acontece no refresh do
        # spawn 3 e vira HALT geral (limite do dono).
        if n == 2:
            conn = sqlite3.connect(str(db))
            conn.execute('INSERT INTO order_intents VALUES(?,?,?,?,?)',
                         ('k9', '%s:forex:frxGBPNZD' % CONTA, 'unknown',
                          None, 1000001))
            conn.commit()
            conn.close()

    spawn = SpawnRc(relogio, [3, 3], gancho=rebloqueia)

    def sentinela_reconcilia(_w):
        # O dono reconcilia (o intent sai de unknown) entre os episodios
        # 1 e 2; a saida do bloqueio e observada no refresh do spawn 2.
        if len(spawn.chamadas) == 1:
            conn = sqlite3.connect(str(db))
            conn.execute("DELETE FROM order_intents"
                         " WHERE state='unknown'")
            conn.commit()
            conn.close()
        return sentinela_presente(str(Path(cfg.work_root)))

    d, motivo = _loop(cfg, relogio, spawn, sentinela=sentinela_reconcilia)
    assert (d, motivo) == ('halt', 'par_bloqueado_2x_dia'), (d, motivo)


def test_halt_diario_nao_le_contagem_posterior_ao_disparo(tmp_path):
    from engine.application.forex_demo_relay import montar_status
    from scripts.launcher_demo_continuo import _grava_estado

    cfg = _cfg(tmp_path)
    _mkdb(tmp_path / 'db.sqlite', [])
    relogio = Relogio(1000000.0)
    work = Path(cfg.work_root)
    _grava_estado(cfg, {'ultimo_terminal': 0, 'bloqueios_dia': {
        'dia': time.strftime('%Y-%m-%d', time.localtime(relogio.agora())),
        'pares': {'frxEURUSD': 2, 'frxGBPNZD': None}, 'pendentes': [],
    }})
    spawn = SpawnRc(relogio, [3])
    assert _loop(cfg, relogio, spawn) == ('halt', 'par_bloqueado_2x_dia')
    assert spawn.chamadas == []
    assert montar_status(work)['halt_details'] == {
        'valor': 2, 'limite': 2, 'unidade': 'bloqueios_no_dia',
    }


def test_tempo_sozinho_nunca_desbloqueia(tmp_path):
    cfg = _cfg(tmp_path)
    _mkdb(tmp_path / 'db.sqlite', [('frxGBPNZD', 'unknown', None)])

    def pula_um_dia(n):
        if n == 1:
            relogio.t[0] += 90000  # >24h sem reconciliar: NADA muda

    relogio = Relogio(1000000.0)
    spawn = SpawnRc(relogio, [3, 0], gancho=pula_um_dia)
    d, motivo = _loop(cfg, relogio, spawn,
                      sentinela=_para_apos(2, spawn, Path(cfg.work_root)))
    assert (d, motivo) == ('stop', 'STOP_DONO'), (d, motivo)
    # Dia virou, o contador diario resetou, mas o par SEGUE excluido:
    # desbloqueio so por reconciliacao provada (o intent ainda e unknown).
    assert spawn.exclusoes[1] == frozenset({'frxGBPNZD'})


def test_argv_runner_excluir_symbols_aditivo(tmp_path):
    cfg = _cfg(tmp_path, excluir_pares=('frxGBPNZD',))
    argv = argv_runner(cfg)
    i = argv.index('--excluir-symbols')
    assert argv[i + 1] == 'frxGBPNZD'
    assert '--universo-forex-25' in argv
    # Sem bloqueado: byte-identico (a flag NAO aparece).
    assert '--excluir-symbols' not in argv_runner(_cfg(tmp_path))


def test_runner_symbols_exclui_do_universo_25():
    args = type('A', (), {'symbols': None, 'universo_forex_25': True,
                          'synthetic_r100': False,
                          'excluir_symbols': 'frxGBPNZD'})()
    out = runner._runner_symbols(args)
    assert len(out) == 24 and 'frxGBPNZD' not in out


def test_runner_symbols_exclusao_fora_do_universo_falha_alto():
    args = type('A', (), {'symbols': None, 'universo_forex_25': True,
                          'synthetic_r100': False,
                          'excluir_symbols': 'frxXXXXXX'})()
    with pytest.raises(SystemExit):
        runner._runner_symbols(args)


def test_runner_symbols_excluir_tudo_falha_alto():
    from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
    args = type('A', (), {'symbols': None, 'universo_forex_25': True,
                          'synthetic_r100': False,
                          'excluir_symbols': ','.join(
                              sorted(FOREX_UNIVERSE_20261112))})()
    with pytest.raises(SystemExit):
        runner._runner_symbols(args)


def test_runner_symbols_sem_flag_byte_identico():
    args = type('A', (), {'symbols': None, 'universo_forex_25': True,
                          'synthetic_r100': False,
                          'excluir_symbols': None})()
    assert len(runner._runner_symbols(args)) == 25


def test_watchdog_unknown_uncertain_bloqueiam_relaunch(tmp_path):
    # Fail-closed preservado (suite v22w): unknown/uncertain pendentes
    # bloqueiam o relaunch no watchdog (rc 3); o launcher entao bloqueia
    # SO o par. O comportamento antigo NAO muda aqui.
    _mkdb(tmp_path / 'db.sqlite', [('frxGBPNZD', 'unknown', None),
                                   ('frxEURCAD', 'uncertain', None)])
    assert _intents_pendentes(str(tmp_path / 'db.sqlite')) is True


def test_watchdog_bought_unrecorded_bloqueia_relaunch(tmp_path):
    _mkdb(tmp_path / 'db.sqlite', [('frxGBPNZD', 'bought_unrecorded', 804)])
    assert _intents_pendentes(str(tmp_path / 'db.sqlite')) is True
