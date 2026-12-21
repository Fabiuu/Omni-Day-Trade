"""v22x36c (decisão registrada, Driver 03:50): trava de janela da borda.

Regra: a decisao SO vale registrada ate poucos segundos da borda
(tolerancia 5s para cada lado); fora disso = entrada tardia de outra
borda = bug -> descarta ANTES do persist/BUY e loga
gate_reason='fora_janela_borda'.

Caso do Driver (fonte Deriv): decisao 17:44:58, BUY 17:45:00 (borda
M15) = VALIDO (2s antes). Decisao 17:47+ para a mesma borda = fora.
"""
import importlib.util
import inspect
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / 'scripts' / (
    'aceite_1_live_demo.py')

spec = importlib.util.spec_from_file_location('aceite_1_live_demo_jb',
                                              SCRIPT)
aceite = importlib.util.module_from_spec(spec)
spec.loader.exec_module(aceite)

# Borda M15 das 17:45:00 = epoch multiplo de 900. 2026-11-23 17:45:00
# horario do Driver; o teste usa um epoch qualquer multiplo de 900.
BORDA = 1800000000 - (1800000000 % 900)


class TestJanelaBorda:
    def test_decisao_2s_antes_valida_caso_17_44_58(self):
        # CASO DO DRIVER: decisao 17:44:58, borda 17:45:00 -> valida
        assert aceite._decisao_dentro_da_janela(BORDA - 2, BORDA)

    def test_decisao_poucos_segundos_antes_valida(self):
        for atraso in (0, 1, 3, 5):
            assert aceite._decisao_dentro_da_janela(BORDA - atraso, BORDA)

    def test_decisao_poucos_segundos_depois_valida(self):
        for atraso in (0, 1, 3, 5):
            assert aceite._decisao_dentro_da_janela(BORDA + atraso, BORDA)

    def test_decisao_tardia_descartada(self):
        # decisao ~2 minutos depois (caso '17:47' do Driver) = fora
        assert not aceite._decisao_dentro_da_janela(BORDA + 120, BORDA)
        assert not aceite._decisao_dentro_da_janela(BORDA + 6, BORDA)

    def test_decisao_muito_antes_descartada(self):
        # decisao de outra borda, 10s+ antes = fora
        assert not aceite._decisao_dentro_da_janela(BORDA - 10, BORDA)
        assert not aceite._decisao_dentro_da_janela(BORDA - 6, BORDA)

    def test_limites_exatos_inclusivos(self):
        tol = aceite.JANELA_BORDA_TOLERANCIA_S
        assert tol == 5
        assert aceite._decisao_dentro_da_janela(BORDA - tol, BORDA)
        assert aceite._decisao_dentro_da_janela(BORDA + tol, BORDA)
        assert not aceite._decisao_dentro_da_janela(BORDA - tol - 1, BORDA)
        assert not aceite._decisao_dentro_da_janela(BORDA + tol + 1, BORDA)

    def test_aceita_floats_e_ints(self):
        assert aceite._decisao_dentro_da_janela(BORDA - 1.9, float(BORDA))
        assert not aceite._decisao_dentro_da_janela(BORDA + 6.5, BORDA)


class TestWiringTrava:
    def _fonte(self):
        return inspect.getsource(aceite)

    def test_trava_antes_do_persist(self):
        # a checagem de janela precede _persist_decision no fluxo de
        # entrada (sem trava, decisao tardia persistiria e sairia BUY).
        fonte = self._fonte()
        i_trava = fonte.index('_decisao_dentro_da_janela(_agora_decisao')
        i_persist = fonte.index('sid, did = _persist_decision(')
        assert i_trava < i_persist

    def test_descarte_loga_e_consome_borda(self):
        fonte = self._fonte()
        trecho = fonte[fonte.index(
            '_decisao_dentro_da_janela(_agora_decisao'):]
        trecho = trecho[:trecho.index('continue')]
        assert "gate_reason='fora_janela_borda'" in trecho
        # Frente 2: _puladas e o alias do set da borda no caminho
        # da borda (continuo usa set local e nao consome a borda).
        assert '_puladas.add(entry_s)' in trecho
        assert '_puladas = set() if continuo else _entries_puladas' \
            in fonte
        assert "refusals.record(reason='fora_janela_borda')" in trecho


class TestEscalaRelogioCorrigido:
    """v22x36c fix (Driver 18:33): a trava mede no relogio CORRIGIDO
    (servidor Deriv), nao no cru. entry_s ja e escala corrigida."""

    def _cenario(self, offset_s, decisao_vs_borda_s):
        # borda numerica (multiplo de 900) na escala CORRIGIDA;
        # decisao em tempo de SERVIDOR = borda + delta; com offset C,
        # o relogio corrigido le cru + C, entao a leitura corrigida da
        # decisao e borda + delta qualquer que seja C.
        borda = BORDA
        leitura_corrigida_decisao = borda + decisao_vs_borda_s
        return aceite._decisao_dentro_da_janela(
            leitura_corrigida_decisao, borda), offset_s

    @pytest.mark.parametrize('offset', (-30, -2, 0, 2, 30))
    def test_caso_17_44_58_valido_qualquer_offset(self, offset):
        # decisao 2s ANTES da borda no tempo do servidor = valida,
        # qualquer que seja o offset PC<->Deriv
        ok, _ = self._cenario(offset, -2)
        assert ok

    @pytest.mark.parametrize('offset', (-30, -2, 0, 2, 30))
    def test_atraso_real_maior_que_5s_descartado_qualquer_offset(
            self, offset):
        ok, _ = self._cenario(offset, 8)
        assert not ok

    @pytest.mark.parametrize('offset', (-30, -2, 0, 2, 30))
    def test_ate_5s_depois_valido_qualquer_offset(self, offset):
        ok, _ = self._cenario(offset, 5)
        assert ok

    def test_wiring_usa_relogio_corrigido(self):
        # a trava no fluxo de entrada le utc_borda(), NAO utc() cru
        fonte = inspect.getsource(aceite)
        assert '_agora_decisao = utc_borda()' in fonte
        assert '_agora_decisao = utc()' not in fonte
