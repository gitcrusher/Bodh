"""
news/fetchers/github_fetcher.py

GitHub release + trend fetcher.  Zero hardcoded repos.

ARCHITECTURE
─────────────
Layer 1 — Discovery  (GitHubTrendDiscovery)
    Queries GitHub Search API for rising AI/ML repos you DON'T know yet.
    Runs on a slow schedule (once/day).  Registers new repos into NewsSource DB
    via SourceDiscoveryService so they are picked up on the next fetch cycle.

Layer 2 — Release Fetching  (GitHubReleaseFetcher)
    Reads every NewsSource(category="open_source", is_active=True) from DB.
    Fetches the free public Atom feed:
        https://github.com/{owner}/{repo}/releases.atom
    No API key needed.  No hardcoded repo list.

Layer 3 — Trend Signals  (GitHubTrendScorer)
    Augments each FetchedItem with star_count, fork_count, release_velocity.
    These feed into the 4-way consensus popularity engine in trend_service.py.

ADD A REPO
─────────────
    POST /api/v1/news/sources/discover/
    {"url": "https://github.com/owner/repo"}
    → Automatically resolved, validated, saved to NewsSource DB.
    → Picked up on the next fetch cycle. Zero code changes needed.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from core.fetcher.base import FetchedItem

logger = logging.getLogger(__name__)

ATOM_NS = "http://www.w3.org/2005/Atom"
_USER_AGENT = "BodhResearchBot/1.0 (+https://bodh.ai; research aggregator)"

# ---------------------------------------------------------------------------
# Seed data — ONLY used by: seed_all_sources management command (runs once).
# At runtime, GitHubReleaseFetcher queries the NewsSource DB table instead.
# See: backend/news/fixtures/default_sources.json
# ---------------------------------------------------------------------------
GITHUB_REPOS_SEED: Dict[str, Dict[str, str]] = {
    # Core Frameworks
    "pytorch":           {"owner": "pytorch",           "repo": "pytorch",            "category": "ml_framework"},
    "jax":               {"owner": "google",             "repo": "jax",                "category": "ml_framework"},
    "tensorflow":        {"owner": "tensorflow",         "repo": "tensorflow",         "category": "ml_framework"},
    # Inference Engines
    "vllm":              {"owner": "vllm-project",       "repo": "vllm",               "category": "inference"},
    "llama_cpp":         {"owner": "ggerganov",          "repo": "llama.cpp",          "category": "inference"},
    "ollama":            {"owner": "ollama",             "repo": "ollama",             "category": "inference"},
    "mlx":               {"owner": "ml-explore",         "repo": "mlx",                "category": "inference"},
    # HuggingFace Ecosystem
    "transformers":      {"owner": "huggingface",        "repo": "transformers",       "category": "hf_ecosystem"},
    "peft":              {"owner": "huggingface",        "repo": "peft",               "category": "hf_ecosystem"},
    "trl":               {"owner": "huggingface",        "repo": "trl",                "category": "hf_ecosystem"},
    "accelerate":        {"owner": "huggingface",        "repo": "accelerate",         "category": "hf_ecosystem"},
    "diffusers":         {"owner": "huggingface",        "repo": "diffusers",          "category": "hf_ecosystem"},
    # Training & Fine-Tuning
    "deepspeed":         {"owner": "microsoft",          "repo": "DeepSpeed",          "category": "training"},
    "unsloth":           {"owner": "unslothai",          "repo": "unsloth",            "category": "training"},
    "axolotl":           {"owner": "axolotl-ai-cloud",   "repo": "axolotl",            "category": "training"},
    "torchtune":         {"owner": "pytorch",            "repo": "torchtune",          "category": "training"},
    # Agent Frameworks
    "langchain":         {"owner": "langchain-ai",       "repo": "langchain",          "category": "agent_framework"},
    "llamaindex":        {"owner": "run-llama",          "repo": "llama_index",        "category": "agent_framework"},
    "langgraph":         {"owner": "langchain-ai",       "repo": "langgraph",          "category": "agent_framework"},
    "crewai":            {"owner": "crewAIInc",          "repo": "crewAI",             "category": "agent_framework"},
    "autogen":           {"owner": "microsoft",          "repo": "autogen",            "category": "agent_framework"},
    "smolagents":        {"owner": "huggingface",        "repo": "smolagents",         "category": "agent_framework"},
    "pydantic_ai":       {"owner": "pydantic",           "repo": "pydantic-ai",        "category": "agent_framework"},
    # Coding Agents
    "aider":             {"owner": "Aider-AI",           "repo": "aider",              "category": "coding_agent"},
    "continue_dev":      {"owner": "continuedev",        "repo": "continue",           "category": "coding_agent"},
    "open_interpreter":  {"owner": "OpenInterpreter",    "repo": "open-interpreter",   "category": "coding_agent"},
    # Frontier Lab Repos
    "qwen_llm":          {"owner": "QwenLM",             "repo": "Qwen2.5",            "category": "frontier_lab"},
    "deepseek_v3":       {"owner": "deepseek-ai",        "repo": "DeepSeek-V3",        "category": "frontier_lab"},
    "meta_llama":        {"owner": "meta-llama",         "repo": "llama-models",       "category": "frontier_lab"},
    # Eval
    "lm_evaluation":     {"owner": "EleutherAI",         "repo": "lm-evaluation-harness", "category": "eval"},
    # Multimodal
    "comfyui":           {"owner": "comfyanonymous",     "repo": "ComfyUI",            "category": "multimodal"},
    "flux":              {"owner": "black-forest-labs",  "repo": "flux",               "category": "multimodal"},
}

# Backward compatibility alias for legacy imports/tests
GITHUB_REPOS = GITHUB_REPOS_SEED

# ---------------------------------------------------------------------------
# GitHub Search queries for trend discovery (Layer 1)
# Each entry: (search_query, min_stars, github_subcategory)
# These are LOGIC RULES, not hardcoded repos — they dynamically find new repos.
# ---------------------------------------------------------------------------
TREND_DISCOVERY_QUERIES = [
    # Rising AI/ML repos with strong recent activity
    ("topic:large-language-model language:python stars:>200",  200, "llm"),
    ("topic:machine-learning language:python stars:>500 pushed:>{lookback}",  500, "ml_framework"),
    ("topic:ai-agent language:python stars:>100 pushed:>{lookback}",          100, "agent_framework"),
    ("topic:llm-inference stars:>100 pushed:>{lookback}",                     100, "inference"),
    ("topic:fine-tuning topic:llm stars:>100 pushed:>{lookback}",             100, "training"),
    ("topic:multimodal language:python stars:>200 pushed:>{lookback}",        200, "multimodal"),
    ("topic:reinforcement-learning-from-human-feedback stars:>100",           100, "rlhf"),
    ("topic:retrieval-augmented-generation stars:>100 pushed:>{lookback}",    100, "rag"),
    # Viral / trending: big star jump in short time
    ("topic:ai stars:>1000 pushed:>{lookback_short} sort:updated",           1000, "trending"),
]


# ===========================================================================
# LAYER 1 — Trend Discovery: finds new repos dynamically via GitHub Search
# ===========================================================================

@dataclass
class RepoSignal:
    """Trend signal data for one GitHub repo."""
    owner: str
    repo: str
    full_name: str                    # "owner/repo"
    stars: int = 0
    forks: int = 0
    open_issues: int = 0
    pushed_at: Optional[datetime] = None
    description: str = ""
    topics: List[str] = field(default_factory=list)
    github_subcategory: str = "unknown"
    # Computed by GitHubTrendScorer
    trend_score: float = 0.0
    star_growth_estimate: float = 0.0  # Estimated 7-day star growth (from search rank + recency)


class GitHubTrendDiscovery:
    """
    Queries GitHub Search API to find AI/ML repos that are rising in popularity.
    Dynamically registers newly-discovered repos into the NewsSource DB.

    This runs on a slow schedule (once per day) so the fetcher list
    automatically expands without any code changes.
    """

    GITHUB_SEARCH_API = "https://api.github.com/search/repositories"
    GITHUB_REPO_API   = "https://api.github.com/repos/{owner}/{repo}"

    def __init__(self, github_token: Optional[str] = None, dry_run: bool = False):
        """
        Args:
            github_token: Optional. Without a token, rate limit = 10 req/min.
                          With a free personal token, rate limit = 30 req/min.
                          Never hardcode this — load from settings/env.
            dry_run: If True, discover but don't write to DB.
        """
        self.token = github_token
        self.dry_run = dry_run

    def _headers(self) -> Dict[str, str]:
        h = {
            "User-Agent": _USER_AGENT,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            h["Authorization"] = f"Bearer {self.token}"
        return h

    def _get(self, url: str) -> Optional[dict]:
        """HTTP GET to GitHub API, returns parsed JSON or None on error."""
        req = urllib.request.Request(url, headers=self._headers())
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 403:
                logger.warning("GitHub API rate limit hit: %s", url)
            else:
                logger.warning("GitHub API HTTP %s: %s", exc.code, url)
        except Exception as exc:
            logger.warning("GitHub API error: %s — %s", url, exc)
        return None

    def search_trending_repos(
        self,
        lookback_days: int = 7,
        lookback_short_days: int = 3,
        max_per_query: int = 10,
    ) -> List[RepoSignal]:
        """
        Runs all TREND_DISCOVERY_QUERIES and returns RepoSignal objects.
        Deduplicates by full_name so a repo appearing in multiple queries
        is returned only once (keeping the highest subcategory priority).
        """
        lookback = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
        lookback_short = (datetime.now(timezone.utc) - timedelta(days=lookback_short_days)).strftime("%Y-%m-%d")

        seen: Dict[str, RepoSignal] = {}

        for query_template, min_stars, subcategory in TREND_DISCOVERY_QUERIES:
            query = query_template.format(lookback=lookback, lookback_short=lookback_short)
            params = urllib.parse.urlencode({
                "q": query,
                "sort": "stars",
                "order": "desc",
                "per_page": max_per_query,
            })
            url = f"{self.GITHUB_SEARCH_API}?{params}"

            data = self._get(url)
            if not data or "items" not in data:
                continue

            for item in data["items"]:
                full_name = item.get("full_name", "")
                stars = item.get("stargazers_count", 0)
                if stars < min_stars or not full_name:
                    continue

                owner, _, repo = full_name.partition("/")
                pushed_str = item.get("pushed_at", "")

                pushed_at = None
                if pushed_str:
                    try:
                        pushed_at = datetime.fromisoformat(pushed_str.replace("Z", "+00:00"))
                    except ValueError:
                        pass

                signal = RepoSignal(
                    owner=owner,
                    repo=repo,
                    full_name=full_name,
                    stars=stars,
                    forks=item.get("forks_count", 0),
                    open_issues=item.get("open_issues_count", 0),
                    pushed_at=pushed_at,
                    description=item.get("description", "") or "",
                    topics=item.get("topics", []),
                    github_subcategory=subcategory,
                )

                # Keep highest-priority subcategory if seen before
                if full_name not in seen:
                    seen[full_name] = signal

        return list(seen.values())

    def discover_and_register(
        self,
        lookback_days: int = 7,
        min_stars: int = 100,
    ) -> Tuple[int, int]:
        """
        Finds trending repos and registers NEW ones into the NewsSource DB.
        Already-registered repos are skipped (idempotent).

        Returns:
            (new_count, skipped_count)
        """
        try:
            from news.services.source_discovery_service import SourceDiscoveryService
        except ImportError:
            logger.error("SourceDiscoveryService not available — cannot register repos")
            return 0, 0

        signals = self.search_trending_repos(lookback_days=lookback_days)
        new_count = 0
        skipped_count = 0

        for signal in signals:
            if signal.stars < min_stars:
                skipped_count += 1
                continue

            github_url = f"https://github.com/{signal.owner}/{signal.repo}"

            if self.dry_run:
                logger.info("[DRY RUN] Would register: %s (⭐ %d)", signal.full_name, signal.stars)
                new_count += 1
                continue

            result = SourceDiscoveryService.discover_and_register(
                url=github_url,
                is_active=True,
            )

            if result.success and result.created:
                logger.info(
                    "GitHubTrendDiscovery: registered new repo %s (⭐ %d, subcategory=%s)",
                    signal.full_name, signal.stars, signal.github_subcategory,
                )
                # Persist trend metadata into extra_data
                if result.news_source:
                    src = result.news_source
                    src.extra_data = {
                        **src.extra_data,
                        "github_subcategory": signal.github_subcategory,
                        "owner": signal.owner,
                        "repo": signal.repo,
                        "initial_stars": signal.stars,
                        "topics": signal.topics,
                        "auto_discovered": True,
                        "discovered_at": datetime.now(timezone.utc).isoformat(),
                    }
                    src.save(update_fields=["extra_data"])
                new_count += 1
            elif result.success and not result.created:
                skipped_count += 1  # Already in DB
            else:
                logger.debug(
                    "GitHubTrendDiscovery: could not register %s — %s",
                    signal.full_name, result.error
                )
                skipped_count += 1

        logger.info(
            "GitHubTrendDiscovery: %d new repos registered, %d skipped",
            new_count, skipped_count,
        )
        return new_count, skipped_count


# ===========================================================================
# LAYER 2 — Release Fetcher: DB-driven, reads NewsSource at runtime
# ===========================================================================

class GitHubReleaseFetcher:
    """
    Fetches GitHub release Atom feeds for every repo in the NewsSource DB
    with category="open_source".

    Zero hardcoded repos at runtime. Add a repo via API and it's
    automatically polled on the next fetch cycle.
    """

    @classmethod
    def fetch_all_active(
        cls, since: Optional[datetime] = None
    ) -> Dict[str, List[FetchedItem]]:
        """DB-driven: fetch releases for all active open_source NewsSource rows."""
        try:
            from news.models import NewsSource
        except ImportError:
            logger.warning("NewsSource model unavailable; falling back to seed dict")
            return cls._fetch_all_seed(since=since)

        sources = NewsSource.objects.filter(
            category="open_source",
            is_active=True,
        )
        results: Dict[str, List[FetchedItem]] = {}
        for source in sources:
            if not source.feed_url or "releases.atom" not in source.feed_url:
                continue
            try:
                results[source.slug] = cls._fetch_source(source, since=since)
            except Exception as exc:
                logger.warning("Error fetching GitHub source '%s': %s", source.name, exc)
                results[source.slug] = []
        return results

    @classmethod
    def _fetch_source(
        cls, source, since: Optional[datetime] = None
    ) -> List[FetchedItem]:
        """Fetches one NewsSource record (releases.atom)."""
        extra = source.extra_data or {}
        owner = extra.get("owner", "")
        repo  = extra.get("repo",  "")

        # Derive owner/repo from feed_url if not in extra_data
        if not owner or not repo:
            owner, repo = cls._parse_owner_repo_from_url(source.feed_url)

        subcategory = extra.get("github_subcategory", "open_source")

        try:
            req = urllib.request.Request(
                source.feed_url,
                headers={
                    "User-Agent": _USER_AGENT,
                    "Accept": "application/atom+xml, application/xml, text/xml",
                },
            )
            with urllib.request.urlopen(req, timeout=12) as resp:
                xml_bytes = resp.read()
        except Exception as exc:
            logger.warning("GitHubReleaseFetcher: failed to fetch %s: %s", source.feed_url, exc)
            return []

        items = cls._parse_atom_feed(
            xml_bytes,
            owner=owner,
            repo=repo,
            subcategory=subcategory,
            since=since,
        )

        # Stamp DB source info onto each item
        for item in items:
            item.raw_metadata["news_source_id"]   = source.pk
            item.raw_metadata["news_source_slug"]  = source.slug
            item.raw_metadata["auto_discovered"]   = extra.get("auto_discovered", False)

        return items

    @classmethod
    def _fetch_all_seed(
        cls, since: Optional[datetime] = None
    ) -> Dict[str, List[FetchedItem]]:
        """Pure seed-dict fallback when DB is unavailable (e.g. in unit tests)."""
        results: Dict[str, List[FetchedItem]] = {}
        for key, info in GITHUB_REPOS_SEED.items():
            owner = info["owner"]
            repo  = info["repo"]
            feed_url = f"https://github.com/{owner}/{repo}/releases.atom"
            try:
                req = urllib.request.Request(
                    feed_url,
                    headers={"User-Agent": _USER_AGENT,
                             "Accept": "application/atom+xml, application/xml, text/xml"},
                )
                with urllib.request.urlopen(req, timeout=12) as resp:
                    xml_bytes = resp.read()
                results[key] = cls._parse_atom_feed(
                    xml_bytes, owner=owner, repo=repo,
                    subcategory=info.get("category", "open_source"), since=since,
                )
            except Exception as exc:
                logger.warning("Error fetching seed repo '%s': %s", key, exc)
                results[key] = []
        return results

    # Legacy shims — kept for test/backward compat
    @classmethod
    def fetch_repo(cls, repo_key: str, since: Optional[datetime] = None) -> List[FetchedItem]:
        """Legacy: fetch by seed-dict key. Prefer fetch_all_active() for runtime use."""
        info = GITHUB_REPOS_SEED.get(repo_key)
        if not info:
            logger.warning("GitHubReleaseFetcher: unknown repo_key=%r", repo_key)
            return []
        owner, repo = info["owner"], info["repo"]
        feed_url = f"https://github.com/{owner}/{repo}/releases.atom"
        try:
            req = urllib.request.Request(
                feed_url,
                headers={"User-Agent": _USER_AGENT,
                         "Accept": "application/atom+xml, application/xml, text/xml"},
            )
            with urllib.request.urlopen(req, timeout=12) as resp:
                xml_bytes = resp.read()
        except Exception as exc:
            logger.warning("GitHubReleaseFetcher: failed to fetch %s: %s", feed_url, exc)
            return []
        return cls._parse_atom_feed(
            xml_bytes, owner=owner, repo=repo,
            subcategory=info.get("category", "open_source"), since=since,
        )

    @classmethod
    def fetch_all(cls, since: Optional[datetime] = None) -> Dict[str, List[FetchedItem]]:
        """Legacy shim — delegates to DB-driven fetch_all_active()."""
        return cls.fetch_all_active(since=since)

    # -----------------------------------------------------------------------
    # Internal helpers
    # -----------------------------------------------------------------------

    @staticmethod
    def _parse_owner_repo_from_url(feed_url: str) -> Tuple[str, str]:
        """Extract owner, repo from https://github.com/{owner}/{repo}/releases.atom"""
        try:
            path = urllib.parse.urlparse(feed_url).path  # /{owner}/{repo}/releases.atom
            parts = path.strip("/").split("/")            # ["owner", "repo", "releases.atom"]
            return parts[0], parts[1]
        except (IndexError, Exception):
            return "", ""

    @classmethod
    def _parse_atom_feed(
        cls,
        xml_bytes: bytes,
        owner: str = "",
        repo: str = "",
        subcategory: str = "open_source",
        since: Optional[datetime] = None,
        repo_key: Optional[str] = None,
        category: Optional[str] = None,
    ) -> List[FetchedItem]:
        subcategory = category or subcategory
        try:
            root = ET.fromstring(xml_bytes)
        except ET.ParseError as exc:
            logger.warning("GitHubReleaseFetcher: XML parse error for %s/%s: %s", owner, repo, exc)
            return []

        ns = ATOM_NS
        items: List[FetchedItem] = []

        for entry in root.findall(f"{{{ns}}}entry"):
            title_el = entry.find(f"{{{ns}}}title")
            title = (title_el.text or "").strip() if title_el is not None else ""
            if not title:
                continue

            id_el   = entry.find(f"{{{ns}}}id")
            atom_id = (id_el.text or "").strip() if id_el is not None else ""
            tag_name = atom_id.rsplit("/", 1)[-1] if atom_id else title
            external_id = f"github_release:{owner}/{repo}:{tag_name}"

            link = ""
            for link_el in entry.findall(f"{{{ns}}}link"):
                href = link_el.attrib.get("href", "")
                rel  = link_el.attrib.get("rel", "alternate")
                if href and rel in ("alternate", ""):
                    link = href
                    break
            if not link:
                link = f"https://github.com/{owner}/{repo}/releases/tag/{tag_name}"

            updated_el  = entry.find(f"{{{ns}}}updated")
            updated_str = (updated_el.text or "").strip() if updated_el is not None else ""
            published_at = cls._parse_iso8601(updated_str)

            if since is not None and published_at <= since:
                continue

            content_el = entry.find(f"{{{ns}}}content")
            if content_el is None:
                content_el = entry.find(f"{{{ns}}}summary")
            content = (content_el.text or "").strip() if content_el is not None else ""

            items.append(FetchedItem(
                external_id=external_id,
                title=f"{owner}/{repo} {title}",
                url=link,
                published_at=published_at,
                abstract=content[:1000],
                full_text=content,
                authors=[],
                raw_metadata={
                    "platform":               "github",
                    "owner":                  owner,
                    "repo":                   repo,
                    "github_subcategory":     subcategory,
                    "source_tier":            "open_source_release",
                    "is_developer_self_report": False,
                    "tag_name":               tag_name,
                    "atom_id":                atom_id,
                },
            ))

        return items

    @staticmethod
    def _parse_iso8601(ts_str: str) -> datetime:
        if not ts_str:
            return datetime.now(timezone.utc)
        try:
            return datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        except ValueError:
            return datetime.now(timezone.utc)


