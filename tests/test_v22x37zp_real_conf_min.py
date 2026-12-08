"""v22x37zp (item 4, registro): REAL seletivo por confianca.
real_conf_min configuravel, SEM default fixado (ausente = sem filtro)."""
import pytest

import test_v22x37zf_real_run_completo as zf
from engine.ops import real_config as rc


def test_sem_limiar_permite_e_nada_e_fixado(tmp_path):
    root = tmp_path / 'work'
    root.mkdir()
    assert rc.conf_min_ler(root) == (None, True)
    assert rc.confianca_permite_real(0.1, root) == (True, None)
    assert rc.confianca_permite_real(None, root) == (True, None)


def test_com_limiar_so_acima_ou_igual_passa(tmp_path):
    root = tmp_path / 'work'
    root.mkdir()
    rc.conf_min_gravar(0.8, root)
    assert rc.conf_min_ler(root) == (0.8, True)
    assert rc.confianca_permite_real(0.8, root) == (True, None)
    assert rc.confianca_permite_real(0.95, root) == (True, None)
    assert rc.confianca_permite_real(0.79, root) == (False, 'real_confianca_baixa')
    assert rc.confianca_permite_real(None, root) == (False, 'real_confianca_baixa')
    assert rc.confianca_permite_real(float('nan'), root) == (False, 'real_confianca_baixa')


@pytest.mark.parametrize('ruim', [0, -0.1, 1.5, True, 'x', None, float('inf')])
def test_gravar_recusa_invalido(tmp_path, ruim):
    with pytest.raises(rc.AtivacaoRecusada):
        rc.conf_min_gravar(ruim, tmp_path)


def test_arquivo_invalido_falha_fechado(tmp_path):
    root = tmp_path / 'work'
    root.mkdir()
    rc._path_conf_min(root).parent.mkdir(parents=True, exist_ok=True)
    rc._path_conf_min(root).write_text('{"real_conf_min": 7}')
    assert rc.conf_min_ler(root) == (None, False)
    assert rc.confianca_permite_real(0.99, root) == (False, 'real_conf_min_invalido')
    rc._path_conf_min(root).write_text('lixo')
    assert rc.confianca_permite_real(0.99, root) == (False, 'real_conf_min_invalido')


def test_ativar_nao_apaga_o_limiar(tmp_path):
    root = tmp_path / 'work'
    root.mkdir()
    rc.conf_min_gravar(0.8, root)
    rc.ativar(3.5, 20, 'pin-x', root=root)
    assert rc.conf_min_ler(root) == (0.8, True)


@pytest.mark.asyncio
async def test_run_real_com_limiar_alto_nao_compra_e_baixo_compra(
        tmp_path, monkeypatch, capsys):
    work = tmp_path / 'work'
    zf._prepara(work, 'pc', '3.5', '3.50', '3.5')
    rc.conf_min_gravar(1.0, work)  # inalcancavel: nenhuma media chega a 1.0
    mock = zf._Mock([(zf.PIN_REAL, 'real'), ('DOT_TEST', 'demo')], stake=3.5)
    code, buy_at, out = await zf._run(tmp_path, monkeypatch, capsys, mock)
    assert out['orders_sent'] == 0 and buy_at == [], out
    assert mock.buys() == []
    clog = (work / 'cycle-log.jsonl').read_text()
    assert 'real_confianca_baixa' in clog


@pytest.mark.asyncio
async def test_run_real_com_limiar_baixo_compra_como_antes(
        tmp_path, monkeypatch, capsys):
    work = tmp_path / 'work'
    zf._prepara(work, 'pc', '3.5', '3.50', '3.5')
    rc.conf_min_gravar(0.01, work)
    mock = zf._Mock([(zf.PIN_REAL, 'real'), ('DOT_TEST', 'demo')], stake=3.5)
    code, buy_at, out = await zf._run(tmp_path, monkeypatch, capsys, mock)
    assert out['orders_sent'] == 1 and len(buy_at) == 1, out
    assert [b['price'] for b in mock.buys()] == [3.5]


@pytest.fixture(autouse=True)
def _item8_multi_par_off(monkeypatch):
    # Item 8: este arquivo pina o comportamento legado (borda sem fases).
    # O multi-par fica coberto pelos testes test_item8_*.
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
