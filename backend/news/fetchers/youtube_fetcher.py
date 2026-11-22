"""
news/fetchers/youtube_fetcher.py

Fetches AI video summaries and releases from 29 channels across 5 categories
using YouTube's official public XML feeds:
Fetches AI video summaries from YouTube channels using the official public XML feeds:
  https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL_ID}

No API key or quota required. 100% Free-Tier & brittle-free.

Categories: research_explainer, developer, ai_news, long_form, ai_company
── Architecture ────────────────────────────────────────────────────────────────
  YOUTUBE_CHANNELS dict  →  Seed/bootstrap data only
                             Used exclusively by: seed_all_sources management command
                             NOT read at fetch-time.

  NewsSource table (DB)  →  Single source of truth at runtime
                             Query: NewsSource.objects.filter(category="youtube", is_active=True)
                             Manage via: Django Admin / API — no code changes needed.

  To add a new channel:  INSERT a row in Django Admin. No deploy required.
  To pause a channel:    Toggle is_active=False in Django Admin.
── ─────────────────────────────────────────────────────────────────────────────
"""

from __future__ import annotations

import logging
import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Dict, List, Optional

from core.fetcher.base import FetchedItem

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# SEED DATA — used only by `python manage.py seed_all_sources`
# DO NOT use this dict in fetch logic. Query NewsSource DB instead.
# ---------------------------------------------------------------------------
YOUTUBE_CHANNELS: Dict[str, Dict[str, str]] = {
    # --- Deep Technical / Research-Focused ---
    "two_minute_papers": {"name": "Two Minute Papers", "channel_id": "UCbfYPyITQ-7l4upoX8nvctg", "category": "research_explainer"},
    "yannic_kilcher": {"name": "Yannic Kilcher", "channel_id": "UCZHmQk67mSJgfCCTn7xBfew", "category": "research_explainer"},
    "andrej_karpathy": {"name": "Andrej Karpathy", "channel_id": "UCEWpbFLzoYGPfuWUMFPSaoA", "category": "research_explainer"},
    "3blue1brown": {"name": "3Blue1Brown", "channel_id": "UCYO_jab_esuFRV4b17AJtAg", "category": "research_explainer"},
    "statquest": {"name": "StatQuest with Josh Starmer", "channel_id": "UCtYLUTtgS3k1Fg4y5tAhLbw", "category": "research_explainer"},
    "ai_explained": {"name": "AI Explained", "channel_id": "UCNJ1Ymd5yFuUPtn21xtRbbw", "category": "research_explainer"},
    "ml_street_talk": {"name": "Machine Learning Street Talk", "channel_id": "UCMLtBahI5DMrt0NPvDSoIRQ", "category": "research_explainer"},
    "umar_jamil": {"name": "Umar Jamil", "channel_id": "UCMmksk-jeHoA-JKI96s73EA", "category": "research_explainer"},
    "sentdex": {"name": "Sentdex", "channel_id": "UCfzlCWGWYyIQ0aLC5w48gBQ", "category": "research_explainer"},

    "yannic_kilcher":    {"name": "Yannic Kilcher",    "channel_id": "UCZHmQk67mSJgfCCTn7xBfew", "category": "research_explainer"},
    "andrej_karpathy":   {"name": "Andrej Karpathy",   "channel_id": "UCEWpbFLzoYGPfuWUMFPSaoA", "category": "research_explainer"},
    "3blue1brown":       {"name": "3Blue1Brown",        "channel_id": "UCYO_jab_esuFRV4b17AJtAg", "category": "research_explainer"},
    "statquest":         {"name": "StatQuest with Josh Starmer", "channel_id": "UCtYLUTtgS3k1Fg4y5tAhLbw", "category": "research_explainer"},
    "ai_explained":      {"name": "AI Explained",       "channel_id": "UCNJ1Ymd5yFuUPtn21xtRbbw", "category": "research_explainer"},
    "ml_street_talk":    {"name": "Machine Learning Street Talk", "channel_id": "UCMLtBahI5DMrt0NPvDSoIRQ", "category": "research_explainer"},
    "umar_jamil":        {"name": "Umar Jamil",         "channel_id": "UCMmksk-jeHoA-JKI96s73EA", "category": "research_explainer"},
    "sentdex":           {"name": "Sentdex",             "channel_id": "UCfzlCWGWYyIQ0aLC5w48gBQ", "category": "research_explainer"},
    # --- Practitioner / Developer-Focused ---
    "fireship": {"name": "Fireship", "channel_id": "UCsBjURrPoezykLs9EqgamOA", "category": "developer"},
    "sebastian_raschka": {"name": "Sebastian Raschka", "channel_id": "UCU2Y9kBiIjJMoEBMsNQdolA", "category": "developer"},
    "code_with_aarohi": {"name": "Weights & Biases", "channel_id": "UCBPRJjIWfyNG4X-CRbnpkbg", "category": "developer"},
    "pytorch_official": {"name": "PyTorch", "channel_id": "UCWXI5YeOsh03QvJ59PMaXFw", "category": "developer"},
    "huggingface_official": {"name": "Hugging Face", "channel_id": "UCHlNU7kIjhwkMbjV7tn7c0Q", "category": "developer"},
    "deeplearning_ai": {"name": "DeepLearning.AI", "channel_id": "UCcIXc5mABovQSuiS-XW6fEg", "category": "developer"},
    "code_bullet_official": {"name": "Aleksa Gordić (The AI Epiphany)", "channel_id": "UCj8shE7aIn4Yawwbo2FIw_A", "category": "developer"},

    "fireship":              {"name": "Fireship",                      "channel_id": "UCsBjURrPoezykLs9EqgamOA", "category": "developer"},
    "sebastian_raschka":     {"name": "Sebastian Raschka",             "channel_id": "UCU2Y9kBiIjJMoEBMsNQdolA", "category": "developer"},
    "code_with_aarohi":      {"name": "Weights & Biases",              "channel_id": "UCBPRJjIWfyNG4X-CRbnpkbg", "category": "developer"},
    "pytorch_official":      {"name": "PyTorch",                       "channel_id": "UCWXI5YeOsh03QvJ59PMaXFw", "category": "developer"},
    "huggingface_official":  {"name": "Hugging Face",                  "channel_id": "UCHlNU7kIjhwkMbjV7tn7c0Q", "category": "developer"},
    "deeplearning_ai":       {"name": "DeepLearning.AI",               "channel_id": "UCcIXc5mABovQSuiS-XW6fEg", "category": "developer"},
    "code_bullet_official":  {"name": "Aleksa Gordić (The AI Epiphany)", "channel_id": "UCj8shE7aIn4Yawwbo2FIw_A", "category": "developer"},
    # --- AI News & Trends ---
    "matt_wolfe": {"name": "Matt Wolfe", "channel_id": "UCMuBFTN5AAId-RIW0G7K8sQ", "category": "ai_news"},
    "ai_jason": {"name": "AI Jason", "channel_id": "UCbkEWxVfVEWC9bXnAoBpBmg", "category": "ai_news"},
    "the_ai_grid": {"name": "The AI Grid", "channel_id": "PLOVaN_N7T4UE6kY4RVbH2jDiHRaJFOY0", "category": "ai_news"},
    "wes_roth": {"name": "Wes Roth", "channel_id": "UCgTa2E8JdoIpCGMB-UTh3PA", "category": "ai_news"},

    "matt_wolfe":   {"name": "Matt Wolfe",   "channel_id": "UCMuBFTN5AAId-RIW0G7K8sQ", "category": "ai_news"},
    "ai_jason":     {"name": "AI Jason",     "channel_id": "UCbkEWxVfVEWC9bXnAoBpBmg", "category": "ai_news"},
    "the_ai_grid":  {"name": "The AI Grid",  "channel_id": "PLOVaN_N7T4UE6kY4RVbH2jDiHRaJFOY0", "category": "ai_news"},
    "wes_roth":     {"name": "Wes Roth",     "channel_id": "UCgTa2E8JdoIpCGMB-UTh3PA", "category": "ai_news"},
    # --- Long-Form Podcasts / Interviews ---
    "lex_fridman_yt": {"name": "Lex Fridman", "channel_id": "UCSHZKyawb77ixDdsGog4iWA", "category": "long_form"},
    "dwarkesh_patel_yt": {"name": "Dwarkesh Patel", "channel_id": "UCalk_NbbNNDgpY0G7E9yF-g", "category": "long_form"},
    "latent_space_yt": {"name": "Latent Space (swyx & Alessio)", "channel_id": "UCJAmWM42JgKzHVWKbSs63nQ", "category": "long_form"},

    "lex_fridman_yt":    {"name": "Lex Fridman",              "channel_id": "UCSHZKyawb77ixDdsGog4iWA", "category": "long_form"},
    "dwarkesh_patel_yt": {"name": "Dwarkesh Patel",           "channel_id": "UCalk_NbbNNDgpY0G7E9yF-g", "category": "long_form"},
    "latent_space_yt":   {"name": "Latent Space (swyx & Alessio)", "channel_id": "UCJAmWM42JgKzHVWKbSs63nQ", "category": "long_form"},
    # --- AI Company Channels ---
    "openai_official": {"name": "OpenAI", "channel_id": "UCXZCJLdBC09xxP-XEv9JoHg", "category": "ai_company"},
    "google_deepmind_yt": {"name": "Google DeepMind", "channel_id": "UCP7jMXSY2xbc3KCAE0MHQ-A", "category": "ai_company"},
    "anthropic_official": {"name": "Anthropic", "channel_id": "UCG2l9MBV1xeGEDVERMPjYlg", "category": "ai_company"},
    "meta_ai_yt": {"name": "Meta AI", "channel_id": "UCGwHn9KR9EUeWHIcuj5lMuQ", "category": "ai_company"},
    "microsoft_research_yt": {"name": "Microsoft Research", "channel_id": "UCJXGnPR4iqlcIAgdFrAiMzg", "category": "ai_company"},
    "nvidia_official": {"name": "NVIDIA", "channel_id": "UCHuiy8bXnmK5nisYHUd1J5g", "category": "ai_company"},
    "openai_official":        {"name": "OpenAI",              "channel_id": "UCXZCJLdBC09xxP-XEv9JoHg", "category": "ai_company"},
    "google_deepmind_yt":     {"name": "Google DeepMind",     "channel_id": "UCP7jMXSY2xbc3KCAE0MHQ-A", "category": "ai_company"},
    "anthropic_official":     {"name": "Anthropic",           "channel_id": "UCG2l9MBV1xeGEDVERMPjYlg", "category": "ai_company"},
    "meta_ai_yt":             {"name": "Meta AI",             "channel_id": "UCGwHn9KR9EUeWHIcuj5lMuQ", "category": "ai_company"},
    "microsoft_research_yt":  {"name": "Microsoft Research",  "channel_id": "UCJXGnPR4iqlcIAgdFrAiMzg", "category": "ai_company"},
    "nvidia_official":        {"name": "NVIDIA",              "channel_id": "UCHuiy8bXnmK5nisYHUd1J5g", "category": "ai_company"},
}

