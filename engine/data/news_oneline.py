"""Formatador determinístico de notícias: uma linha por item, com timestamp.

Ideia 2 da fila (decisão registrada): cada notícia padronizada como resumo de UMA
linha com timestamp para os agentes, combinada com os coletores de fontes
aprovados já existentes. OFFLINE: sem rede, sem LLM — a "síntese" é o título
normalizado do item coletado (fonte pública não confiável, já marcada como
source_context='untrusted_public_news' pelo coletor).

Regras:
- linha: "[YYYY-MM-DD HH:MM UTC] título normalizado (fonte)"
- timestamp de published_epoch (epoch UTC int exato; bool/str/dict -> item pulado)
- título: whitespace colapsado, caracteres de controle removidos, cap de tamanho
- itens sem título (str não vazia) ou sem epoch válido são pulados
- link e attribution NUNCA entram na linha (metadados internos)
"""
from __future__ import annotations

from datetime import datetime, timezone

NEWS_ONELINE_MAX_TITLE = 160
NEWS_ONELINE_MAX_SOURCE = 40
NEWS_ONELINE_MAX_LINE = 220
NEWS_ONELINE_MAX_ITEMS = 5
# Range de epoch aceito: 1970-01-01 .. 2100-01-01 UTC. Fora dele (ex.: +-10**100)
# datetime.fromtimestamp daria OverflowError/OSError/ValueError e derrubaria o ciclo.
NEWS_ONELINE_EPOCH_MIN = 0
NEWS_ONELINE_EPOCH_MAX = 4102444800


def _normalize_text(text: str, cap: int) -> str:
    """Colapsa whitespace (incl. quebras de linha), remove controles, aplica cap."""
    collapsed = " ".join(text.split())
    cleaned = "".join(ch for ch in collapsed if ch.isprintable())
    return cleaned.strip()[:cap]


def format_news_item_oneline(item: dict) -> str | None:
    """Uma linha padronizada para um item de notícia, ou None se inválido."""
    if not isinstance(item, dict):
        return None
    title = item.get("title")
    if not isinstance(title, str) or not title.strip():
        return None
    title = _normalize_text(title, NEWS_ONELINE_MAX_TITLE)
    if not title:  # título só de controles/whitespace vira vazio após normalizar
        return None
    epoch = item.get("published_epoch")
    if type(epoch) is not int or not NEWS_ONELINE_EPOCH_MIN <= epoch <= NEWS_ONELINE_EPOCH_MAX:
        return None
    try:
        stamp = datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (OverflowError, OSError, ValueError):
        return None
    source = item.get("source")
    suffix = ""
    if isinstance(source, str) and source.strip():
        source = _normalize_text(source, NEWS_ONELINE_MAX_SOURCE)
        if source:
            suffix = f" ({source})"
    return f"[{stamp}] {title}{suffix}"[:NEWS_ONELINE_MAX_LINE]


def build_news_oneline_summary(news_items: list[dict], *, max_items: int = NEWS_ONELINE_MAX_ITEMS) -> str:
    """Resumo de notícias: uma linha por item (ordem recebida), '\n' entre linhas."""
    if type(max_items) is not int or not 1 <= max_items <= 50:
        raise ValueError("max_items invalido (1..50, inteiro)")
    if not isinstance(news_items, list):
        return ""
    lines = []
    for item in news_items:
        if len(lines) >= max_items:
            break
        line = format_news_item_oneline(item)
        if line is not None:
            lines.append(line)
    return "\n".join(lines)
