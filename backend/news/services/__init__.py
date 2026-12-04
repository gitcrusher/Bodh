"""
news/services/

Business logic and aggregation services for the news module.
"""

from .news_service import NewsService
from .source_discovery_service import DiscoveryResult, SourceDiscoveryService
from .verification_service import VerificationService

__all__ = ["NewsService", "SourceDiscoveryService", "DiscoveryResult", "VerificationService"]

