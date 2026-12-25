"""📖 Guida per neogenitori: a page of practical advice for the first months, in Italian, English or Spanish, inside Baby Buddy."""

from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.utils.translation import get_language


@login_required
def guide(request):
    page = {"es": "guide_es.html", "en": "guide_en.html"}.get((get_language() or "")[:2], "guide.html")
    return render(request, f"pineapple/{page}")
