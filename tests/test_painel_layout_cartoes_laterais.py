"""Guarda de layout (CRD 28/11; geometria r4): as colunas de agentes
(.v7-agentes esq/dir) ficam nas colunas 1 e 3 do grid, linhas 2-4, com os
cartoes dentro; o placar (PLACAR DIA) fica na barra .v7-stats sem sobrepor.
Teste estatico; a conferencia visual real e por screenshot/CRD."""
import pathlib
import re

W = pathlib.Path(__file__).resolve().parents[1] / 'web' / 'app'
TSX = (W / 'ForexStatusPanel.tsx').read_text(encoding='utf-8')
CSS = (W / 'v7.css').read_text(encoding='utf-8')
CFG = (W / 'config' / 'config-extras.tsx').read_text(encoding='utf-8')
PAGE_CONFIG = (W / 'config' / 'page.tsx').read_text(encoding='utf-8')


def test_colunas_agentes_esq_dir():
    """Guarda (geometria r4): as colunas de agentes sao os dois <aside
    class="v7-agentes ...">, filhos diretos de .v7-screen, esq (A FAVOR)
    na coluna 1 e dir (CONTRA) na coluna 3, com os cartoes dentro.
    Substitui o guard antigo das colunas v7-lat-dir/v7-lat-esq."""
    esq = TSX.index('<aside className="v7-agentes esq"')
    dir_ = TSX.index('<aside className="v7-agentes dir"')
    assert esq < dir_
    esq_fim = TSX.index('</aside>', esq)
    dir_fim = TSX.index('</aside>', dir_)
    assert 'A FAVOR · CALL' in TSX[esq:esq_fim]
    assert 'COL_ESQ.map' in TSX[esq:esq_fim]
    assert 'CONTRA E FILTROS' in TSX[dir_:dir_fim]
    assert 'COL_DIR.map' in TSX[dir_:dir_fim]
    assert 'v7-lat-dir' not in TSX and 'v7-lat-esq' not in TSX


def test_css_colunas_agentes_e_placar_sem_sobreposicao():
    assert re.search(r'\.v7-agentes\{grid-row:2/4;[^}]*display:flex;flex-direction:column', CSS)
    assert '.v7-agentes.esq{grid-column:1}' in CSS
    assert '.v7-agentes.dir{grid-column:3}' in CSS
    assert re.search(r'\.v7-agente\{[^}]*display:flex', CSS)
    assert re.search(r'\.v7-stats\{grid-column:1/-1;grid-row:4;', CSS)
    assert re.search(r'\.v7-stats>div\{[^}]*min-width:0', CSS)
    assert re.search(r'\.v7-stats b\{[^}]*white-space:nowrap', CSS)


def test_cartoes_config_engrenagem():
    """Guarda (engrenagem/config): os cartoes DESEMPENHO, O QUE APRENDEU e
    BACKTEST continuam renderizados na tela da engrenagem/config (nenhuma
    funcao some). Eles sairam do grid principal no reskin e vivem na secao
    PaineisAnterioresSection da config, renderizada pela pagina /config."""
    sec = CFG[CFG.index('export function PaineisAnterioresSection'):]
    assert 'v7-desempenho' in sec and 'DESEMPENHO' in sec
    assert 'v7-aprendizado' in sec and 'O QUE APRENDEU' in sec
    assert 'v7-backtest' in sec and 'BACKTEST' in sec
    assert '<PaineisAnterioresSection' in PAGE_CONFIG
