"""📖 Guida per neogenitori: a page of practical advice for the first months, in Italian, inside Baby Buddy."""

from django.contrib.auth.decorators import login_required
from django.shortcuts import render


@login_required
def guide(request):
    return render(request, "pineapple/guide.html")
