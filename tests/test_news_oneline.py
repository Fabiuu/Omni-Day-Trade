"""Formatador de notícias 1-linha com timestamp (ideia 2). Offline, sem rede."""
import pytest
from engine.data.news_oneline import (
    NEWS_ONELINE_MAX_TITLE,
    build_news_oneline_summary,
    format_news_item_oneline,
)
EPOCH = 1763992800  # timestamp fixo UTC
def _item(**kw):
    base = {"title": "Fed holds rates", "published_epoch": EPOCH, "source": "forexfactory",
            "link": "https://example.invalid/PRIVATE_LINK_SENTINEL", "attribution": "PRIVATE_ATTR_SENTINEL"}
    base.update(kw)
    return base
def _stamp():
    from datetime import datetime, timezone
    return datetime.fromtimestamp(EPOCH, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
def test_linha_com_timestamp_titulo_e_fonte():
    line = format_news_item_oneline(_item())
    assert line == f"[{_stamp()}] Fed holds rates (forexfactory)"
def test_sem_fonte_valida_sem_sufixo():
    assert format_news_item_oneline(_item(source=None)) == f"[{_stamp()}] Fed holds rates"
    assert format_news_item_oneline(_item(source="  ")) == f"[{_stamp()}] Fed holds rates"
def test_titulo_multilinha_colapsa_em_uma_linha():
    line = format_news_item_oneline(_item(title="Fed\nholds   rates\t today"))
    assert "\n" not in line and line == f"[{_stamp()}] Fed holds rates today (forexfactory)"
def test_titulo_tem_cap():
    line = format_news_item_oneline(_item(title="x" * 500))
    assert len(line) <= NEWS_ONELINE_MAX_TITLE + 40
    assert "x" * (NEWS_ONELINE_MAX_TITLE + 1) not in line
def test_link_e_attribution_nunca_entram():
    line = format_news_item_oneline(_item())
    assert "PRIVATE_LINK_SENTINEL" not in line and "PRIVATE_ATTR_SENTINEL" not in line
    assert "example.invalid" not in line
@pytest.mark.parametrize("bad", [{"title": "t"}, {"title": "t", "published_epoch": "123"},
                                  {"title": "t", "published_epoch": 1.5},
                                  {"title": "t", "published_epoch": True},
                                  {"title": "", "published_epoch": EPOCH},
                                  {"title": None, "published_epoch": EPOCH},
                                  {"title": "  ", "published_epoch": EPOCH}])
def test_itens_invalidos_retornam_none(bad):
    assert format_news_item_oneline(bad) is None
def test_item_nao_dict_retorna_none():
    assert format_news_item_oneline(["not", "dict"]) is None
    assert format_news_item_oneline(None) is None
def test_resumo_uma_linha_por_item_e_max_5():
    items = [_item(title=f"n{i}", published_epoch=EPOCH - i) for i in range(8)]
    out = build_news_oneline_summary(items)
    lines = out.split("\n")
    assert len(lines) == 5
    assert all(l.startswith("[") for l in lines)
    assert "n4" in lines[4] and "n5" not in out
def test_resumo_pula_invalidos_mantendo_validos():
    items = [{"bad": 1}, _item(title="good one"), "junk", _item(title="good two")]
    out = build_news_oneline_summary(items)
    assert out.split("\n") == [
        f"[{_stamp()}] good one (forexfactory)",
        f"[{_stamp()}] good two (forexfactory)",
    ]
def test_resumo_vazio_e_entrada_nao_lista():
    assert build_news_oneline_summary([]) == ""
    assert build_news_oneline_summary(None) == ""
    assert build_news_oneline_summary("junk") == ""
def test_orquestrador_usa_formatador():
    from engine.orchestrator import Orchestrator
    out = Orchestrator._build_news_summary(object(), [_item(title="hello news")])
    assert out == f"[{_stamp()}] hello news (forexfactory)"
    assert Orchestrator._build_news_summary(object(), []) == ""
@pytest.mark.parametrize("bad_epoch", [10**100, -(10**100), -1, 4102444801, 2**63])
def test_epoch_fora_do_range_retorna_none(bad_epoch):
    assert format_news_item_oneline(_item(published_epoch=bad_epoch)) is None
def test_epoch_nos_limites_aceito():
    assert format_news_item_oneline(_item(published_epoch=0)) is not None
    assert format_news_item_oneline(_item(published_epoch=4102444800)) is not None
def test_source_com_quebra_e_controles_normalizada():
    line = format_news_item_oneline(_item(source="forex\nfactory\x00 feed"))
    assert "\n" not in line and "\x00" not in line
    assert line == f"[{_stamp()}] Fed holds rates (forex factory feed)"
def test_source_enorme_tem_cap_e_linha_total_tem_cap():
    line = format_news_item_oneline(_item(title="t " * 200, source="s" * 500))
    assert len(line) <= 220
    assert "s" * 41 not in line
def test_titulo_so_controles_retorna_none():
    assert format_news_item_oneline(_item(title="\x00\x01\x02")) is None
    assert format_news_item_oneline(_item(title="\x00 \x01")) is None
@pytest.mark.parametrize("bad_max", [True, 1.5, 0, -1, 51, "5", None])
def test_max_items_validacao(bad_max):
    with pytest.raises(ValueError):
        build_news_oneline_summary([_item()], max_items=bad_max)
