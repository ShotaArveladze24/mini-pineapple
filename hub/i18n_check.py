"""Check that every hub text has an Italian and Spanish translation.  Run: python -m hub.i18n_check [list]"""
import ast
import json
import re
import sys
from pathlib import Path

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root.parent))
from jinja2 import Environment  # noqa: E402

from app.i18n import AutoTranslate  # noqa: E402

env = Environment(extensions=[AutoTranslate])
keys: dict[str, str] = {}
TPL_CALL = re.compile(r"""\b_\(\s*(['"])((?:(?!\1).)*)\1""")
for f in sorted((root / "templates").glob("*.html")):
    src = f.read_text(encoding="utf-8")
    toks = list(env._tokenize(src, f.name))
    for a, b in zip(toks, toks[2:]):
        if a.type == "name" and a.value in ("_t", "_js") and b.type == "string":
            keys.setdefault(b.value, f.name)
    for m in TPL_CALL.finditer(src):
        keys.setdefault(m.group(2), f.name)
for f in sorted(root.glob("*.py")):  # t("..."), tm("..."), js("...") calls, read with ast (joined literals)
    for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("t", "tm", "js", "N_")
                and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
            keys.setdefault(node.args[0].value, f.name)

if len(sys.argv) > 1 and sys.argv[1] == "list":
    for k, f in keys.items():
        print(f"{f}\t{json.dumps(k, ensure_ascii=False)}")
    sys.exit(0)
failed = False
for code in ("it", "es"):
    p = root / "locales" / f"{code}.json"
    cat = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    miss = [k for k in keys if k not in cat]
    extra = [k for k in cat if k not in keys]
    fmt_bad = [k for k, v in cat.items() if sorted(re.findall(r"\{\w*\}", k)) != sorted(re.findall(r"\{\w*\}", v))]
    print(code, "keys", len(keys), "missing", len(miss), "unused", len(extra), "placeholders", fmt_bad)
    for k in miss:
        print("  MISSING", json.dumps(k, ensure_ascii=False), keys[k])
    for k in extra:
        print("  UNUSED", json.dumps(k, ensure_ascii=False))
    failed = failed or bool(miss or extra or fmt_bad)
sys.exit(1 if failed else 0)
