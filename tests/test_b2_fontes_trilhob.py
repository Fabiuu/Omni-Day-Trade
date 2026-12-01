"""B2: parser offline da fonte publica CBOE VIX, PREPARADO, nao ativado.
Sem rede: so fixtures. Fail-closed em formato, faixa, tempo e identidade."""
import json
from pathlib import Path

import pytest

from engine.data.fontes_trilhob import (
    POLICY_CBOE_VIX, parse_vix_csv, to_evidence_record,
)

FIX = Path(__file__).parent / "fixtures"
TTL_DAILY_S = 172800
NOW = 1_793_978_400  # 2026-11-06 15:20 UTC (sintetico, perto dos fixtures)
VIX_REF = "https://cdn-api.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"


def _vix_metric():
    return parse_vix_csv((FIX / "vix_history_tail.csv").read_text(), NOW)[-1]


def test_vix_fixture_real():
    text = (FIX / "vix_history_tail.csv").read_text()
    pares = parse_vix_csv(text, NOW)
    assert 1 <= len(pares) <= 5
    for m, period_date in pares:
        assert m.symbol == "VIX" and m.metric == "close"
        assert 0 < m.value < 1000 and m.unit == "index_points"
        assert len(period_date) == 10 and period_date[4] == "-"


def test_vix_fail_closed():
    with pytest.raises(ValueError):
        parse_vix_csv("lixo sem cabeçalho", NOW)
    with pytest.raises(ValueError):
        parse_vix_csv("DATE,OPEN,HIGH,LOW,CLOSE\n" * 1, NOW, max_rows=0)
    with pytest.raises(ValueError):
        parse_vix_csv("DATE,OPEN,HIGH,LOW,CLOSE\n" * 1, NOW, max_rows=3.5)
    with pytest.raises(ValueError):
        parse_vix_csv("DATE,OPEN,HIGH,LOW,CLOSE\n99/99/9999,1,1,1,50\n", NOW)


def test_evidence_record_contract_shape():
    m, period_date = _vix_metric()
    rec = to_evidence_record(
        m, kind="macro", asset_class="index", policy_ref=POLICY_CBOE_VIX,
        source_ref=VIX_REF, now=NOW)
    assert set(rec) >= {"kind", "source", "source_ref", "policy_ref", "symbol",
                        "asset_class", "observed_at", "fetched_at", "valid_until",
                        "payload", "research_only", "digest", "data_trust"}
    assert rec["kind"] == "macro" and rec["valid_until"] == rec["observed_at"] + 172800
    assert rec["research_only"] is True and rec["symbol"] == "VIX"


def test_evidence_record_kind_explicito_e_vix_period_date():
    vix, period_date = _vix_metric()
    with pytest.raises(TypeError):
        to_evidence_record(vix, asset_class="index", policy_ref="p",
                           source_ref="https://x.example/api", now=NOW)  # kind ausente
    rec = to_evidence_record(
        vix, kind="macro", asset_class="index", policy_ref=POLICY_CBOE_VIX,
        source_ref=VIX_REF,
        now=NOW, extra_payload={"period_date": period_date, "granularity": "daily"})
    assert rec["symbol"] == "VIX" and rec["asset_class"] == "index"
    assert rec["payload"]["period_date"] == period_date
    # causalidade externa nao se aplica a indice sintetico: gate rejeita
    with pytest.raises(ValueError):
        to_evidence_record(vix, kind="macro", asset_class="synthetic_index",
                           policy_ref="p", source_ref="https://x.example/a", now=NOW)


def test_evidence_record_rejects_non_research():
    from engine.data.extra_data_adapters import Metric
    m = Metric("x", "VIX", "m", 1.0, "u", NOW, NOW, "a", research_only=False)
    with pytest.raises(ValueError):
        to_evidence_record(m, kind="metric", asset_class="index", policy_ref="p",
                           source_ref="https://x.example/api", now=NOW)


def test_extra_payload_nao_sobrescreve_campos_validados():
    m, period_date = _vix_metric()
    for chave in ("value", "unit", "metric", "attribution"):
        with pytest.raises(ValueError):
            to_evidence_record(
                m, kind="macro", asset_class="index",
                policy_ref=POLICY_CBOE_VIX, source_ref=VIX_REF,
                now=NOW, extra_payload={chave: "adulterado"})
