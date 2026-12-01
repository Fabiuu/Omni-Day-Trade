# v22w (Driver 23:45, repro acf388d4; decisão registrada + 23:46:28): o DRY
# do 7fe0ddc morreu com ValueError verified_dot_pair_scopes_required
# porque a selecao passou so {frxEURUSD} e o default forex exigia o
# conjunto completo. Agora: subconjunto nao-vazio de VALID_SYMBOLS e
# aceito (risk context = universo carregado pelo seletor); vazio, par
# fora de VALID_SYMBOLS, escopo malformado e conta mista seguem
# levantando. Regressao com os valores exatos da repro do Driver.
import sqlite3
import time

import pytest

from engine.execution.executor import install_intent_schema
from engine.risk.forex_persistent_session import load_or_create_risk_context


def _db(tmp_path):
    c = sqlite3.connect(str(tmp_path / 'risk.sqlite'), isolation_level=None)
    install_intent_schema(c)
    return c


def _scope(pair, conta='0' * 32):
    return 'dot-' + conta + ':forex:' + pair


def test_subconjunto_so_par_operado_nao_levanta_repro_driver(tmp_path):
    # Valores exatos da repro local do Driver (7fe0ddc, borda 23:45):
    # pair_scopes={'frxEURUSD': 'dot-000...:forex:frxEURUSD'} e
    # extra_symbols=None. Antes: ValueError fatal; agora: ctx criado.
    c = _db(tmp_path)
    ctx = load_or_create_risk_context(
        c, pair_scopes={'frxEURUSD': _scope('frxEURUSD')},
        now_ms=int(time.time() * 1000), extra_symbols=None)
    assert dict(ctx.pair_scopes) == {'frxEURUSD': _scope('frxEURUSD')}
    # Reabertura com o MESMO subconjunto restaura o contexto (binding
    # estavel enquanto o universo carregado nao muda).
    ctx2 = load_or_create_risk_context(
        c, pair_scopes={'frxEURUSD': _scope('frxEURUSD')},
        now_ms=int(time.time() * 1000) + 1000, extra_symbols=None)
    assert ctx2.control_session_id == ctx.control_session_id
    c.close()


def test_subconjunto_dois_pares_aceito(tmp_path):
    c = _db(tmp_path)
    ctx = load_or_create_risk_context(
        c, pair_scopes={p: _scope(p) for p in ('frxEURUSD', 'frxUSDJPY')},
        now_ms=int(time.time() * 1000), extra_symbols=None)
    assert len(ctx.pair_scopes) == 2
    c.close()


@pytest.mark.parametrize('pairs', [
    {},
    {'frxAUDCAD': _scope('frxAUDCAD')},
    {'frxEURUSD': 'vrtc-legacy'},
], ids=['vazio', 'par_fora_do_universo', 'escopo_malformado'])
def test_subconjunto_invalido_segue_recusado(tmp_path, pairs):
    c = _db(tmp_path)
    with pytest.raises(ValueError, match='verified_dot_pair_scopes_required'):
        load_or_create_risk_context(
            c, pair_scopes=pairs, now_ms=int(time.time() * 1000),
            extra_symbols=None)
    c.close()


def test_conta_mista_segue_recusada(tmp_path):
    c = _db(tmp_path)
    with pytest.raises(ValueError, match='mixed_account_scopes'):
        load_or_create_risk_context(
            c, pair_scopes={'frxEURUSD': _scope('frxEURUSD'),
                            'frxGBPUSD': _scope('frxGBPUSD', conta='1' * 32)},
            now_ms=int(time.time() * 1000), extra_symbols=None)
    c.close()
