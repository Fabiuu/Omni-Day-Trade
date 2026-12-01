"""Trilho B2: parser puro da fonte publica CBOE VIX. PREPARADO, NAO
ativado: parser offline nao e licenca aprovada. Sem sockets na importacao,
sem chaves, sem ordens. Resposta fora do esperado falha fechado
(ValueError), nunca inventa valor.

Termos (policy_ref referencia a revisao feita; nao concede permissao):
- CBOE VIX CSV: endpoint 200 em 2026-11-07; termos PENDENTES de leitura
  humana (pagina JS nao lida).

Revisao de termos 2026-11-30 (update1): CONCLUIDA - NAO PERMITE o uso do
motor. cboe.com/terms/ secao 2 so permite ver/imprimir/baixar 1 copia para
uso pessoal nao comercial e proibe armazenar em sistema eletronico, criar
obra derivada (produto/servico/indice financeiro), usar para verificar
outros dados e redistribuir sem consentimento escrito previo;
cboe.com/global-disclaimers/ proibe reproduzir/distribuir/armazenar dados
sem permissao escrita; Market_Data_Policies.pdf classifica acesso por
maquina/motor automatizado sem display como Non-Display Usage (categoria
licenciada via Data Agreement). Parser CBOE permanece PREPARADO-INATIVO;
reativacao so com consentimento escrito da CBOE. Substituto decidido pelo
o dono: FRED VIXCLS - parser parse_vix_fred abaixo, com
citacao da fonte. VIXCLS tem a CBOE como fonte primaria e e distribuida
pelo Federal Reserve Bank of St. Louis sob os termos do FRED.
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone

from engine.data.evidence_contract import MAX_TTL, validate_evidence
from engine.data.extra_data_adapters import Metric, epoch, number

TTL_DAILY_S = 172800          # 48h: diário + margem
POLICY_CBOE_VIX = "cboe-terms-approved-dono-2026-11-07 (pessoal, sem derivado/redistribuição)"
ATTRIB_CBOE = "Fonte: CBOE VIX historical data (delayed)"


MAX_VIX_CSV_BYTES = 4_000_000


def parse_vix_csv(text: str, now, *, max_rows=5):
    """CSV diário da CBOE (DATE,OPEN,HIGH,LOW,CLOSE). Devolve (Metric,
    period_date) dos max_rows pregões mais recentes: a data é RÓTULO DE
    PERÍODO diário (UTC 00:00), não observação intradiária. Tipo, faixa e
    tamanho limitados; linha malformada ou data fora da janela falha fechado."""
    if type(max_rows) is not int or not 1 <= max_rows <= 30:
        raise ValueError("max_rows inteiro 1..30")
    if not isinstance(text, str) or len(text.encode()) > MAX_VIX_CSV_BYTES:
        raise ValueError("csv fora dos limites de tipo/tamanho")
    if "DATE,OPEN,HIGH,LOW,CLOSE" not in text[:64]:
        raise ValueError("cabeçalho VIX esperado")
    rows = list(csv.DictReader(io.StringIO(text)))
    if not 1 <= len(rows) <= 20000:
        raise ValueError("csv fora dos limites")
    out = []
    for row in rows[-max_rows:]:
        if not isinstance(row.get("DATE"), str) or not isinstance(row.get("CLOSE"), str):
            raise ValueError("linha VIX malformada")
        try:
            day = datetime.strptime(row["DATE"], "%m/%d/%Y")
        except ValueError:
            raise ValueError("data VIX inválida")
        stamp = epoch(int(day.replace(tzinfo=timezone.utc).timestamp()), now,
                      max_age=TTL_DAILY_S * 4)  # fim de semana/feriado
        close = number(row["CLOSE"], 0, 1000)
        period_date = day.strftime("%Y-%m-%d")
        out.append((Metric("CBOE", "VIX", "close", close, "index_points",
                           stamp, now, ATTRIB_CBOE), period_date))
    return out


def to_evidence_record(m: Metric, *, kind, asset_class, policy_ref,
                       source_ref, now, valid_until=None,
                       extra_payload=None) -> dict:
    """Metric -> registro validado pelo contrato canônico evidence_contract
    (T148, main 26a6f30). kind OBRIGATÓRIO e explícito (metric=1h, macro=48h):
    nunca reclassificar para passar TTL. TTL expira pelo evento
    (observed_at + MAX_TTL do kind), não pela montagem; valid_until explícito
    nunca excede o teto do kind. source_ref sem querystring (não carregar
    chaves). policy_ref referencia a revisão de termos; não concede permissão.
    Rejeição do gate vira ValueError com o motivo."""
    if not m.research_only:
        raise ValueError("estas fontes são research_only")
    if kind not in MAX_TTL:
        raise ValueError("kind fora do contrato")
    ttl = MAX_TTL[kind]
    expiry = int(valid_until) if valid_until is not None else m.observed_at + ttl
    if expiry - m.observed_at > ttl:
        raise ValueError("valid_until acima do TTL do kind")
    payload = {"metric": m.metric, "value": m.value, "unit": m.unit,
               "attribution": m.attribution}
    if extra_payload:
        if not isinstance(extra_payload, dict):
            raise ValueError("extra_payload deve ser objeto")
        reserved = {"metric", "value", "unit", "attribution"}
        if reserved & set(extra_payload):
            raise ValueError("extra_payload não pode sobrescrever campos validados")
        payload.update(extra_payload)
    record = {
        "kind": kind,
        "source": m.source,
        "source_ref": source_ref,
        "policy_ref": policy_ref,
        "symbol": m.symbol,
        "asset_class": asset_class,
        "observed_at": m.observed_at,
        "fetched_at": m.fetched_at,
        "valid_until": expiry,
        "payload": payload,
        "research_only": True,
    }
    check = validate_evidence(record, symbol=m.symbol,
                              asset_class=asset_class, now=now)
    if not check.accepted:
        raise ValueError(f"evidence rejeitado: {check.reason}")
    return check.record


# -- FRED VIXCLS (update1, 2026-11-30): substituto licenciado do VIX ----
POLICY_FRED_VIX = ("fred-terms-revisado-2026-11-30 (uso livre com citacao; "
                   "fonte primaria CBOE distribuida pelo St. Louis Fed)")
ATTRIB_FRED = ("Fonte: FRED VIXCLS (Federal Reserve Bank of St. Louis), "
               "fechamento diario")
FRED_VIX_HEADERS = ("observation_date,VIXCLS", "DATE,VIXCLS")


def parse_vix_fred(text, now, *, max_rows=5):
    """CSV diario do FRED para a serie VIXCLS (fredgraph.csv?id=VIXCLS):
    cabecalho observation_date,VIXCLS (legado DATE,VIXCLS); linhas
    AAAA-MM-DD,valor e '.' para dia sem dado. Devolve (Metric,
    period_date) dos max_rows pregões COM dado mais recentes, no mesmo
    contrato de parse_vix_csv (rotulo de periodo diario UTC 00:00).
    Falha fechado (ValueError) fora do esperado; nunca inventa valor."""
    if type(max_rows) is not int or not 1 <= max_rows <= 30:
        raise ValueError("max_rows inteiro 1..30")
    if not isinstance(text, str) or len(text.encode()) > MAX_VIX_CSV_BYTES:
        raise ValueError("csv fora dos limites de tipo/tamanho")
    if not any(text[:64].startswith(h) for h in FRED_VIX_HEADERS):
        raise ValueError("cabecalho VIXCLS esperado")
    rows = list(csv.DictReader(io.StringIO(text)))
    if not 1 <= len(rows) <= 20000:
        raise ValueError("csv fora dos limites")
    col_date, col_val = next(iter(rows[0].keys())), None
    for cand in ("VIXCLS",):
        if cand in rows[0]:
            col_val = cand
    if col_val is None:
        raise ValueError("coluna VIXCLS ausente")
    validos = [r for r in rows
               if isinstance(r.get(col_val), str) and r[col_val] != "."]
    out = []
    for row in validos[-max_rows:]:
        if not isinstance(row.get(col_date), str):
            raise ValueError("linha VIXCLS malformada")
        try:
            day = datetime.strptime(row[col_date], "%Y-%m-%d")
        except ValueError:
            raise ValueError("data VIXCLS invalida")
        stamp = epoch(int(day.replace(tzinfo=timezone.utc).timestamp()),
                      now, max_age=TTL_DAILY_S * 4)
        close = number(row[col_val], 0, 1000)
        period_date = day.strftime("%Y-%m-%d")
        # simbolo mantido "VIX" (o instrumento): drenos e consumidores
        # filtram por ele; a serie VIXCLS consta na atribuicao/politica.
        out.append((Metric("FRED", "VIX", "close", close,
                           "index_points", stamp, now, ATTRIB_FRED),
                    period_date))
    if not out:
        raise ValueError("serie VIXCLS sem dado valido")
    return out
