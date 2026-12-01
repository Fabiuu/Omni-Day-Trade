"""Guarda de layout (CRD 28/11): cartoes DESEMPENHO, O QUE APRENDEU e BACKTEST ficam
em colunas laterais proprias com rolagem; o placar rola em vez de sobrepor.
Teste estatico; a conferencia visual real e por screenshot/CRD."""
import pathlib
import re

W = pathlib.Path(__file__).resolve().parents[1] / 'web' / 'app'
TSX = (W / 'ForexStatusPanel.tsx').read_text(encoding='utf-8')
CSS = (W / 'v7.css').read_text(encoding='utf-8')


def test_cartoes_laterais_dentro_de_colunas_proprias():
    dir_ = TSX[TSX.index('className="v7-lat-dir"'):TSX.index('className="v7-lat-esq"')]
    assert 'v7-desempenho' in dir_ and 'v7-aprendizado' in dir_
    assert 'v7-backtest' not in dir_
    esq = TSX[TSX.index('className="v7-lat-esq"'):]
    assert 'v7-backtest' in esq[:esq.index('v7-indices')]


def test_css_colunas_laterais_com_rolagem_e_placar_sem_sobreposicao():
    assert re.search(r'\.v7-lat-dir,\.v7-lat-esq\{grid-row:2/4;[^}]*overflow-y:auto', CSS)
    assert '.v7-lat-dir>*,.v7-lat-esq>*{flex-shrink:0' in CSS
    assert '.v7-score{overflow-y:auto}.v7-score>*{flex-shrink:0}' in CSS
