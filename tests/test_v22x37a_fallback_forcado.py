# v22x37a FALLBACK_FORCADO (decisão registrada): a regra da DEMO e
# entrar em TODA borda. Esgotado o ranking sem entrada: melhor par
# com voto da borda; sem voto, EURUSD na direcao do ultimo candle
# fechado. Convencao do test_v22x4 (helpers puros do runner).
import scripts.aceite_1_live_demo as runner


class _Candle:

    def __init__(self, open_, close):
        self.open = open_
        self.close = close


class _Batch:

    def __init__(self, closed):
        self.closed = closed


def _ap(direction='CALL'):
    return {'direction': direction,
            'collected': {'records': {}},
            'selection': object()}


def test_melhor_par_com_voto_na_ordem_do_ranking():
    aprov = {'frxGBPUSD': _ap('PUT'), 'frxEURUSD': _ap('CALL')}
    esc = runner._escolhe_candidato_fallback(
        ['frxEURUSD', 'frxGBPUSD'], aprov)
    assert esc[0] == 'frxEURUSD' and esc[1] == 'CALL'
    assert esc[2] is aprov['frxEURUSD']['collected']
    assert esc[3] is aprov['frxEURUSD']['selection']
    assert esc[4] == 'voto_borda'


def test_ordem_do_ranking_manda_nao_a_do_dict():
    aprov = {'frxGBPUSD': _ap('PUT'), 'frxEURUSD': _ap('CALL')}
    esc = runner._escolhe_candidato_fallback(
        ['frxGBPUSD', 'frxEURUSD'], aprov)
    assert esc[0] == 'frxGBPUSD' and esc[1] == 'PUT'


def test_par_sem_aprovacao_e_ignorado():
    aprov = {'frxGBPUSD': _ap('PUT')}
    esc = runner._escolhe_candidato_fallback(
        ['frxEURUSD', 'frxGBPUSD'], aprov)
    assert esc[0] == 'frxGBPUSD'


def test_sem_aprovado_retorna_none():
    assert runner._escolhe_candidato_fallback(['frxEURUSD'], {}) is None
    assert runner._escolhe_candidato_fallback([], None) is None
    assert runner._escolhe_candidato_fallback(None, None) is None


def test_par_eurusd_case_e_prefixo():
    assert runner._par_eurusd(['frxEURUSD', 'frxGBPUSD']) == 'frxEURUSD'
    assert runner._par_eurusd(['OTC_EURUSD']) == 'OTC_EURUSD'
    assert runner._par_eurusd(['eurusd']) == 'eurusd'
    assert runner._par_eurusd(['frxGBPUSD', 'frxUSDJPY']) is None
    assert runner._par_eurusd(None) is None


def test_direcao_ultimo_candle_fechado():
    snap = {'candle_batch': _Batch([_Candle(1.0, 1.1)])}
    assert runner._lado_ultimo_candle_fechado(snap) == 'CALL'
    snap = {'candle_batch': _Batch([_Candle(1.1, 1.0)])}
    assert runner._lado_ultimo_candle_fechado(snap) == 'PUT'


def test_empate_no_candle_e_call():
    snap = {'candle_batch': _Batch([_Candle(1.0, 1.0)])}
    assert runner._lado_ultimo_candle_fechado(snap) == 'CALL'


def test_usa_o_ultimo_fechado_nao_o_primeiro():
    snap = {'candle_batch': _Batch(
        [_Candle(1.0, 1.5), _Candle(1.1, 1.0)])}
    assert runner._lado_ultimo_candle_fechado(snap) == 'PUT'


def test_sem_candle_fechado_retorna_none():
    assert runner._lado_ultimo_candle_fechado(
        {'candle_batch': _Batch([])}) is None
    assert runner._lado_ultimo_candle_fechado({}) is None
    assert runner._lado_ultimo_candle_fechado(None) is None
    assert runner._lado_ultimo_candle_fechado(
        {'candle_batch': object()}) is None
