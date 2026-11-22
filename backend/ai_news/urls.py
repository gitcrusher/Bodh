"""URL configuration for ai_news project."""

from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/core/", include("core.urls")),
]

# Conditionally include research routes once the research app is installed
try:
    import research.urls  # noqa: F401
    urlpatterns.append(path("api/v1/research/", include("research.urls")))
except ImportError:
    pass

# Learning module routes (Step 2)
try:
    import learning.urls  # noqa: F401
    urlpatterns.append(path("api/v1/learning/", include("learning.urls")))
except ImportError:
    pass

# News module routes
try:
    import news.urls  # noqa: F401
    urlpatterns.append(path("api/v1/news/", include("news.urls")))
except ImportError:
    pass


