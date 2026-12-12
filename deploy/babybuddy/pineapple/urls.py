"""Baby Buddy's own pages plus our 📖 Guida per neogenitori (/guida/)."""

from babybuddy.urls import urlpatterns as babybuddy_urlpatterns
from django.urls import path

from . import guide

urlpatterns = [path("guida/", guide.guide, name="pineapple-guide"), *babybuddy_urlpatterns]
