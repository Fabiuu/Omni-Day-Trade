"""Fontes macro no source_registry (BCB SGS, IBGE SIDRA, BLS v1).

O coletor macro saiu na frente 3 lote 2 (coberto pelo feed de
calendario; BCB/IBGE fora da decisao, sem par BRL). O registro das
fontes fica: candidato, nunca habilitado por padrao.
"""
from engine.data.source_registry import macro_feeds, get_source_by_id


def test_macro_sources_registered():
    """Verifica que as 3 fontes macro estão registradas no source_registry."""
    feeds = macro_feeds()
    ids = {f[0] for f in feeds}
    assert "bcb_sgs" in ids
    assert "ibge_sidra" in ids
    assert "bls_v1" in ids
    assert len(feeds) == 3

    # Verifica detalhes de cada uma
    bcb = get_source_by_id("bcb_sgs")
    assert bcb is not None
    assert bcb.category == "central_bank"
    assert bcb.format == "json"
    assert bcb.enabled_default is False
    assert bcb.terms_status == "candidate"
    assert "nao confirmados" in bcb.license_reuse_summary.lower()

    ibge = get_source_by_id("ibge_sidra")
    assert ibge is not None
    assert ibge.category == "economic"
    assert "termos nao confirmados" in ibge.license_reuse_summary.lower()

    bls = get_source_by_id("bls_v1")
    assert bls is not None
    assert bls.category == "economic"
    assert "citar data de acesso" in bls.license_reuse_summary.lower()


def test_macro_sources_not_enabled_by_default():
    """Fontes macro NÃO estão habilitadas por padrão (enabled_default=False)."""
    from engine.data.source_registry import enabled_by_default
    enabled = enabled_by_default()
    enabled_ids = {s.id for s in enabled}
    # Habilitados por padrao: os 7 bancos centrais das moedas do
    # universo (v22x36f item 9, decisão registrada: multi-moeda).
    assert enabled_ids == {"federal_reserve", "ecb", "boc_press",
                           "boj_whatsnew", "rba_media", "rbnz_news",
                           "snb_news"}
    assert "bcb_sgs" not in enabled_ids
    assert "ibge_sidra" not in enabled_ids
    assert "bls_v1" not in enabled_ids
