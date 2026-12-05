# coding: utf-8
"""v22n painel v6 (decisão registrada): badges da orbita que se
encostavam (Hibana/Fogueira, Kairo/Raiden) — offset fixo sem
animacao: bolha/nome SEMPRE para fora da orbita (metade de cima:
bolha acima; metade de baixo: bolha abaixo, via .v7-flip). Raio e
ellipse intactos (pinos do v3 mantidos).
"""
import math
import pathlib

REPO = pathlib.Path(__file__).resolve().parent.parent
TSX = (REPO / 'web' / 'app' / 'config' / 'config-extras.tsx').read_text()  # reapontado p/ engrenagem, lote aprovado 04/12
CSS = (REPO / 'web' / 'app' / 'v7.css').read_text()

W, H = 760.0, 178.0
LARG, ALT = 64.0, 62.0  # caixa do pet (CSS: width 64px; bolha+img+nome)


def _ancora(idx):
    ang = (idx / 11) * 2 * math.pi - math.pi / 2
    return (0.47 * W * math.cos(ang), 0.34 * H * math.sin(ang),
            math.sin(ang) > 0)


def _faixa_bolha(y, embaixo, flip):
    # bolha: 22px no topo da caixa (padrao) ou no rodape (flip)
    topo = y - ALT / 2
    if flip:
        return (topo + ALT - 22, topo + ALT)
    return (topo, topo + 22)


def _cruzam(a, b):
    return a[0] < b[1] and b[0] < a[1]


def _colidem(i, j, flip):
    # colisao VISUAL: bolha de um pet contra a caixa inteira do outro
    # (bolha, imagem e nome), nas duas direcoes
    xi, yi, ei = _ancora(i)
    xj, yj, ej = _ancora(j)
    if abs(xi - xj) >= LARG:
        return False
    bolha_i = _faixa_bolha(yi, ei, flip and ei)
    bolha_j = _faixa_bolha(yj, ej, flip and ej)
    caixa_i = (yi - ALT / 2, yi + ALT / 2)
    caixa_j = (yj - ALT / 2, yj + ALT / 2)
    return _cruzam(bolha_i, caixa_j) or _cruzam(bolha_j, caixa_i)


def test_flip_para_fora_da_orbita():
    # ui-v7 (ordem explicita ddecisão registrada, relay 15:12:58): orbita
    # REMOVIDA (flip/raio/ellipse nao existem mais); fileira unica.
    assert "v7-orbit" not in TSX
    assert "v7-orbit" not in CSS
    assert "v7-flip" not in TSX
    assert "v7-pets-row" in TSX
    for proibido in ("requestAnimationFrame", "@keyframes", "animation:"):
        assert proibido not in TSX and proibido not in CSS


def test_modelo_bolhas_adjacentes_nao_colidem_mais():
    sem_flip = [i for i in range(11) if _colidem(i, (i + 1) % 11, False)]
    assert sem_flip, 'o modelo deveria reproduzir as colisoes do v5'
    com_flip = [i for i in range(11) if _colidem(i, (i + 1) % 11, True)]
    assert com_flip == [], com_flip
