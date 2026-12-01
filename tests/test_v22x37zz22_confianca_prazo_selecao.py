"""v22x37zz22 (decisão registrada): F1 confianca 6 casas + clamp 0..1 (caso
0.8931818181818183 do soak 02:30), F2 codigo no selection_failed, F3
prazo das LLMs ~E-12 com a tolerancia de 1 roll."""
import pytest

import scripts.aceite_1_live_demo as runner
from engine.agents.directional_selection import SelectionError, _confidence

E = 1795757400
ANC = 1795757280


def test_f1_caso_do_soak_0231_vira_valido_para_o_select():
    bruto = 0.8931818181818183
    with pytest.raises(SelectionError):
        _confidence(bruto)
    ok = runner._confianca_6casas(bruto)
    assert ok == 0.893182
    assert _confidence(ok) is not None


def test_f1_clamp_e_entradas_invalidas():
    f = runner._confianca_6casas
    assert f(1.7) == 1.0 and f(-0.2) == 0.0
    assert f(0.8) == 0.8
    assert f(None) is None and f(float('nan')) is None
    assert f(float('inf')) is None and f(True) is None and f('0.5') is None


def test_f1_wrapper_numerico_entrega_confianca_valida(monkeypatch, tmp_path):
    import engine.data.numeric_learning as nl
    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')
    monkeypatch.setattr(nl, 'confidence_ajustada',
                        lambda base, sinais, pesos: 0.8931818181818183)
    monkeypatch.setattr(nl, 'technical_feature_signals',
                        lambda ind, d: {'x': 1})
    monkeypatch.setattr(nl, 'pesos_features_tecnicas',
                        lambda *a, **k: {})

    from engine.agents.base import NumericDirectionalAgent
    from engine.agents.analysts import TechnicalAnalyst

    def vote(cand, ctx, *, diag=None):
        return {'direction': 'CALL', 'confidence': 0.8,
                'rationale': 'score 2'}
    ag = NumericDirectionalAgent(TechnicalAnalyst(), vote,
                                 source_keys=('indicators',))
    runner._wrap_numeric_learning([ag], tmp_path)
    out = ag.direction_fn(None, {'indicators': {}})
    assert out['confidence'] == 0.893182
    assert _confidence(out['confidence']) is not None


def test_f2_codigo_selecao_so_para_selectionerror():
    assert runner._codigo_selecao(SelectionError('invalid_confidence')) \
        == 'invalid_confidence'
    assert runner._codigo_selecao(RuntimeError('segredo xyz')) is None


def test_f3_prazo_llm_com_tolerancia_vai_a_e12():
    now = ANC + 38.8   # ancora 02:30
    p = runner._prazo_llm_s(ANC, E, now, habilitado=True)
    assert abs((now + p) - (E - 12)) < 1e-6
    assert now + p <= E - 8


def test_f3_sem_tolerancia_prazo_legado():
    now = ANC + 38.8
    p = runner._prazo_llm_s(ANC, E, now, habilitado=False)
    assert abs((now + p) - (ANC + 60 + 10)) < 1e-6


def test_f3_nunca_passa_de_2_rolls():
    now = ANC + 38.8
    p = runner._prazo_llm_s(ANC - 100, E, now, habilitado=True)
    assert now + p <= (ANC - 100) + 119 + 1e-6 or p == runner._prazo_llm_s(
        ANC - 100, E, now, habilitado=False)


@pytest.mark.asyncio
async def test_f2_fluxo_real_selection_failed_grava_classe_e_codigo(
        tmp_path, monkeypatch, capsys):
    import importlib.util
    from pathlib import Path
    import engine.agents.directional_selection as ds
    spec = importlib.util.spec_from_file_location(
        'aceite1_timer_zz22',
        Path(__file__).with_name('test_v22x37b_timer_e8.py'))
    tmr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tmr)

    def explode(*a, **k):
        raise SelectionError('invalid_confidence')
    monkeypatch.setattr(ds, 'select', explode)
    code, out, linhas = await tmr._run_cenario_saida(
        tmp_path, monkeypatch, capsys, 'candle_rolled')
    sf = [l for l in linhas if l.get('gate_reason') == 'selection_failed']
    assert sf, [l.get('gate_reason') for l in linhas]
    assert sf[0].get('gate_erro') == 'SelectionError'
    assert sf[0].get('gate_erro_codigo') == 'invalid_confidence'