_YT_FEED_RE = re.compile(r"channel_id=([A-Za-z0-9_-]+)")


def _channel_id_from_url(feed_url: str) -> Optional[str]:
    """Extracts the YouTube channel ID from a NewsSource.feed_url."""
    m = _YT_FEED_RE.search(feed_url or "")
    return m.group(1) if m else None


class YouTubeNewsFetcher:
    """
    Fetches videos published by AI YouTube channels via XML feeds.
    DB-driven YouTube channel fetcher.

    At runtime all configuration comes from the NewsSource table so channels
    can be added, removed, or paused via Django Admin without any code change.

    The module-level YOUTUBE_CHANNELS dict is kept only for the
    `seed_all_sources` management command.
    """

    # ------------------------------------------------------------------
    # Primary public API  (DB-driven)
    # ------------------------------------------------------------------

    @classmethod
    def fetch_all_active(
        cls, since: Optional[datetime] = None
    ) -> Dict[str, List[FetchedItem]]:
        """
        Fetches videos from every active YouTube NewsSource in the DB.
        Replaces the old hardcoded fetch_all().
        """
        from news.models import NewsSource  # local import avoids circular at module load

        sources = NewsSource.objects.filter(category="youtube", is_active=True)
        results: Dict[str, List[FetchedItem]] = {}
        for src in sources:
            try:
                results[src.slug] = cls._fetch_source(src, since=since)
            except Exception as exc:
                logger.warning("Error fetching YouTube source '%s': %s", src.slug, exc)
                results[src.slug] = []
        return results

    @classmethod
    def fetch_active_by_subcategory(
        cls, subcategory: str, since: Optional[datetime] = None
    ) -> Dict[str, List[FetchedItem]]:
        """
        Fetches only channels whose update_frequency == subcategory,
        OR whose slug contains the subcategory as a tag prefix.

        Practical use: filter by youtube_category stored in NewsSource.update_frequency
        or add a 'youtube_category' field later — for now tags are used via slug prefix.
        """
        from news.models import NewsSource

        sources = NewsSource.objects.filter(category="youtube", is_active=True)
        results: Dict[str, List[FetchedItem]] = {}
        for src in sources:
            # youtube_category is encoded in raw_metadata of previously-fetched items;
            # for the source itself we fall back to checking the seed dict.
            seed_entry = YOUTUBE_CHANNELS.get(
                src.slug.replace("youtube-", "").replace("-", "_")
            )
            cat = seed_entry.get("category", "") if seed_entry else ""
            if cat == subcategory:
                try:
                    results[src.slug] = cls._fetch_source(src, since=since)
                except Exception as exc:
                    logger.warning("Error fetching '%s': %s", src.slug, exc)
                    results[src.slug] = []
        return results

    @classmethod
    def fetch_source_by_slug(
        cls, slug: str, since: Optional[datetime] = None
    ) -> List[FetchedItem]:
        """Fetches a single channel identified by its NewsSource slug."""
        from news.models import NewsSource

        try:
            src = NewsSource.objects.get(slug=slug, category="youtube")
        except NewsSource.DoesNotExist:
            logger.warning("No YouTube NewsSource found with slug='%s'", slug)
            return []
        return cls._fetch_source(src, since=since)

    # ------------------------------------------------------------------
    # Legacy compatibility shim  (still works for existing tests)
    # ------------------------------------------------------------------

    @classmethod
    def fetch_channel(
        cls, channel_key: str, since: Optional[datetime] = None
    ) -> List[FetchedItem]:
        """Fetches latest video entries for a given channel."""
        """
        Legacy entry-point.  Looks up the seed dict (bootstrap use only).
        In production code prefer fetch_source_by_slug().
        """
        ch = YOUTUBE_CHANNELS.get(channel_key)
        if not ch:
            logger.warning(f"Unknown YouTube channel key: {channel_key}")
            logger.warning("Unknown YouTube channel key: %s", channel_key)
            return []

        channel_id = ch["channel_id"]
        url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"

        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "BodhResearchBot/1.0 (+https://bodh.ai)"},
            )
            with urllib.request.urlopen(req, timeout=10) as response:
                content = response.read()
        except Exception as e:
            logger.warning(f"Error fetching YouTube channel {ch['name']}: {e}")
            return []

        items = cls._parse_youtube_xml(content, ch["name"], since=since)
        category = ch.get("category", "research_explainer")
        feed_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
        items = cls._fetch_url(feed_url, ch["name"], since=since)
        for item in items:
            item.raw_metadata["category"] = category
            item.raw_metadata["category"] = ch.get("category", "research_explainer")
        return items

    @classmethod
    def fetch_by_category(
        cls, category: str, since: Optional[datetime] = None
    ) -> Dict[str, List[FetchedItem]]:
        """Fetches videos from all channels matching the given category."""
        results: Dict[str, List[FetchedItem]] = {}
        for key, ch in YOUTUBE_CHANNELS.items():
            if ch.get("category") == category:
                try:
                    results[key] = cls.fetch_channel(key, since=since)
                except Exception as e:
                    logger.warning(f"Error fetching channel '{key}': {e}")
                    results[key] = []
        return results
        """Legacy shim — prefer fetch_active_by_subcategory()."""
        return cls.fetch_active_by_subcategory(category, since=since)

    @classmethod
    def fetch_all(
        cls, since: Optional[datetime] = None
    ) -> Dict[str, List[FetchedItem]]:
        """Fetches videos from all 29 channels."""
        results: Dict[str, List[FetchedItem]] = {}
        for key in YOUTUBE_CHANNELS:
            try:
                results[key] = cls.fetch_channel(key, since=since)
            except Exception as e:
                logger.warning(f"Error fetching channel '{key}': {e}")
                results[key] = []
        return results
        """Legacy shim — prefer fetch_all_active()."""
        return cls.fetch_all_active(since=since)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @classmethod
    def _fetch_source(
        cls, source, since: Optional[datetime] = None  # source: NewsSource
    ) -> List[FetchedItem]:
        """Fetches and parses a single NewsSource (category='youtube')."""
        feed_url = source.feed_url or ""
        channel_id = _channel_id_from_url(feed_url)
        if not channel_id:
            logger.warning(
                "NewsSource '%s' has no parseable channel_id in feed_url: %s",
                source.slug, feed_url,
            )
            return []

        # Resolve youtube_category from slug → seed dict (graceful fallback)
        seed_key = source.slug.replace("youtube-", "").replace("-", "_")
        seed_entry = YOUTUBE_CHANNELS.get(seed_key, {})
        yt_category = seed_entry.get("category", "unknown")

        items = cls._fetch_url(feed_url, source.name, since=since)
        for item in items:
            item.raw_metadata.update({
                "news_source_id": source.pk,
                "news_source_slug": source.slug,
                "youtube_category": yt_category,
                "channel_id": channel_id,
            })
        return items

    @classmethod
    def _fetch_url(
        cls, feed_url: str, channel_name: str, since: Optional[datetime] = None
    ) -> List[FetchedItem]:
        """Fetches raw XML from YouTube and parses it."""
        try:
            req = urllib.request.Request(
                feed_url,
                headers={"User-Agent": "BodhResearchBot/1.0 (+https://bodh.ai)"},
            )
            with urllib.request.urlopen(req, timeout=10) as response:
                content = response.read()
        except Exception as exc:
            logger.warning("Error fetching YouTube feed for '%s': %s", channel_name, exc)
            return []
        return cls._parse_youtube_xml(content, channel_name, since=since)

    @classmethod
    def _parse_youtube_xml(
        cls,
        xml_bytes: bytes,
        channel_name: str,
        since: Optional[datetime] = None,
    ) -> List[FetchedItem]:
        """Parses a YouTube Atom feed into canonical FetchedItem objects."""
        items: List[FetchedItem] = []
        try:
            root = ET.fromstring(xml_bytes)
        except Exception as exc:
            logger.warning("XML parse error for YouTube feed '%s': %s", channel_name, exc)
            return []

        ATOM = "http://www.w3.org/2005/Atom"
        YT   = "http://www.youtube.com/xml/schemas/2015"
        MRSS = "http://search.yahoo.com/mrss/"

        for entry in root.findall(f"{{{ATOM}}}entry"):
            video_id_el = entry.find(f"{{{YT}}}videoId")
            video_id = (video_id_el.text or "").strip() if video_id_el is not None else ""

            title_el = entry.find(f"{{{ATOM}}}title")
            title = (title_el.text or "").strip() if title_el is not None else ""

            if not title or not video_id:
                continue

            link_el = entry.find(f"{{{ATOM}}}link")
            link = (
                link_el.attrib.get("href", f"https://www.youtube.com/watch?v={video_id}")
                if link_el is not None
                else f"https://www.youtube.com/watch?v={video_id}"
            )

            pub_el = entry.find(f"{{{ATOM}}}published")
            pub_str = (pub_el.text or "").strip() if pub_el is not None else ""
            pub_dt = datetime.now(timezone.utc)
            if pub_str:
                try:
                    pub_dt = datetime.fromisoformat(pub_str.replace("Z", "+00:00"))
                except ValueError:
                    pass

            if since is not None and pub_dt <= since:
                continue

            desc = ""
            media_group = entry.find(f"{{{MRSS}}}group")
            if media_group is not None:
                desc_el = media_group.find(f"{{{MRSS}}}description")
                if desc_el is not None and desc_el.text:
                    desc = desc_el.text.strip()

            items.append(
                FetchedItem(
                    external_id=f"youtube:{video_id}",
                    title=f"[{channel_name}] {title}",
                    url=link,
                    published_at=pub_dt,
                    abstract=desc[:800],
                    full_text=desc,
                    authors=[channel_name],
                    raw_metadata={
                        "platform": "youtube",
                        "channel_name": channel_name,
                        "video_id": video_id,
                        "source_tier": "independent_analysis",
                    },
                )
            )

        return items

        return items


