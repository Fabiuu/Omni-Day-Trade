"""Guarda estatica: todo filho DIRETO do grid .v7-screen precisa ter regra CSS de
coluna/linha/area (ou ser position:absolute/fixed). Sem isso o auto-placement joga o
cartao em celula ocupada e ele sobrepoe outro (causa da sobreposicao do CRD 28/11)."""
import pathlib
import re

W = pathlib.Path(__file__).resolve().parents[1] / 'web' / 'app'
TSX = (W / 'ForexStatusPanel.tsx').read_text(encoding='utf-8')
CSS = (W / 'v7.css').read_text(encoding='utf-8')
BLOCOS = 'div|aside|article|section|header|footer|main|nav'


def _fim_tag(s, i):
    """indice do '>' que fecha a tag aberta em i (ignora > dentro de {} e aspas)."""
    prof, aspas = 0, None
    while i < len(s):
        c = s[i]
        if aspas:
            if c == aspas:
                aspas = None
        elif c in '"\'' and prof == 0:
            aspas = c
        elif c == '{':
            prof += 1
        elif c == '}':
            prof -= 1
        elif c == '>' and prof == 0:
            return i
        i += 1
    raise AssertionError('tag sem fim')


def _filhos_diretos():
    ini = TSX.index('<div className="v7-screen">')
    s = TSX
    i = _fim_tag(s, ini) + 1
    prof, achados = 1, []
    pat = re.compile(r'<(/?)(%s)\b' % BLOCOS)
    while prof > 0:
        m = pat.search(s, i)
        assert m, 'v7-screen sem fechamento'
        fim = _fim_tag(s, m.end())
        autofecha = s[fim - 1] == '/'
        if m.group(1):
            prof -= 1
        else:
            if prof == 1:
                tag = s[m.start():fim + 1]
                cm = re.search(r'className="([^"]*)"', tag)
                achados.append((m.group(2), cm.group(1) if cm else ''))
            if not autofecha:
                prof += 1
        i = fim + 1
    return achados


def _tem_area(classe):
    return bool(re.search(
        r'\.%s\b[^{}]*\{[^}]*(grid-column|grid-row|grid-area|position:\s*(absolute|fixed))'
        % re.escape(classe), CSS))


def test_filhos_diretos_do_grid_tem_regra_de_area():
    filhos = _filhos_diretos()
    assert len(filhos) >= 8, filhos
    sem = []
    for tag, cls in filhos:
        v7 = [c for c in cls.split() if c.startswith('v7-') and c != 'v7-glass']
        if not v7:
            sem.append(f'<{tag}> sem classe v7-* (className="{cls}")')
        elif not any(_tem_area(c) for c in v7):
            sem.append(f'<{tag} className="{cls}">')
    assert not sem, ('filho direto de .v7-screen sem regra CSS de coluna/linha/area '
                     '(vai cair em celula ocupada): ' + '; '.join(sem))
