"""Registry of data sources with terms status and enabled defaults.

Only feeds explicitly approved by provider terms are enabled by default.
Others are candidates requiring owner risk acceptance (not provider permission).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class DataSource:
    """Immutable source definition with terms metadata."""
    id: str
    url: str
    category: str
    format: Literal["rss", "json", "xml"]
    policy_url: str
    license_reuse_summary: str
    attribution: str
    refresh_s: int
    terms_status: Literal["approved", "candidate", "pending", "audit_only"]
    enabled_default: bool


# Approved by provider terms for personal/demo reuse with attribution
APPROVED_SOURCES: tuple[DataSource, ...] = (
    DataSource(
        id="federal_reserve",
        url="https://www.federalreserve.gov/feeds/press_all.xml",
        category="central_bank",
        format="xml",
        policy_url="https://www.federalreserve.gov/disclaimer.htm",
        license_reuse_summary="Board domain public; cite source except third party/logos",
        attribution="Federal Reserve Board",
        refresh_s=900,
        terms_status="approved",
        enabled_default=True,
    ),
    DataSource(
        id="ecb",
        url="https://www.ecb.europa.eu/rss/press.html",
        category="central_bank",
        format="xml",
        policy_url="https://www.ecb.europa.eu/services/using-our-site/disclaimer/html/index.en.html",
        license_reuse_summary="Free use with accuracy/credit; modification noted; not authored doc; no logos/frame",
        attribution="European Central Bank",
        refresh_s=900,
        terms_status="approved",
        enabled_default=True,
    ),
    # v22x36f (item 2, fila aprovada): bancos centrais das moedas dos 25
    # pares Deriv. URLs e termos verificados em 2026-11-24.
    DataSource(
        id="rba_media",
        url="https://www.rba.gov.au/rss/rss-cb-media-releases.xml",
        category="central_bank",
        format="xml",
        policy_url="https://www.rba.gov.au/copyright/",
        license_reuse_summary="CC BY 4.0 com atribuicao; excecoes (logo, notas, terceiros, cash rate, dados financeiros) nao se aplicam a media releases",
        attribution="Reserve Bank of Australia",
        refresh_s=900,
        terms_status="approved",
        enabled_default=True,
    ),
    DataSource(
        id="boc_press",
        url="https://www.bankofcanada.ca/content_type/press-releases/feed/",
        category="central_bank",
        format="xml",
        policy_url="https://www.bankofcanada.ca/terms/",
        license_reuse_summary="Uso livre com atribuicao e precisao; aviso previo se revendido; sem logo; respeitar limites de frequencia",
        attribution="Bank of Canada",
        refresh_s=900,
        terms_status="approved",
        enabled_default=True,
    ),
    DataSource(
        id="snb_news",
        url="https://www.snb.ch/public/rss/en/news",
        category="central_bank",
        format="xml",
        policy_url="https://www.snb.ch/en/srv/disclaimer_copyright",
        license_reuse_summary="Uso nao-comercial permitido com referencia a fonte",
        attribution="Swiss National Bank",
        refresh_s=900,
        terms_status="approved",
        enabled_default=True,
    ),
    DataSource(
        id="boj_whatsnew",
        url="https://www.boj.or.jp/en/rss/whatsnew.xml",
        category="central_bank",
        format="xml",
        policy_url="https://www.boj.or.jp/en/about/copyright.htm",
        license_reuse_summary="Copia/reproducao permitida com credito a fonte; uso comercial pede permissao previa; sem alterar o conteudo",
        attribution="Bank of Japan",
        refresh_s=900,
        terms_status="approved",
        enabled_default=True,
    ),
    DataSource(
        id="rbnz_news",
        url="https://www.rbnz.govt.nz/feeds/news",
        category="central_bank",
        format="xml",
        policy_url="https://www.rbnz.govt.nz/copyright",
        license_reuse_summary="Reproducao permitida com reconhecimento da fonte e sem uso enganoso; termos cobrem web feeds explicitamente",
        attribution="Reserve Bank of New Zealand",
        refresh_s=900,
        terms_status="approved",
        enabled_default=True,
    ),
)

# Candidate: owner accepts personal-use risk, NOT provider permission
CANDIDATE_SOURCES: tuple[DataSource, ...] = (
    DataSource(
        id="bbc_business",
        url="https://feeds.bbci.co.uk/news/business/rss.xml",
        category="business",
        format="xml",
        policy_url="https://www.bbc.co.uk/usingthebbc/terms-of-use/",
        license_reuse_summary="Requires permission for computer analysis/AI; owner_risk_accepted_not_provider_license",
        attribution="BBC",
        refresh_s=900,
        terms_status="candidate",
        enabled_default=False,
    ),
    DataSource(
        id="bbc_world",
        url="https://feeds.bbci.co.uk/news/world/rss.xml",
        category="world",
        format="xml",
        policy_url="https://www.bbc.co.uk/usingthebbc/terms-of-use/",
        license_reuse_summary="Requires permission for computer analysis/AI; owner_risk_accepted_not_provider_license",
        attribution="BBC",
        refresh_s=900,
        terms_status="candidate",
        enabled_default=False,
    ),
    # v22x36f (item 2): BoE exige permissao formal por formulario para
    # reproduzir material (bankofengland.co.uk/legal, lido 2026-11-24);
    # DESLIGADO ate decisao explicita do dono (risco dele, nao permissao).
    DataSource(
        id="boe_news",
        url="https://www.bankofengland.co.uk/rss/news",
        category="central_bank",
        format="xml",
        policy_url="https://www.bankofengland.co.uk/legal",
        license_reuse_summary="Reproducao exige permissao formal (formulario no site); candidato desligado aguardando decisao do dono",
        attribution="Bank of England",
        refresh_s=900,
        terms_status="candidate",
        enabled_default=False,
    ),
)

# Audit only: FED terms updated June 2024 restrict AI dev/training/caching
AUDIT_ONLY_SOURCES: tuple[DataSource, ...] = (
    DataSource(
        id="fred",
        url="https://fred.stlouisfed.org/docs/api/terms_of_use.html",  # audit page, endpoint not yet verified
        category="economic",
        format="json",
        policy_url="https://fred.stlouisfed.org/docs/api/terms_of_use.html",
        license_reuse_summary="June 2024 notice restricts AI development/training and caching; audit only without key",
        attribution="Federal Reserve Bank of St. Louis",
        refresh_s=3600,
        terms_status="audit_only",
        enabled_default=False,
    ),
)

# Macro sources (read-only, disabled by default, no key/credential, no redistribution)
# BCB SGS: https://api.bcb.gov.br/dados/serie/bcdata.sgs.{codigo}/dados/ultimos/{n}?formato=json
#   Docs: https://dadosabertos.bcb.gov.br/dataset/sgs
#   Terms: NAO confirmados (pagina de termos nao carregou; FAQ do portal diz apenas 'licenca aberta')
#   Limits: até 20000 registros/req; janela 10 anos para séries diárias; códigos ex: 11=Selic, 432=IPCA, 21629=CDI
#   Status: termos nao confirmados; desligada; sem redistribuicao
MACRO_SOURCES: tuple[DataSource, ...] = (
    DataSource(
        id="bcb_sgs",
        url="https://api.bcb.gov.br/dados/serie/bcdata.sgs.11/dados/ultimos/100?formato=json",
        category="central_bank",
        format="json",
        policy_url="https://dadosabertos.bcb.gov.br/termo-de-uso",
        license_reuse_summary="Termos nao confirmados (portal cita licenca aberta, exata nao verificada); desligada; sem redistribuicao",
        attribution="Banco Central do Brasil",
        refresh_s=3600,
        terms_status="candidate",
        enabled_default=False,
    ),
    # IBGE SIDRA: https://servicodados.ibge.gov.br/api/v3/agregados/{agregado}/periodos/{periodo}/variaveis/{variavel}
    #   Docs: https://servicodados.ibge.gov.br/api/docs/
    #   Terms: nao confirmados
    #   Limits: sem chave; rate limit não publicado; agregados ex: 1737=IPCA, 1384=PIB
    #   Status: termos nao confirmados (API v3 docs lidas 2026-11-06; uso educacional/pessoal presumido)
    DataSource(
        id="ibge_sidra",
        url="https://servicodados.ibge.gov.br/api/v3/agregados/1737/periodos/last%2012/variaveis/63?localidades=N1[all]",
        category="economic",
        format="json",
        policy_url="https://servicodados.ibge.gov.br/api/docs/versao-3",
        license_reuse_summary="Termos nao confirmados; desligada; sem redistribuicao",
        attribution="IBGE",
        refresh_s=86400,
        terms_status="candidate",
        enabled_default=False,
    ),
    # BLS API v1: https://api.bls.gov/publicAPI/v1/timeseries/data/
    #   Docs: https://www.bls.gov/developers/api_signature_v1.htm
    #   Terms: https://www.bls.gov/developers/termsOfService.htm — domínio público, citar fonte e data acesso
    #   Limits (sem chave): a confirmar; séries ex: LNS14000000=desemprego, CES0000000001=payroll, CUUR0000SA0=CPI
    #   Status: termos BLS lidos em bls.gov (citar data de acesso + aviso, sem logo, nao modificar, respeitar limites); desligada
    DataSource(
        id="bls_v1",
        url="https://api.bls.gov/publicAPI/v1/timeseries/data/",
        category="economic",
        format="json",
        policy_url="https://www.bls.gov/developers/termsOfService.htm",
        license_reuse_summary="Termos BLS: citar data de acesso e aviso de que BLS nao garante dados derivados; sem logo; nao modificar; respeitar limites; desligada",
        attribution="U.S. Bureau of Labor Statistics",
        refresh_s=86400,
        terms_status="candidate",
        enabled_default=False,
    ),
)

# Pending: prefer original permitted data over invented API URLs
PENDING_SOURCES: tuple[DataSource, ...] = (
    DataSource(
        id="agencia_brasil_economia",
        url="https://agenciabrasil.ebc.com.br/rss/economia/feed.xml",
        category="economia",
        format="xml",
        policy_url="https://agenciabrasil.ebc.com.br/sobre",
        license_reuse_summary="Pending review; original government source preferred",
        attribution="Agência Brasil",
        refresh_s=900,
        terms_status="pending",
        enabled_default=False,
    ),
    DataSource(
        id="agencia_brasil_internacional",
        url="https://agenciabrasil.ebc.com.br/rss/internacional/feed.xml",
        category="internacional",
        format="xml",
        policy_url="https://agenciabrasil.ebc.com.br/sobre",
        license_reuse_summary="Pending review; original government source preferred",
        attribution="Agência Brasil",
        refresh_s=900,
        terms_status="pending",
        enabled_default=False,
    ),
    DataSource(
        id="cnbc_markets",
        url="https://www.cnbc.com/id/100003114/device/rss/rss.html",
        category="markets",
        format="xml",
        policy_url="https://www.cnbc.com/terms/",
        license_reuse_summary="Pending review; original data preferred not pro URL API invented",
        attribution="CNBC",
        refresh_s=900,
        terms_status="pending",
        enabled_default=False,
    ),
)


# Bounded master list: approved + candidates + audit_only + macro + pending (fixed order)
ALL_SOURCES: tuple[DataSource, ...] = (
    APPROVED_SOURCES + CANDIDATE_SOURCES + AUDIT_ONLY_SOURCES + MACRO_SOURCES + PENDING_SOURCES
)


# v22x36f (item 2): moeda ISO -> fonte oficial de banco central.
# MXN e PLN NAO tem feed oficial de comunicados localizado (Banxico so
# publica RSS de indicadores estatisticos; rss.nbp.pl so tabelas de
# cambio): pares com essas moedas seguem cobertos so pela outra perna.
CURRENCY_SOURCES: tuple[tuple[str, str], ...] = (
    ("federal_reserve", "USD"),
    ("ecb", "EUR"),
    ("rba_media", "AUD"),
    ("boc_press", "CAD"),
    ("snb_news", "CHF"),
    ("boj_whatsnew", "JPY"),
    ("rbnz_news", "NZD"),
    ("boe_news", "GBP"),
)


def currency_news_sources(currencies) -> tuple[str, ...]:
    """Sorted official central-bank source ids for the given ISO currencies."""
    return tuple(sorted(src for src, cur in CURRENCY_SOURCES
                        if cur in currencies))


def approved_feeds() -> list[tuple[str, str]]:
    """Return (name, url) tuples for approved sources only, suitable for NewsSentimentCollector."""
    return [(src.id, src.url) for src in APPROVED_SOURCES]


def candidate_feeds() -> list[tuple[str, str]]:
    """Return (name, url) tuples for candidate sources (owner risk accepted)."""
    return [(src.id, src.url) for src in CANDIDATE_SOURCES]


def macro_feeds() -> list[tuple[str, str]]:
    """Return (name, url) tuples for macro sources (disabled by default)."""
    return [(src.id, src.url) for src in MACRO_SOURCES]


def all_feeds() -> list[tuple[str, str]]:
    """Return (name, url) tuples for all registered sources (bounded list)."""
    return [(src.id, src.url) for src in ALL_SOURCES if src.format == "xml"]


def get_source_by_id(source_id: str) -> DataSource | None:
    """Lookup source by ID."""
    for src in ALL_SOURCES:
        if src.id == source_id:
            return src
    return None


def enabled_by_default() -> tuple[DataSource, ...]:
    """Sources with enabled_default=True."""
    return tuple(src for src in ALL_SOURCES if src.enabled_default)
