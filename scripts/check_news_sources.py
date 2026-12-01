#!/usr/bin/env python3
"""Check Fed and ECB news sources - read-only verification.

Usage: python scripts/check_news_sources.py

Prints per source:
- URL
- HTTP status
- Number of items
- Title/date of most recent item
- How many pass the BINARY domain filter
"""
from __future__ import annotations

import asyncio
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx

# Add engine to path
sys.path.insert(0, "/workspaces/omni-t70")

from engine.data.source_registry import get_source_by_id, ALL_SOURCES

USER_AGENT = "OmniDayT/1.0 (personal demo project) - news source check"


def _epoch(value: str) -> int | None:
    """Parse RFC/ISO date to epoch seconds."""
    try:
        parsed = parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return int(parsed.timestamp())
    except (TypeError, ValueError, OverflowError):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return int(parsed.timestamp())
        except (TypeError, ValueError, OverflowError):
            return None


def _filter_news_items(news_items: list[dict], domain: str = "BINARY") -> list[dict]:
    """Filter items compatible with BINARY domain (same logic as Orchestrator)."""
    categories = {src.id.lower(): src.category for src in ALL_SOURCES}
    aliases = {
        "fed": "central_bank", "ecb": "central_bank",
        "bbcbusiness": "business", "bbcworld": "world", "cnbcmarkets": "markets",
        "agenciabrasileconomia": "economia", "agenciabrasilinternacional": "internacional"
    }
    categories.update(aliases)
    shared = {"central_bank", "economic", "geopolitics", "business", "markets", "world", "economia", "internacional"}
    allowed = shared | {"binary"}
    result = []
    for item in news_items:
        if not isinstance(item, dict):
            continue
        source_category = categories.get(str(item.get("source", "")).lower(), "")
        explicit_category = str(item.get("category", "")).lower()
        if source_category and explicit_category and source_category != explicit_category:
            continue
        if source_category and source_category not in allowed:
            continue
        if explicit_category and explicit_category not in allowed:
            continue
        if (explicit_category or source_category) in allowed:
            result.append(dict(item))
    return result


async def check_source(source_id: str, client: httpx.AsyncClient) -> dict:
    """Check a single source and return results."""
    source = get_source_by_id(source_id)
    if not source:
        return {"source_id": source_id, "error": "Source not found in registry"}

    result = {
        "source_id": source_id,
        "url": source.url,
        "category": source.category,
        "format": source.format,
    }

    try:
        response = await client.get(source.url, headers={"User-Agent": USER_AGENT})
        result["http_status"] = response.status_code
        response.raise_for_status()

        if source.format == "xml":
            root = ET.fromstring(response.content)
            items = []
            for item in root.findall(".//item")[:50]:
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                published = (item.findtext("pubDate") or item.findtext("published") or "").strip()
                if title and link:
                    items.append({
                        "source": source_id,
                        "title": title,
                        "link": link,
                        "published": published,
                        "category": source.category,
                    })

            result["item_count"] = len(items)
            if items:
                # Find most recent by parsing dates
                items_with_epoch = [(item, _epoch(item["published"])) for item in items]
                items_with_epoch = [(i, e) for i, e in items_with_epoch if e is not None]
                if items_with_epoch:
                    items_with_epoch.sort(key=lambda x: x[1], reverse=True)
                    most_recent = items_with_epoch[0][0]
                    result["most_recent_title"] = most_recent["title"]
                    result["most_recent_published"] = most_recent["published"]
                else:
                    # Fallback to first item if no parseable dates
                    result["most_recent_title"] = items[0]["title"]
                    result["most_recent_published"] = items[0]["published"]

            # Filter by BINARY domain
            filtered = _filter_news_items(items, "BINARY")
            result["binary_filter_pass"] = len(filtered)
            result["binary_filter_total"] = len(items)

        else:
            result["error"] = f"Unsupported format: {source.format}"

    except httpx.HTTPStatusError as e:
        result["http_status"] = e.response.status_code
        result["error"] = f"HTTP {e.response.status_code}"
    except httpx.RequestError as e:
        result["error"] = f"Request error: {type(e).__name__}: {e}"
    except ET.ParseError as e:
        result["error"] = f"XML parse error: {e}"
    except Exception as e:
        result["error"] = f"{type(e).__name__}: {e}"

    return result


async def main() -> int:
    """Main entry point."""
    print("=" * 80)
    print("Omni Day Trade - News Source Live Check")
    print(f"UTC Timestamp: {datetime.now(timezone.utc).isoformat()}")
    print("=" * 80)
    print()

    # Only check approved sources (Fed and ECB)
    approved_ids = ["federal_reserve", "ecb"]

    timeout = httpx.Timeout(20.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        tasks = [check_source(sid, client) for sid in approved_ids]
        results = await asyncio.gather(*tasks, return_exceptions=True)

    all_passed = True
    for i, result in enumerate(results):
        sid = approved_ids[i]
        if isinstance(result, Exception):
            print(f"[{sid}] ERROR: {type(result).__name__}: {result}")
            all_passed = False
            continue

        print(f"[{sid}] {result.get('url', 'N/A')}")
        print(f"  HTTP Status: {result.get('http_status', 'N/A')}")
        if "error" in result:
            print(f"  ERROR: {result['error']}")
            all_passed = False
        else:
            print(f"  Items found: {result.get('item_count', 0)}")
            print(f"  Most recent: {result.get('most_recent_title', 'N/A')}")
            print(f"  Published:   {result.get('most_recent_published', 'N/A')}")
            print(f"  BINARY filter: {result.get('binary_filter_pass', 0)}/{result.get('binary_filter_total', 0)} passed")
        print()

    print("=" * 80)
    if all_passed:
        print("All approved sources (Fed, ECB) reachable and parseable.")
    else:
        print("Some sources failed - check errors above.")
    print("=" * 80)

    return 0 if all_passed else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
