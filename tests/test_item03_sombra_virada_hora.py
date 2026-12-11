from datetime import datetime, timezone

from engine.data import journal_ops, sombra_estado
from tests.test_fiacao_item3_10_sombra import _candidatos, runner


def test_sombra_na_virada_brt_nao_vaza_e_nao_veta(tmp_path, monkeypatch):
    # 02:59:59 UTC -> 23:59:59 BRT, com a hora injetada no runner.
    antes = int(datetime(2026, 12, 8, 2, 59, 59, tzinfo=timezone.utc).timestamp())
    depois = antes + 1
    pares = ['frxAUDJPY', 'frxEURUSD']
    base = {'decided_at': antes, 'symbol': pares[1], 'direction': 'CALL',
            'confidence': .7, 'conta': 'demo', 'origem': 'normal'}
    ops = ([dict(base, result='loss', profit=-1.0)] * 25
           + [dict(base, result='win', profit=.82)] * 5)
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '1')
    monkeypatch.setattr(runner, '_candidatos_universo', _candidatos)
    monkeypatch.setattr(journal_ops, 'ops_liquidadas', lambda conn: ops)

    def roda(epoch):
        eventos = []
        ordem = runner._ordem_pares_com_fallback(
            pares, {}, utc=lambda: epoch, monotonic=lambda: 0.0,
            work_root=tmp_path, conn=object(), log_cycle=lambda **e: eventos.append(e))
        marcas = [e['par_hora_sombra_marcados'] for e in eventos
                  if 'par_hora_sombra_marcados' in e]
        return ordem, marcas

    assert roda(antes) == (pares, [1])
    salvo = sombra_estado.carregar(str(tmp_path))
    assert salvo['par_hora']
    assert roda(depois) == (pares, [0])
    atual = sombra_estado.carregar(str(tmp_path))
    assert atual['par_hora'] == salvo['par_hora']
    assert atual['atualizado_em'] == depois


def test_sombra_da_hora_nova_aparece_quando_amostra_qualifica(tmp_path, monkeypatch):
    meia_noite = int(datetime(2026, 12, 8, 3, 0, tzinfo=timezone.utc).timestamp())
    pares = ['frxAUDJPY', 'frxEURUSD']
    ops = []
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '1')
    monkeypatch.setattr(runner, '_candidatos_universo', _candidatos)
    monkeypatch.setattr(journal_ops, 'ops_liquidadas', lambda conn: list(ops))

    def roda(epoch):
        marcas = []
        ordem = runner._ordem_pares_com_fallback(
            pares, {}, utc=lambda: epoch, monotonic=lambda: 0.0,
            work_root=tmp_path, conn=object(), log_cycle=lambda **e: marcas.append(e))
        assert ordem == pares
        return [e['par_hora_sombra_marcados'] for e in marcas
                if 'par_hora_sombra_marcados' in e]

    # Horas BRT e UTC divergem. Uma amostra na hora 00 BRT nao se
    # aplica no ultimo segundo do dia anterior, mesmo na mesma data UTC.
    def amostra(epoch):
        base = {'decided_at': epoch, 'symbol': pares[1], 'direction': 'CALL',
                'confidence': .7, 'conta': 'demo', 'origem': 'normal'}
        return ([dict(base, result='loss', profit=-1.0)] * 25
                + [dict(base, result='win', profit=.82)] * 5)

    ops.extend(amostra(meia_noite - 24 * 3600))
    assert roda(meia_noite - 1) == [0]
    assert roda(meia_noite) == [1]  # Hora nova vale ja no segundo 00.
    assert roda(meia_noite + 1) == [1]
    estado = sombra_estado.carregar(str(tmp_path))['par_hora']
    assert set(estado) == {'frxEURUSD|00'}  # Nao e hora 03 de UTC.


def test_virada_do_dia_utc_nao_usa_o_balde_da_meia_noite_brt(tmp_path, monkeypatch):
    meia_noite_utc = int(datetime(2026, 12, 8, 0, 0, tzinfo=timezone.utc).timestamp())
    pares = ['frxAUDJPY', 'frxEURUSD']
    base = {'decided_at': meia_noite_utc - 1, 'symbol': pares[1],
            'direction': 'CALL', 'confidence': .7, 'conta': 'demo', 'origem': 'normal'}
    ops = ([dict(base, result='loss', profit=-1.0)] * 25
           + [dict(base, result='win', profit=.82)] * 5)
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '1')
    monkeypatch.setattr(runner, '_candidatos_universo', _candidatos)
    monkeypatch.setattr(journal_ops, 'ops_liquidadas', lambda conn: ops)
    for epoch, esperada in ((meia_noite_utc - 1, [1]), (meia_noite_utc, [0])):
        eventos = []
        ordem = runner._ordem_pares_com_fallback(
            pares, {}, utc=lambda: epoch, monotonic=lambda: 0.0,
            work_root=tmp_path, conn=object(), log_cycle=lambda **e: eventos.append(e))
        assert ordem == pares
        assert [e['par_hora_sombra_marcados'] for e in eventos
                if 'par_hora_sombra_marcados' in e] == esperada
    estado = sombra_estado.carregar(str(tmp_path))['par_hora']
    assert set(estado) == {'frxEURUSD|20'}  # 23:59:59 UTC = 20:59:59 BRT.
