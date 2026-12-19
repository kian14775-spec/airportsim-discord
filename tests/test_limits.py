"""Discord refuses a form, a menu or a button when one text in it is too long (then nothing happens when somebody presses).
This reads the code and counts every fixed text. Run: python tests/test_limits.py"""
import ast
import pathlib
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = pathlib.Path(__file__).resolve().parent.parent
MOST = {"TextInput": {"label": 45, "placeholder": 100}, "Label": {"text": 45, "description": 100}, "Button": {"label": 80},
        "Select": {"placeholder": 150}, "UserSelect": {"placeholder": 150}, "ChannelSelect": {"placeholder": 150},
        "SelectOption": {"label": 100, "value": 100, "description": 100}, "RadioGroupOption": {"label": 100, "description": 100},
        "command": {"name": 32, "description": 100}, "describe": {"*": 100}}


def texts(node) -> list[str]:
    """Every fixed text this expression can be ("a" if x else "b" = both). What the bot fills in later counts as nothing."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.IfExp):
        return texts(node.body) + texts(node.orelse)
    if isinstance(node, ast.BoolOp):
        return [x for v in node.values for x in texts(v)]
    if isinstance(node, ast.JoinedStr):
        return ["".join(v.value for v in node.values if isinstance(v, ast.Constant))]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return [a + b for a in texts(node.left) or [""] for b in texts(node.right) or [""]]
    return []


def test_no_fixed_text_is_too_long():
    bad, seen = [], 0
    for p in sorted((ROOT / "asbot").rglob("*.py")):
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for n in ast.walk(tree):
            if isinstance(n, ast.ClassDef) and any(getattr(b, "attr", "") == "Modal" for b in n.bases):
                for k in n.keywords:
                    if k.arg == "title":
                        seen += 1
                        bad += [(p.name, n.lineno, "title", 45, t) for t in texts(k.value) if len(t) > 45]
            if not isinstance(n, ast.Call):
                continue
            name = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
            for k in n.keywords:
                most = MOST.get(name, {}).get(k.arg) or MOST.get(name, {}).get("*")
                if name == "__init__" and k.arg == "title":
                    most = 45                                   # super().__init__(title=...) of a form
                if not most:
                    continue
                for t in texts(k.value):
                    seen += 1
                    if len(t) > most:
                        bad.append((p.name, n.lineno, f"{name} {k.arg}", most, t))
    assert seen > 300, "the test finds the texts"
    assert not bad, "\n" + "\n".join(f"{f}:{line} {what}: {len(t)} of {most}: {t!r}" for f, line, what, most, t in bad)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all good")
