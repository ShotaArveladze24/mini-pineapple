"""Run once while building the image: adds 📖 Guida to Baby Buddy's menu (desktop menu and the phone's top bar)."""

from pathlib import Path

nav = Path("/app/www/public/babybuddy/templates/babybuddy/nav-dropdown.html")
html = nav.read_text(encoding="utf-8")
if "pineapple-guide" not in html:
    desktop_anchor = """                            {% trans "Timeline" %}
                        </a>
                    </li>
"""
    phone_anchor = """                       href="{% url 'core:timeline' %}"
                       aria-expanded="false"><i class="icon-2x icon-timeline"
   aria-hidden="true"></i>
                    </a>
                    &nbsp;
                </div>
"""
    assert html.count(desktop_anchor) == 1 and html.count(phone_anchor) == 1, "Baby Buddy's menu changed: update patch_nav.py"
    html = html.replace(desktop_anchor, desktop_anchor + """                    <li class="nav-item{% if request.path == '/guida/' %} active{% endif %}">
                        <a class="nav-link" href="{% url 'pineapple-guide' %}">📖 {% get_current_language as PINEAPPLE_LANG %}{% if PINEAPPLE_LANG == 'es' %}Guía{% elif PINEAPPLE_LANG|slice:':2' == 'en' %}Guide{% else %}Guida{% endif %}</a>
                    </li>
""")
    html = html.replace(phone_anchor, phone_anchor + """                <div>
                    <a class="text-body-secondary" href="{% url 'pineapple-guide' %}" title="Guida per neogenitori"
                       style="font-size:1.6rem;line-height:1;text-decoration:none">📖</a>
                    &nbsp;
                </div>
""")
    nav.write_text(html, encoding="utf-8")
print("menu: 📖 Guida added")
