"""Structural checks for STock's Python package and the local UI boundary."""
import ast
from graphlib import TopologicalSorter
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

from quant_news_monitor import webapp_routes


def test_package_dependencies_are_acyclic_including_function_local_imports():
    package = Path(webapp_routes.__file__).parent
    files = {p.stem: p for p in package.glob("*.py")}
    graph = {}
    for name, path in files.items():
        imports = set()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))):
            if isinstance(node, ast.ImportFrom):
                if node.level == 1 or node.module == package.name:
                    if node.level and node.module:
                        imports.add(node.module.split(".")[0])
                    else:
                        imports.update(alias.name for alias in node.names)
                elif (node.module or "").startswith(package.name + "."):
                    imports.add(node.module.split(".")[1])
            elif isinstance(node, ast.Import):
                imports.update(alias.name.split(".")[1] for alias in node.names
                               if alias.name.startswith(package.name + "."))
        graph[name] = imports & files.keys()
    # CycleError includes the chain of modules that needs attention.
    tuple(TopologicalSorter(graph).static_order())


def test_desktop_assets_resolve_without_exposing_hosted_files():
    class Assets(HTMLParser):
        def handle_starttag(self, tag, attrs):
            field = {"script": "src", "link": "href"}.get(tag)
            url = urlsplit(dict(attrs).get(field, ""))
            if field and not url.netloc and url.path:
                assert "/" + url.path.lstrip("/") in webapp_routes.STATIC_ROUTES

    root = webapp_routes.UI_DIR
    Assets().feed((root / "index.html").read_text(encoding="utf-8"))
    for file in webapp_routes.STATIC_ROUTES.values():
        assert (root / file).is_file()
        assert not file.startswith("hosted")
