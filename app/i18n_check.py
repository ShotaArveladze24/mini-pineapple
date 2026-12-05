"""Check that every interface text has an Italian and Spanish translation.  Run: python -m app.i18n_check"""
import json
import re
import sys
from pathlib import Path

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root.parent))
from jinja2 import Environment  # noqa: E402

from app.i18n import AutoTranslate  # noqa: E402

env = Environment(extensions=[AutoTranslate])
keys = {}
TPL_CALL = re.compile(r"""\b_n?\(\s*(['"])((?:(?!\1).)*)\1(?:\s*,\s*(['"])((?:(?!\3).)*)\3)?""")
PY_CALL = re.compile(r"""\b(?:t|tr|tn|tm)\(\s*(['"])((?:(?!\1)[^\\]|\\.)*)\1(?:\s*,\s*(['"])((?:(?!\3)[^\\]|\\.)*)\3)?""")
PY_MARK = re.compile(r"""\bN_\(\s*(['"])((?:(?!\1)[^\\]|\\.)*)\1\)""")
for f in sorted((root / "templates").glob("*.html")):
    src = f.read_text(encoding="utf-8")
    toks = list(env._tokenize(src, f.name))
    for a, b in zip(toks, toks[2:]):
        if a.type == "name" and a.value in ("_t", "_js") and b.type == "string":
            keys.setdefault(b.value, f.name)
    for m in TPL_CALL.finditer(src):
        keys.setdefault(m.group(2), f.name)
        if m.group(4):
            keys.setdefault(m.group(4), f.name)
for f in sorted(root.glob("*.py")):
    src = f.read_text(encoding="utf-8")
    for rx in (PY_CALL, PY_MARK):
        for m in rx.finditer(src):
            for g in (2, 4):
                if rx is PY_CALL or g == 2:
                    v = m.group(g) if g <= (m.lastindex or 0) else None
                    if v:
                        keys.setdefault(v.encode().decode("unicode_escape").encode("latin-1").decode("utf-8")
                                        if "\\" in v else v, f.name)
from app import i18n  # noqa: E402

for k in i18n.EXTRA_KEYS():
    keys.setdefault(k, "data")

mode = sys.argv[1] if len(sys.argv) > 1 else "check"
if mode == "list":
    for k, f in keys.items():
        print(f"{f}\t{k}")
else:
    loc = root / "locales"
    failed = False
    for code in ("it", "es"):
        p = loc / f"{code}.json"
        cat = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        miss = [k for k in keys if k not in cat]
        extra = [k for k in cat if k not in keys]
        bad = [k for k, v in cat.items() if ('"' in v and '"' not in k) or ("<" in v and "<" not in k)]
        fmt_bad = [k for k, v in cat.items() if sorted(re.findall(r"\{\w*\}", k)) != sorted(re.findall(r"\{\w*\}", v))]
        print(code, "keys", len(keys), "missing", len(miss), "unused", len(extra), "quotes", bad, "placeholders", fmt_bad)
        for k in miss:
            print("  MISSING", json.dumps(k, ensure_ascii=False), keys[k])
        if mode == "check-extra":
            for k in extra:
                print("  UNUSED", json.dumps(k, ensure_ascii=False))
        failed = failed or bool(miss or bad or fmt_bad)
    sys.exit(1 if failed else 0)
