"""
news/fetchers/newsletter_fetcher.py

Fetches practitioner newsletters, technical blogs, and AI digests via RSS/Atom.
Covers: The Batch, Import AI, Ben's Bites, TLDR AI, Simon Willison, Lilian Weng,
        Chip Huyen, Sebastian Raschka, Last Week in AI, The Gradient, Ahead of AI.
"""
from __future__ import annotations
import logging
from datetime import datetime
from typing import Dict, List, Optional
from core.fetcher.base import FetchedItem
from .rss_fetcher import RSSNewsFetcher

logger = logging.getLogger(__name__)

NEWSLETTER_FEEDS: Dict[str, Dict[str, str]] = {
    "the_batch": {"name": "The Batch (DeepLearning.AI)", "url": "https://www.deeplearning.ai/the-batch/feed/", "website": "https://www.deeplearning.ai/the-batch/", "source_type": "independent_analysis"},
    "import_ai": {"name": "Import AI (Jack Clark)", "url": "https://jack-clark.net/feed/", "website": "https://jack-clark.net/", "source_type": "independent_analysis"},
    "bens_bites": {"name": "Ben's Bites", "url": "https://www.bensbites.com/feed", "website": "https://www.bensbites.com/", "source_type": "independent_analysis"},
    "tldr_ai": {"name": "TLDR AI Newsletter", "url": "https://tldr.tech/api/rss/ai", "website": "https://tldr.tech/ai", "source_type": "independent_analysis"},
    "simon_willison": {"name": "Simon Willison's Weblog", "url": "https://simonwillison.net/atom/everything/", "website": "https://simonwillison.net/", "source_type": "independent_analysis"},
    "lilian_weng": {"name": "Lilian Weng's Blog (Lil'Log)", "url": "https://lilianweng.github.io/index.xml", "website": "https://lilianweng.github.io/", "source_type": "independent_analysis"},
    "chip_huyen": {"name": "Chip Huyen's Blog", "url": "https://huyenchip.com/feed.xml", "website": "https://huyenchip.com/blog/", "source_type": "independent_analysis"},
    "sebastian_raschka_sub": {"name": "Ahead of AI (Sebastian Raschka)", "url": "https://magazine.sebastianraschka.com/feed", "website": "https://magazine.sebastianraschka.com/", "source_type": "independent_analysis"},
    "the_gradient": {"name": "The Gradient", "url": "https://thegradient.pub/rss/", "website": "https://thegradient.pub/", "source_type": "independent_analysis"},
    "last_week_in_ai_news": {"name": "Last Week in AI Newsletter", "url": "https://lastweekin.ai/feed", "website": "https://lastweekin.ai/", "source_type": "independent_analysis"},
    "carlos_ml": {"name": "Carlos AI Newsletter", "url": "https://www.theaivalley.com/feed", "website": "https://www.theaivalley.com/", "source_type": "independent_analysis"},
    "ai_tidbits": {"name": "AI Tidbits", "url": "https://www.aitidbits.ai/feed", "website": "https://www.aitidbits.ai/", "source_type": "independent_analysis"},
    "interconnects": {"name": "Interconnects (Nathan Lambert)", "url": "https://www.interconnects.ai/feed", "website": "https://www.interconnects.ai/", "source_type": "independent_analysis"},
    "aidan_mclau": {"name": "Gradient Flow", "url": "https://gradientflow.com/feed/", "website": "https://gradientflow.com/", "source_type": "independent_analysis"},
    "one_useful_thing": {"name": "One Useful Thing (Ethan Mollick)", "url": "https://www.oneusefulthing.org/feed", "website": "https://www.oneusefulthing.org/", "source_type": "independent_analysis"},
}

class NewsletterFetcher:
    """
    Fetches practitioner newsletters and technical blogs via RSS/Atom.

    Primary API (DB-driven, runtime):
      fetch_all_active()        — queries NewsSource(category="newsletter", is_active=True)

    Legacy shim (seed dict):
      fetch_newsletter(key)     — still works for backward compat / tests
      fetch_all()               — delegates to fetch_all_active()
    """

    @classmethod
    def fetch_all_active(cls, since: Optional[datetime] = None) -> Dict[str, List[FetchedItem]]:
        """DB-driven: fetch all active newsletter sources from NewsSource table."""
        try:
            from news.models import NewsSource
        except ImportError:
            logger.warning("NewsSource model not available; falling back to dict-based fetch")
            return cls._fetch_all_dict(since=since)

        sources = NewsSource.objects.filter(category="newsletter", is_active=True)
        results: Dict[str, List[FetchedItem]] = {}
        for source in sources:
            if not source.feed_url:
                continue
            try:
                fetcher = RSSNewsFetcher(feed_url=source.feed_url, source_name=source.name)
                items = fetcher.fetch_new_items(since=since)
                for item in items:
                    item.raw_metadata["platform"] = "newsletter"
                    item.raw_metadata["source_tier"] = source.source_type or "independent_analysis"
                    item.raw_metadata["news_source_id"] = source.pk
                    item.raw_metadata["news_source_slug"] = source.slug
                results[source.slug] = items
            except Exception as exc:
                logger.warning("Error fetching newsletter source '%s': %s", source.name, exc)
                results[source.slug] = []
        return results

    @classmethod
    def _fetch_all_dict(cls, since: Optional[datetime] = None) -> Dict[str, List[FetchedItem]]:
        """Pure-dict fallback."""
        results: Dict[str, List[FetchedItem]] = {}
        for key in NEWSLETTER_FEEDS:
            try:
                results[key] = cls.fetch_newsletter(key, since=since)
            except Exception as exc:
                logger.warning("Error fetching newsletter '%s': %s", key, exc)
                results[key] = []
        return results

    @classmethod
    def fetch_newsletter(cls, key: str, since: Optional[datetime] = None) -> List[FetchedItem]:
        info = NEWSLETTER_FEEDS.get(key)
        if not info:
            logger.warning(f"Unknown newsletter key: {key}")
            return []
        fetcher = RSSNewsFetcher(feed_url=info["url"], source_name=info["name"])
        items = fetcher.fetch_new_items(since=since)
        for item in items:
            item.raw_metadata["platform"] = "newsletter"
            item.raw_metadata["source_tier"] = info.get("source_type", "independent_analysis")
            item.raw_metadata["newsletter_key"] = key
        return items

    @classmethod
    def fetch_all(cls, since: Optional[datetime] = None) -> Dict[str, List[FetchedItem]]:
        """Delegates to DB-driven fetch_all_active()."""
        return cls.fetch_all_active(since=since)