# ===========================================================================
# LAYER 3 — Trend Scorer: computes github_score for consensus engine
# ===========================================================================

class GitHubTrendScorer:
    """
    Computes a github_trend_score for a repo based on:
      - star_count           (absolute popularity)
      - fork_count           (community adoption / forking)
      - release_frequency    (how actively maintained)
      - recency              (pushed_at recency)

    Score feeds directly into the 4-way consensus popularity engine
    in trend_service.py as the "Feeds" component (w4).

    Formula:
        github_score = (star_norm × 0.4) +
                       (release_freq × 0.3) +
                       (fork_norm × 0.2) +
                       (recency × 0.1)

    All components normalised to [0, 1].
    """

    @staticmethod
    def score(
        stars: int,
        forks: int,
        release_count_30d: int,
        days_since_push: int,
        star_ceiling: int = 100_000,
        fork_ceiling: int = 20_000,
        max_releases_30d: int = 20,
    ) -> float:
        """
        Returns a float in [0, 1].

        Args:
            stars:               Current stargazer count.
            forks:               Current fork count.
            release_count_30d:   Number of releases in the last 30 days.
            days_since_push:     Days since last commit push.
            star_ceiling:        Stars that map to score=1.0 (default 100k).
            fork_ceiling:        Forks that map to score=1.0 (default 20k).
            max_releases_30d:    Release count that maps to 1.0 (default 20).
        """
        star_norm    = min(stars  / star_ceiling,    1.0)
        fork_norm    = min(forks  / fork_ceiling,    1.0)
        release_norm = min(release_count_30d / max_releases_30d, 1.0)
        # Recency: score=1.0 if pushed today, 0.0 if >90 days ago
        recency      = max(0.0, 1.0 - (days_since_push / 90.0))

        return (
            star_norm    * 0.40 +
            release_norm * 0.30 +
            fork_norm    * 0.20 +
            recency      * 0.10
        )

    @classmethod
    def annotate_items(
        cls,
        items: List[FetchedItem],
        stars: int = 0,
        forks: int = 0,
        days_since_push: int = 0,
    ) -> List[FetchedItem]:
        """
        Annotates a list of FetchedItems with github_trend_score.
        release_count_30d is derived from how many items are in the list.
        """
        release_count_30d = len(items)
        score = cls.score(
            stars=stars,
            forks=forks,
            release_count_30d=release_count_30d,
            days_since_push=days_since_push,
        )
        for item in items:
            item.raw_metadata["github_trend_score"] = round(score, 4)
            item.raw_metadata["github_stars"]       = stars
            item.raw_metadata["github_forks"]       = forks
        return items
