"""Testes offline para Myfxbook Community Outlook adapter (T87).

Sem rede: usa XML sintético injetado. Verifica parsing, guards, rate limit, TTL, whitelist.
"""
from __future__ import annotations

import asyncio
import sqlite3
import time
from unittest.mock import MagicMock

import pytest

from engine.data.myfxbook_sentiment import (
    MyfxbookSentimentCollector,
    MyfxbookContextSummary,
    MyfxbookSymbolOutlook,
    RateLimiter,
    parse_community_outlook_xml,
    create_myfxbook_collector,
    MyfxbookDisabledError,
    MyfxbookSymbolRejectedError,
    MyfxbookRateLimitError,
    MyfxbookParseError,
    MyfxbookTimestampError,
    MyfxbookError,
    FOREX_WHITELIST,
    DEFAULT_TTL_S,
    RATE_LIMIT_24H,
    RATE_LIMIT_WINDOW_S,
    MAX_TTL_S,
    MAX_RATE_LIMIT,
    MIN_RATE_WINDOW_S,
)


# ===================== Fixtures =====================

@pytest.fixture
def temp_db():
    """SQLite em memória para testes."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    yield conn
    conn.close()


@pytest.fixture
def fake_clock():
    """Relógio fixo para testes determinísticos."""
    return 1700000000.0  # 2023-11-14 fixo


# XML de exemplo baseado no schema observado (com números intencionalmente inconsistentes)
SAMPLE_XML = b'''<?xml version="1.0" encoding="UTF-8"?>
<response error="false" message="">
  <community-outlook>
    <symbols>
      <symbol>
        <name>EURUSD</name>
        <shortPercentage>55</shortPercentage>
        <longPercentage>44</longPercentage>
        <shortVolume>1142.58</shortVolume>
        <longVolume>905.47</longVolume>
        <longPositions>2932</longPositions>
        <shortPositions>3888</shortPositions>
        <totalPositions>2048</totalPositions>
        <avgShortPrice>1.3808</avgShortPrice>
        <avgLongPrice>1.4097</avgLongPrice>
      </symbol>
      <symbol>
        <name>GBPUSD</name>
        <shortPercentage>60</shortPercentage>
        <longPercentage>35</longPercentage>
        <shortVolume>800.0</shortVolume>
        <longVolume>500.0</longVolume>
        <longPositions>1500</longPositions>
        <shortPositions>2000</shortPositions>
        <totalPositions>3500</totalPositions>
        <avgShortPrice>1.2500</avgShortPrice>
        <avgLongPrice>1.2600</avgLongPrice>
      </symbol>
    </symbols>
  </community-outlook>
</response>'''

# XML com símbolo fora da whitelist (sintético)
XML_WITH_SYNTHETIC = b'''<?xml version="1.0" encoding="UTF-8"?>
<response error="false" message="">
  <community-outlook>
    <symbols>
      <symbol>
        <name>R_100</name>
        <shortPercentage>50</shortPercentage>
        <longPercentage>50</longPercentage>
        <shortVolume>100</shortVolume>
        <longVolume>100</longVolume>
        <longPositions>100</longPositions>
        <shortPositions>100</shortPositions>
        <totalPositions>200</totalPositions>
        <avgShortPrice>1000</avgShortPrice>
        <avgLongPrice>1000</avgLongPrice>
      </symbol>
    </symbols>
  </community-outlook>
</response>'''

# XML com símbolo CRYPTO
XML_WITH_CRYPTO = b'''<?xml version="1.0" encoding="UTF-8"?>
<response error="false" message="">
  <community-outlook>
    <symbols>
      <symbol>
        <name>XYZ1</name>
        <shortPercentage>50</shortPercentage>
        <longPercentage>50</longPercentage>
        <shortVolume>100</shortVolume>
        <longVolume>100</longVolume>
        <longPositions>100</longPositions>
        <shortPositions>100</shortPositions>
        <totalPositions>200</totalPositions>
        <avgShortPrice>50000</avgShortPrice>
        <avgLongPrice>51000</avgLongPrice>
      </symbol>
    </symbols>
  </community-outlook>
</response>'''

# XML com porcentagens fora de range
XML_INVALID_PCT = b'''<?xml version="1.0" encoding="UTF-8"?>
<response error="false" message="">
  <community-outlook>
    <symbols>
      <symbol>
        <name>EURUSD</name>
        <shortPercentage>150</shortPercentage>
        <longPercentage>44</longPercentage>
        <shortVolume>100</shortVolume>
        <longVolume>100</longVolume>
        <longPositions>100</longPositions>
        <shortPositions>100</shortPositions>
        <totalPositions>200</totalPositions>
        <avgShortPrice>1.0</avgShortPrice>
        <avgLongPrice>1.0</avgLongPrice>
      </symbol>
    </symbols>
  </community-outlook>
</response>'''

# XML com NaN - well-formed XML
XML_NAN = b'''<?xml version="1.0" encoding="UTF-8"?>
<response error="false" message="">
  <community-outlook>
    <symbols>
      <symbol>
        <name>EURUSD</name>
        <shortPercentage>NaN</shortPercentage>
        <longPercentage>44</longPercentage>
        <shortVolume>100</shortVolume>
        <longVolume>100</longVolume>
        <longPositions>100</longPositions>
        <shortPositions>100</shortPositions>
        <totalPositions>200</totalPositions>
        <avgShortPrice>1.0</avgShortPrice>
        <avgLongPrice>1.0</avgLongPrice>
      </symbol>
    </symbols>
  </community-outlook>
</response>'''

# XML com ENTITY (XXE attempt) - well-formed but with DOCTYPE
XML_XXE = b'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE response [ <!ENTITY xxe SYSTEM "file:///etc/passwd"> ]>
<response error="false" message="&xxe;">
  <community-outlook>
    <symbols>
      <symbol>
        <name>EURUSD</name>
        <shortPercentage>50</shortPercentage>
        <longPercentage>50</longPercentage>
        <shortVolume>100</shortVolume>
        <longVolume>100</longVolume>
        <longPositions>100</longPositions>
        <shortPositions>100</shortPositions>
        <totalPositions>200</totalPositions>
        <avgShortPrice>1.0</avgShortPrice>
        <avgLongPrice>1.0</avgLongPrice>
      </symbol>
    </symbols>
  </community-outlook>
</response>'''

# XML com DOCTYPE interno (internal entity)
XML_INTERNAL_ENTITY = b'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE response [ <!ENTITY test "internal"> ]>
<response error="false" message="">
  <community-outlook>
    <symbols>
      <symbol>
        <name>EURUSD</name>
        <shortPercentage>50</shortPercentage>
        <longPercentage>50</longPercentage>
        <shortVolume>100</shortVolume>
        <longVolume>100</longVolume>
        <longPositions>100</longPositions>
        <shortPositions>100</shortPositions>
        <totalPositions>200</totalPositions>
        <avgShortPrice>1.0</avgShortPrice>
        <avgLongPrice>1.0</avgLongPrice>
      </symbol>
    </symbols>
  </community-outlook>
</response>'''

# XML com encoding não-UTF8
XML_NON_UTF8 = b'''<?xml version="1.0" encoding="UTF-16"?>
<response error="false" message="">
  <community-outlook>
    <symbols>
      <symbol>
        <name>EURUSD</name>
        <shortPercentage>50</shortPercentage>
        <longPercentage>50</longPercentage>
        <shortVolume>100</shortVolume>
        <longVolume>100</longVolume>
        <longPositions>100</longPositions>
        <shortPositions>100</shortPositions>
        <totalPositions>200</totalPositions>
        <avgShortPrice>1.0</avgShortPrice>
        <avgLongPrice>1.0</avgLongPrice>
      </symbol>
    </symbols>
  </community-outlook>
</response>'''

# XML grande (>1MB)
XML_TOO_LARGE = b"<?xml version='1.0' encoding='UTF-8'?><response error='false' message=''><community-outlook><symbols>" + \
                b"<symbol><name>EURUSD</name><shortPercentage>50</shortPercentage><longPercentage>50</longPercentage>" + \
                b"<shortVolume>100</shortVolume><longVolume>100</longVolume><longPositions>100</longPositions>" + \
                b"<shortPositions>100</shortPositions><totalPositions>200</totalPositions>" + \
                b"<avgShortPrice>1.0</avgShortPrice><avgLongPrice>1.0</avgLongPrice></symbol></symbols></community-outlook></response>" + \
                b"x" * 1_100_000


# ===================== Testes RateLimiter =====================

def test_rate_limiter_allows_up_to_limit(fake_clock):
    """RateLimiter permite até 100 requisições na janela 24h."""
    limiter = RateLimiter(lambda: fake_clock, max_requests=5, window_s=86400)
    for i in range(5):
        remaining = limiter.check_and_record()
        assert remaining == 4 - i


def test_rate_limiter_blocks_over_limit(fake_clock):
    """RateLimiter bloqueia após exceder limite."""
    limiter = RateLimiter(lambda: fake_clock, max_requests=3, window_s=86400)
    limiter.check_and_record()
    limiter.check_and_record()
    limiter.check_and_record()
    with pytest.raises(MyfxbookRateLimitError, match="Rate limit exceeded"):
        limiter.check_and_record()


def test_rate_limiter_window_expiry(fake_clock):
    """RateLimiter limpa entradas antigas fora da janela."""
    clock_val = [fake_clock]
    def clock():
        return clock_val[0]

    limiter = RateLimiter(clock, max_requests=2, window_s=86400)
    limiter.check_and_record()
    limiter.check_and_record()

    # Avança relógio além da janela
    clock_val[0] += 86401
    # Deve permitir novamente
    remaining = limiter.check_and_record()
    assert remaining == 1


def test_rate_limiter_remaining_without_recording(fake_clock):
    """remaining() não registra nova requisição."""
    limiter = RateLimiter(lambda: fake_clock, max_requests=3, window_s=86400)
    assert limiter.remaining() == 3
    limiter.check_and_record()
    assert limiter.remaining() == 2
    assert limiter.remaining() == 2  # não muda


def test_rate_limiter_validates_max_requests(fake_clock):
    """RateLimiter valida max_requests 1..100."""
    with pytest.raises(MyfxbookError, match="max_requests must be int 1"):
        RateLimiter(lambda: fake_clock, max_requests=0, window_s=86400)
    with pytest.raises(MyfxbookError, match="max_requests must be int 1"):
        RateLimiter(lambda: fake_clock, max_requests=101, window_s=86400)
    with pytest.raises(MyfxbookError, match="max_requests must be int 1"):
        RateLimiter(lambda: fake_clock, max_requests=True, window_s=86400)


def test_rate_limiter_validates_window_s(fake_clock):
    """RateLimiter valida window_s >= 86400."""
    with pytest.raises(MyfxbookError, match="window_s must be int >= 86400"):
        RateLimiter(lambda: fake_clock, max_requests=10, window_s=3600)
    with pytest.raises(MyfxbookError, match="window_s must be int >= 86400"):
        RateLimiter(lambda: fake_clock, max_requests=10, window_s=True)


# ===================== Testes Parser XML =====================

def test_parse_valid_xml_returns_symbols(fake_clock):
    """Parse XML válido retorna símbolos tipados com quality_flags."""
    fetched_at = int(fake_clock)
    symbols = parse_community_outlook_xml(SAMPLE_XML, fetched_at, lambda: fake_clock)

    assert len(symbols) == 2
    eur = symbols[0]
    assert eur.symbol == "EURUSD"
    assert eur.short_percentage == 55.0
    assert eur.long_percentage == 44.0
    assert eur.fetched_at == fetched_at
    # quality_flags deve sinalizar inconsistências
    assert "pct_sum_mismatch" in eur.quality_flags  # 55+44=99 != 100, tolerance < 1.0
    assert "position_count_mismatch" in eur.quality_flags  # 2932+3888=6820 != 2048

    gbp = symbols[1]
    assert gbp.symbol == "GBPUSD"
    assert "pct_sum_mismatch" in gbp.quality_flags  # 60+35=95 != 100
    # 1500+2000=3500 == 3500 OK - no position_count_mismatch


def test_parse_rejects_synthetic_symbol(fake_clock):
    """Símbolos sintéticos R_* são rejeitados."""
    with pytest.raises(MyfxbookSymbolRejectedError, match="R_100.*not in FOREX whitelist"):
        parse_community_outlook_xml(XML_WITH_SYNTHETIC, int(fake_clock), lambda: fake_clock)


def test_parse_rejects_crypto_symbol(fake_clock):
    """Símbolos CRYPTO são rejeitados."""
    with pytest.raises(MyfxbookSymbolRejectedError, match="XYZ1.*not in FOREX whitelist"):
        parse_community_outlook_xml(XML_WITH_CRYPTO, int(fake_clock), lambda: fake_clock)


def test_parse_rejects_out_of_range_percentage(fake_clock):
    """Porcentagens fora de 0..100 são rejeitadas."""
    with pytest.raises(MyfxbookParseError, match="shortPercentage: out of range"):
        parse_community_outlook_xml(XML_INVALID_PCT, int(fake_clock), lambda: fake_clock)


def test_parse_rejects_nan(fake_clock):
    """NaN em campos numéricos é rejeitado."""
    with pytest.raises(MyfxbookParseError, match="shortPercentage: not a finite number"):
        parse_community_outlook_xml(XML_NAN, int(fake_clock), lambda: fake_clock)


def test_parse_rejects_xxe_entity(fake_clock):
    """ENTITIES XXE externas são bloqueadas (parser seguro)."""
    with pytest.raises(MyfxbookParseError, match="DOCTYPE"):
        parse_community_outlook_xml(XML_XXE, int(fake_clock), lambda: fake_clock)


def test_parse_rejects_internal_entity(fake_clock):
    """ENTITIES internas (DOCTYPE) são bloqueadas."""
    with pytest.raises(MyfxbookParseError, match="DOCTYPE"):
        parse_community_outlook_xml(XML_INTERNAL_ENTITY, int(fake_clock), lambda: fake_clock)


def test_parse_rejects_non_utf8_encoding(fake_clock):
    """Encoding não-UTF8 (ex: UTF-16) é rejeitado."""
    with pytest.raises(MyfxbookParseError, match="encoding"):
        parse_community_outlook_xml(XML_NON_UTF8, int(fake_clock), lambda: fake_clock)


def test_parse_rejects_large_xml(fake_clock):
    """XML > 1MB é rejeitado."""
    with pytest.raises(MyfxbookParseError, match="exceeds 1048576 bytes"):
        parse_community_outlook_xml(XML_TOO_LARGE, int(fake_clock), lambda: fake_clock)


def test_parse_missing_symbol_skipped(fake_clock):
    """Símbolo sem nome é ignorado (não quebra o parse)."""
    xml_no_name = b'''<?xml version="1.0" encoding="UTF-8"?>
<response error="false" message=""><community-outlook><symbols>
<symbol><shortPercentage>50</shortPercentage><longPercentage>50</longPercentage>
<shortVolume>100</shortVolume><longVolume>100</longVolume>
<longPositions>100</longPositions><shortPositions>100</shortPositions>
<totalPositions>200</totalPositions><avgShortPrice>1.0</avgShortPrice><avgLongPrice>1.0</avgLongPrice>
</symbol></symbols></community-outlook></response>'''
    symbols = parse_community_outlook_xml(xml_no_name, int(fake_clock), lambda: fake_clock)
    assert len(symbols) == 0


def test_parse_error_response_raises(fake_clock):
    """Resposta com error=true levanta erro."""
    xml_error = b'''<?xml version="1.0" encoding="UTF-8"?>
<response error="true" message="Invalid session"><community-outlook><symbols/></community-outlook></response>'''
    with pytest.raises(MyfxbookParseError, match="API error: Invalid session"):
        parse_community_outlook_xml(xml_error, int(fake_clock), lambda: fake_clock)


def test_parse_validates_fetched_at_finite_integer(fake_clock):
    """Parser valida fetched_at: inteiro finito, não booleano, não futuro, idade <= 3600."""
    now = int(fake_clock)
    
    # Boolean rejected
    with pytest.raises(MyfxbookParseError, match="fetched_at must be finite integer epoch"):
        parse_community_outlook_xml(SAMPLE_XML, True, lambda: fake_clock)
    
    # Future rejected
    with pytest.raises(MyfxbookParseError, match="in the future"):
        parse_community_outlook_xml(SAMPLE_XML, now + 100, lambda: fake_clock)
    
    # Age > 3600 rejected
    with pytest.raises(MyfxbookParseError, match="exceeds 3600s max"):
        parse_community_outlook_xml(SAMPLE_XML, now - 7200, lambda: fake_clock)
    
    # Float rejected
    with pytest.raises(MyfxbookParseError, match="fetched_at must be finite integer epoch"):
        parse_community_outlook_xml(SAMPLE_XML, 1.5, lambda: fake_clock)


def test_parse_validates_whitelist_subset(fake_clock):
    """Parser valida que whitelist injetada é subconjunto de FOREX_WHITELIST."""
    bad_whitelist = frozenset(["EURUSD", "XYZ1"])
    with pytest.raises(MyfxbookParseError, match="non-forex symbols"):
        parse_community_outlook_xml(SAMPLE_XML, int(fake_clock), lambda: fake_clock, whitelist=bad_whitelist)


# ===================== Testes Collector Guards =====================

def test_collector_disabled_by_default(temp_db, fake_clock):
    """Collector desabilitado por padrão (enabled=False)."""
    collector = MyfxbookSentimentCollector(temp_db, enabled=False, clock=lambda: fake_clock)
    with pytest.raises(MyfxbookDisabledError, match="disabled"):
        collector.parse_and_store(SAMPLE_XML)


def test_collector_disabled_no_table_created(temp_db, fake_clock):
    """Disabled construction não cria tabela nem faz commit."""
    collector = MyfxbookSentimentCollector(temp_db, enabled=False, clock=lambda: fake_clock)
    # Tabela não deve existir
    tables = temp_db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='myfxbook_sentiment_snapshots'").fetchall()
    assert len(tables) == 0


def test_collector_disabled_read_cache_returns_none(temp_db, fake_clock):
    """Disabled read/cache retorna None."""
    collector = MyfxbookSentimentCollector(temp_db, enabled=False, clock=lambda: fake_clock)
    assert collector.get_cached() is None
    assert collector.get_cached(force=True) is None


def test_collector_enabled_allows_parsing(temp_db, fake_clock):
    """Collector habilitado permite parsing."""
    collector = MyfxbookSentimentCollector(temp_db, enabled=True, clock=lambda: fake_clock)
    summary = collector.parse_and_store(SAMPLE_XML, fetched_at=int(fake_clock))
    assert isinstance(summary, MyfxbookContextSummary)
    assert len(summary.symbols) == 2
    assert summary.rate_limit_remaining == 99


def test_collector_rejects_non_binary_domain(temp_db, fake_clock):
    """market_domain deve ser 'binary'."""
    with pytest.raises(MyfxbookError, match="market_domain must be 'binary'"):
        MyfxbookSentimentCollector(temp_db, enabled=True, market_domain="other", clock=lambda: fake_clock)


def test_collector_rejects_non_forex_asset_class(temp_db, fake_clock):
    """asset_class deve ser 'forex'."""
    with pytest.raises(MyfxbookError, match="asset_class must be 'forex'"):
        MyfxbookSentimentCollector(temp_db, enabled=True, asset_class="equities", clock=lambda: fake_clock)


def test_collector_validates_whitelist_subset(temp_db, fake_clock):
    """Collector valida que whitelist injetada é subconjunto de FOREX_WHITELIST."""
    bad_whitelist = frozenset(["EURUSD", "XYZ1"])
    with pytest.raises(MyfxbookError, match="non-forex symbols"):
        MyfxbookSentimentCollector(temp_db, enabled=True, whitelist=bad_whitelist, clock=lambda: fake_clock)


def test_collector_validates_ttl_bounds(temp_db, fake_clock):
    """Collector valida TTL: 0 < ttl <= 3600, finito, não booleano."""
    with pytest.raises(MyfxbookError, match="ttl_s must be 0 < ttl"):
        MyfxbookSentimentCollector(temp_db, enabled=True, ttl_s=0, clock=lambda: fake_clock)
    with pytest.raises(MyfxbookError, match="ttl_s must be 0 < ttl"):
        MyfxbookSentimentCollector(temp_db, enabled=True, ttl_s=7200, clock=lambda: fake_clock)
    with pytest.raises(MyfxbookError, match="ttl_s must be finite number"):
        MyfxbookSentimentCollector(temp_db, enabled=True, ttl_s=float('inf'), clock=lambda: fake_clock)
    with pytest.raises(MyfxbookError, match="ttl_s must be finite number"):
        MyfxbookSentimentCollector(temp_db, enabled=True, ttl_s=True, clock=lambda: fake_clock)


def test_collector_whitelist_enforced(temp_db, fake_clock):
    """Whitelist explícita rejeita símbolos não-FOREX."""
    collector = MyfxbookSentimentCollector(temp_db, enabled=True, clock=lambda: fake_clock)
    with pytest.raises(MyfxbookSymbolRejectedError):
        collector.parse_and_store(XML_WITH_SYNTHETIC)


# ===================== Testes Rate Limit Integration =====================

def test_collector_enforces_rate_limit(temp_db, fake_clock):
    """Collector integra RateLimiter (100/24h)."""
    clock_val = [fake_clock]
    def clock():
        return clock_val[0]

    limiter = RateLimiter(clock, max_requests=3, window_s=RATE_LIMIT_WINDOW_S)
    collector = MyfxbookSentimentCollector(temp_db, enabled=True, clock=clock, rate_limiter=limiter)

    collector.parse_and_store(SAMPLE_XML, fetched_at=int(fake_clock))
    collector.parse_and_store(SAMPLE_XML, fetched_at=int(fake_clock))
    collector.parse_and_store(SAMPLE_XML, fetched_at=int(fake_clock))

    with pytest.raises(MyfxbookRateLimitError):
        collector.parse_and_store(SAMPLE_XML, fetched_at=int(fake_clock))


def test_collector_rate_limit_window_resets(temp_db, fake_clock):
    """Rate limit reseta após janela 24h."""
    clock_val = [fake_clock]
    def clock():
        return clock_val[0]

    limiter = RateLimiter(clock, max_requests=2, window_s=86400)
    collector = MyfxbookSentimentCollector(temp_db, enabled=True, clock=clock, rate_limiter=limiter)

    collector.parse_and_store(SAMPLE_XML, fetched_at=int(fake_clock))
    collector.parse_and_store(SAMPLE_XML, fetched_at=int(fake_clock))

    clock_val[0] += 86401  # Avança além da janela
    # Deve permitir novamente
    summary = collector.parse_and_store(SAMPLE_XML, fetched_at=int(clock_val[0]))
    assert summary.rate_limit_remaining == 1


# ===================== Testes Timestamp Validation =====================

def test_collector_rejects_future_timestamp(temp_db, fake_clock):
    """fetched_at no futuro é rejeitado (sem skew)."""
    collector = MyfxbookSentimentCollector(temp_db, enabled=True, clock=lambda: fake_clock)
    future = int(fake_clock) + 1
    with pytest.raises(MyfxbookTimestampError, match="in the future"):
        collector.parse_and_store(SAMPLE_XML, fetched_at=future)


def test_collector_rejects_expired_timestamp(temp_db, fake_clock):
    """fetched_at expirado (idade > TTL) é rejeitado."""
    collector = MyfxbookSentimentCollector(temp_db, enabled=True, ttl_s=3600, clock=lambda: fake_clock)
    old = int(fake_clock) - 7200  # 2h atrás, TTL=1h
    with pytest.raises(MyfxbookTimestampError, match="expired"):
        collector.parse_and_store(SAMPLE_XML, fetched_at=old)


def test_collector_uses_clock_when_fetched_at_none(temp_db, fake_clock):
    """Se fetched_at=None, usa clock() atual."""
    collector = MyfxbookSentimentCollector(temp_db, enabled=True, clock=lambda: fake_clock)
    summary = collector.parse_and_store(SAMPLE_XML, fetched_at=None)
    assert summary.fetched_at == int(fake_clock)


def test_collector_validates_fetched_at_type(temp_db, fake_clock):
    """Collector valida fetched_at: finito inteiro, não booleano."""
    collector = MyfxbookSentimentCollector(temp_db, enabled=True, clock=lambda: fake_clock)
    with pytest.raises(MyfxbookTimestampError, match="finite integer epoch"):
        collector.parse_and_store(SAMPLE_XML, fetched_at=True)
    with pytest.raises(MyfxbookTimestampError, match="finite integer epoch"):
        collector.parse_and_store(SAMPLE_XML, fetched_at=1.5)


# ===================== Testes Cache TTL =====================

def test_collector_cache_ttl_anchored_to_fetched_at(temp_db, fake_clock):
    """Cache TTL ancorado em fetched_at (não tempo de parse)."""
    clock_val = [fake_clock]
    def clock():
        return clock_val[0]

    collector = MyfxbookSentimentCollector(temp_db, enabled=True, ttl_s=3600, clock=clock)
    summary1 = collector.parse_and_store(SAMPLE_XML, fetched_at=int(fake_clock))
    assert collector._cache is not None
    assert collector._cache_fetched_at == int(fake_clock)

    # Cache válido dentro do TTL
    cached = collector.get_cached(force=False)
    assert cached is not None
    assert cached is summary1

    # Avança clock mas fetched_at continua o mesmo
    clock_val[0] += 1800  # 30 min depois
    cached = collector.get_cached(force=False)
    assert cached is not None  # Ainda válido (idade = 30min < 1h)

    # Avança além do TTL baseado em fetched_at
    clock_val[0] += 2000  # Total 38min + 30min = 68min > 1h
    cached = collector.get_cached(force=False)
    assert cached is None  # Expirado


def test_collector_cache_rejects_future_even_force(temp_db, fake_clock):
    """Cache rejeita future fetched_at mesmo com force=True."""
    clock_val = [fake_clock]
    def clock():
        return clock_val[0]
    collector = MyfxbookSentimentCollector(temp_db, enabled=True, ttl_s=3600, clock=clock)
    
    # Manually set future cache
    collector._cache = MyfxbookContextSummary((), int(fake_clock) + 100, "", 0)
    collector._cache_fetched_at = int(fake_clock) + 100
    
    cached = collector.get_cached(force=True)
    assert cached is None  # Future rejected even with force


def test_collector_cache_rejects_stale_even_force(temp_db, fake_clock):
    """Cache rejeita stale fetched_at mesmo com force=True."""
    clock_val = [fake_clock]
    def clock():
        return clock_val[0]
    collector = MyfxbookSentimentCollector(temp_db, enabled=True, ttl_s=3600, clock=clock)
    
    # Manually set stale cache
    collector._cache = MyfxbookContextSummary((), int(fake_clock) - 7200, "", 0)
    collector._cache_fetched_at = int(fake_clock) - 7200
    
    cached = collector.get_cached(force=True)
    assert cached is None  # Stale rejected even with force


# ===================== Testes Persistence =====================

def test_collector_persists_minimal_snapshots(temp_db, fake_clock):
    """Snapshots mínimos persistem: symbol, fetched_at, short_pct, long_pct, quality_flags."""
    collector = MyfxbookSentimentCollector(temp_db, enabled=True, clock=lambda: fake_clock)
    collector.parse_and_store(SAMPLE_XML, fetched_at=int(fake_clock))

    rows = temp_db.execute("SELECT * FROM myfxbook_sentiment_snapshots ORDER BY symbol").fetchall()
    assert len(rows) == 2
    for row in rows:
        # Apenas colunas mínimas
        assert set(row.keys()) == {"symbol", "fetched_at", "short_percentage", "long_percentage", "quality_flags"}
        assert row["quality_flags"] != ""


def test_collector_latest_from_db_uses_actual_clock(temp_db, fake_clock):
    """latest_from_db usa clock real, não parâmetro caller, não bypass TTL nem whitelist."""
    clock_val = [fake_clock]
    def clock():
        return clock_val[0]

    collector = MyfxbookSentimentCollector(temp_db, enabled=True, clock=clock, ttl_s=3600)
    collector.parse_and_store(SAMPLE_XML, fetched_at=int(fake_clock))

    # Caller tenta evadir freshness passando now_epoch no futuro
    clock_val[0] += 7200  # 2h depois
    latest = collector.latest_from_db(now_epoch=int(clock_val[0]) + 10000, max_age_s=7200)
    # Deve usar clock real (fake_clock + 7200) e TTL (3600), não now_epoch do caller
    # max_age efetivo = min(7200, 3600) = 3600
    # fetched_at = fake_clock, age = 7200 > 3600 -> deve retornar vazio
    assert len(latest) == 0


def test_collector_latest_from_db_enforces_whitelist(temp_db, fake_clock):
    """latest_from_db aplica whitelist na leitura."""
    collector = MyfxbookSentimentCollector(temp_db, enabled=True, clock=lambda: fake_clock)
    collector.parse_and_store(SAMPLE_XML, fetched_at=int(fake_clock))
    
    # Manually insert a non-whitelisted symbol
    temp_db.execute(
        "INSERT INTO myfxbook_sentiment_snapshots (symbol, fetched_at, short_percentage, long_percentage, quality_flags) "
        "VALUES (?, ?, ?, ?, ?)",
        ("XYZ1", int(fake_clock), 50.0, 50.0, "")
    )
    temp_db.commit()
    
    latest = collector.latest_from_db(int(fake_clock), max_age_s=3600)
    assert "XYZ1" not in latest  # Filtrado pela whitelist


def test_collector_latest_from_db_respects_ttl(temp_db, fake_clock):
    """latest_from_db não bypass TTL via max_age_s."""
    clock_val = [fake_clock]
    def clock():
        return clock_val[0]

    collector = MyfxbookSentimentCollector(temp_db, enabled=True, clock=clock, ttl_s=3600)
    collector.parse_and_store(SAMPLE_XML, fetched_at=int(fake_clock))
    
    clock_val[0] += 5000  # 5000s > 3600 TTL
    # Caller pede max_age_s=7200, mas TTL=3600 deve prevalecer
    latest = collector.latest_from_db(int(clock_val[0]), max_age_s=7200)
    assert len(latest) == 0  # TTL de 3600 prevalece sobre max_age_s=7200


# ===================== Testes Summary Output =====================

def test_summary_contains_warning_and_no_raw_data(temp_db, fake_clock):
    """Summary contém aviso retail e não expõe raw payload."""
    collector = MyfxbookSentimentCollector(temp_db, enabled=True, clock=lambda: fake_clock)
    summary = collector.parse_and_store(SAMPLE_XML, fetched_at=int(fake_clock))

    assert isinstance(summary, MyfxbookContextSummary)
    assert len(summary.symbols) == 2
    assert "retail sample only" in summary.warning.lower()
    assert "not win probabilities" in summary.warning.lower()
    assert "owner risk acceptance" in summary.warning.lower()
    assert "myfxbook.com/terms" in summary.warning
    # Não expõe raw XML nem account data
    assert not hasattr(summary, 'raw_xml')
    assert not hasattr(summary, 'account_data')


def test_summary_minimal_symbol_fields(temp_db, fake_clock):
    """Summary symbols têm apenas campos mínimos."""
    collector = MyfxbookSentimentCollector(temp_db, enabled=True, clock=lambda: fake_clock)
    summary = collector.parse_and_store(SAMPLE_XML, fetched_at=int(fake_clock))
    
    for sym in summary.symbols:
        # Apenas campos mínimos
        assert hasattr(sym, 'symbol')
        assert hasattr(sym, 'short_percentage')
        assert hasattr(sym, 'long_percentage')
        assert hasattr(sym, 'fetched_at')
        assert hasattr(sym, 'quality_flags')
        # NÃO tem volumes, posições, preços
        assert not hasattr(sym, 'short_volume')
        assert not hasattr(sym, 'long_volume')
        assert not hasattr(sym, 'long_positions')
        assert not hasattr(sym, 'short_positions')
        assert not hasattr(sym, 'total_positions')
        assert not hasattr(sym, 'avg_short_price')
        assert not hasattr(sym, 'avg_long_price')


def test_summary_rate_limit_remaining(temp_db, fake_clock):
    """Summary inclui rate_limit_remaining."""
    collector = MyfxbookSentimentCollector(temp_db, enabled=True, clock=lambda: fake_clock)
    summary = collector.parse_and_store(SAMPLE_XML, fetched_at=int(fake_clock))
    assert summary.rate_limit_remaining == 99


# ===================== Testes Factory =====================

def test_factory_returns_none_when_disabled(temp_db, fake_clock):
    """Factory retorna None se disabled."""
    collector = create_myfxbook_collector(temp_db, enabled=False, clock=lambda: fake_clock)
    assert collector is None


def test_factory_returns_none_wrong_domain(temp_db, fake_clock):
    """Factory retorna None se domain incorreto."""
    collector = create_myfxbook_collector(temp_db, enabled=True, market_domain="other", clock=lambda: fake_clock)
    assert collector is None


def test_factory_returns_collector_when_valid(temp_db, fake_clock):
    """Factory retorna collector quando válido."""
    collector = create_myfxbook_collector(temp_db, enabled=True, market_domain="binary", asset_class="forex", clock=lambda: fake_clock)
    assert isinstance(collector, MyfxbookSentimentCollector)


# ===================== Testes General Element Ignored =====================

def test_parse_ignores_general_element(fake_clock):
    """Elemento 'general' (dados de contas) é ignorado - não vaza."""
    xml_with_general = b'''<?xml version="1.0" encoding="UTF-8"?>
<response error="false" message="">
  <community-outlook>
    <general>
      <accounts>12345</accounts>
      <totalVolume>999999</totalVolume>
    </general>
    <symbols>
      <symbol>
        <name>EURUSD</name>
        <shortPercentage>55</shortPercentage>
        <longPercentage>44</longPercentage>
        <shortVolume>1142.58</shortVolume>
        <longVolume>905.47</longVolume>
        <longPositions>2932</longPositions>
        <shortPositions>3888</shortPositions>
        <totalPositions>2048</totalPositions>
        <avgShortPrice>1.3808</avgShortPrice>
        <avgLongPrice>1.4097</avgLongPrice>
      </symbol>
    </symbols>
  </community-outlook>
</response>'''
    symbols = parse_community_outlook_xml(xml_with_general, int(fake_clock), lambda: fake_clock)
    assert len(symbols) == 1
    assert symbols[0].symbol == "EURUSD"
    # general não deve aparecer nos resultados


# ===================== Testes Defaults =====================

def test_defaults_match_spec():
    """Verifica constantes padrão conforme especificação."""
    assert DEFAULT_TTL_S == 3600  # 1h conservative ceiling
    assert RATE_LIMIT_24H == 100
    assert RATE_LIMIT_WINDOW_S == 24 * 3600
    assert MAX_TTL_S == 3600
    assert MAX_RATE_LIMIT == 100
    assert MIN_RATE_WINDOW_S == 24 * 3600
    assert "EURUSD" in FOREX_WHITELIST
    assert "R_100" not in FOREX_WHITELIST
    assert "XYZ1" not in FOREX_WHITELIST


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-p", "no:cacheprovider"])



@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "utf-32"])
def test_encoded_internal_entity_rejected(fake_clock, encoding):
    attack = '<!DOCTYPE response [<!ENTITY x "owned">]><response error="false"><community-outlook><symbols/></community-outlook></response>'
    with pytest.raises(MyfxbookParseError):
        parse_community_outlook_xml(attack.encode(encoding), int(fake_clock), lambda: fake_clock)


def test_disabled_readers_never_read_existing_data(temp_db, fake_clock):
    active = MyfxbookSentimentCollector(temp_db, enabled=True, clock=lambda: fake_clock)
    active.parse_and_store(SAMPLE_XML)
    active.enabled = False
    assert active.get_cached() is None
    assert active.latest_from_db() == {}


def test_database_time_argument_cannot_extend_ttl(temp_db, fake_clock):
    now = [fake_clock]
    active = MyfxbookSentimentCollector(temp_db, enabled=True, clock=lambda: now[0])
    active.parse_and_store(SAMPLE_XML)
    now[0] += 3601
    assert active.latest_from_db(now_epoch=int(now[0])-1, max_age_s=7200) == {}
    assert active.get_cached(force=True) is None
