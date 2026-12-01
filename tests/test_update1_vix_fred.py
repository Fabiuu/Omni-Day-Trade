# update1 (decisão registrada): VIX do motor via FRED VIXCLS - os termos da
# CBOE (revisao 2026-11-30, registrada no docstring de fontes_trilhob) NAO
# permitem uso automatizado por terceiros. Parser novo, estrito e offline:
# falha fechado fora do esperado, nunca inventa valor. O parser CBOE
# (parse_vix_csv) e seus testes antigos ficam byte-identicos.
import time

import pytest

from engine.data.fontes_trilhob import (
    ATTRIB_FRED, POLICY_FRED_VIX, parse_vix_fred,
)

NOW = int(time.time())
D1, D2, D3 = '2026-11-24', '2026-11-25', '2026-11-27'


def _csv(header='observation_date,VIXCLS', rows=None):
    rows = rows if rows is not None else [
        f'{D1},18.10', f'{D2},.', f'{D3},17.55']
    return header + '\n' + '\n'.join(rows) + '\n'


def _agora_para(dias):
    # now 1 dia apos o ultimo rotulo: todos os rotulos dentro do TTL
    import calendar
    import datetime as dt
    base = dt.datetime.strptime(D3, '%Y-%m-%d').replace(
        tzinfo=dt.timezone.utc)
    return calendar.timegm((base + dt.timedelta(days=dias)).timetuple())


def test_parse_ok_pula_ponto_e_rotula_periodo():
    out = parse_vix_fred(_csv(), _agora_para(1))
    assert [p for _, p in out] == [D1, D3]  # '.' ignorado
    m, periodo = out[-1]
    # simbolo segue 'VIX' (instrumento); a serie VIXCLS vai na atribuicao
    assert (m.source, m.symbol, m.metric) == ('FRED', 'VIX', 'close')
    assert m.value == 17.55 and m.unit == 'index_points'
    assert periodo == D3
    assert m.attribution == ATTRIB_FRED and 'fred' in POLICY_FRED_VIX.lower()


def test_cabecalho_legado_date_aceito():
    out = parse_vix_fred(_csv(header='DATE,VIXCLS'), _agora_para(1))
    assert out[-1][0].value == 17.55


def test_max_rows_limita_janela():
    out = parse_vix_fred(_csv(), _agora_para(1), max_rows=1)
    assert len(out) == 1 and out[0][1] == D3


def test_falha_fechado_fora_do_esperado():
    agora = _agora_para(1)
    with pytest.raises(ValueError):
        parse_vix_fred('DATE,OPEN,HIGH,LOW,CLOSE\n11/27/2026,1,1,1,1\n', agora)
    with pytest.raises(ValueError):  # so '.' = sem dado valido
        parse_vix_fred(_csv(rows=[f'{D1},.']), agora)
    with pytest.raises(ValueError):
        parse_vix_fred(_csv(rows=['27/11/2026,17.5']), agora)
    with pytest.raises(ValueError):
        parse_vix_fred(_csv(rows=[f'{D3},abc']), agora)
    with pytest.raises(ValueError):
        parse_vix_fred(123, agora)  # tipo errado
    with pytest.raises(ValueError):
        parse_vix_fred(_csv(), agora, max_rows=0)
    with pytest.raises(ValueError):
        parse_vix_fred(_csv(), agora, max_rows=31)


def test_tamanho_limitado():
    with pytest.raises(ValueError):
        parse_vix_fred('observation_date,VIXCLS\n' + '2026-11-27,1\n' * 900000,
                       _agora_para(1))
