"""Offline preparation checks. External review/qualification flags are human attestations."""

from __future__ import annotations

import argparse
import ipaddress
import json
import re
import zipfile
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
MINI = ROOT / "miniprogram"
REQUIRED_GATES = ("account_and_category", "filing", "privacy_and_operator", "data_redistribution_rights",
                  "https_and_request_domain", "public_private_isolation", "wechat_devtools_compile", "device_acceptance")


def inspect():
    errors, blockers = [], []
    app = json.loads((MINI / "app.json").read_text(encoding="utf-8"))
    project = json.loads((MINI / "project.config.json").read_text(encoding="utf-8"))
    for page in app["pages"]:
        for extension in (".js", ".json", ".wxml"):
            if not (MINI / (page + extension)).is_file():
                errors.append(f"Missing {page}{extension}")
    tabs = app.get("tabBar", {}).get("list", [])
    if not 2 <= len(tabs) <= 5 or any(tab["pagePath"] not in app["pages"] for tab in tabs):
        errors.append("Tab pages must exist; use 2-5 tabs")
    if project.get("setting", {}).get("urlCheck") is not True:
        errors.append("Domain/TLS validation must remain enabled")
    if not re.fullmatch(r"wx[0-9a-fA-F]{16}", project.get("appid", "")):
        blockers.append("Real Mini Program AppID is not configured")
    config = (MINI / "config.js").read_text(encoding="utf-8")
    match = re.search(r"apiBase:\s*['\"]([^'\"]*)['\"]", config)
    base = match.group(1) if match else ""
    direct_mode = bool(re.search(r"dataMode:\s*['\"]direct['\"]", config))
    try:
        parsed = urlsplit(base)
        public_host = bool(parsed.hostname and "." in parsed.hostname and parsed.hostname not in {"localhost", "example.com"}
                           and not parsed.hostname.endswith((".local", ".invalid", ".example", ".example.com")))
        try:
            ipaddress.ip_address(parsed.hostname or "")
            public_host = False
        except ValueError:
            pass
        if not direct_mode and (parsed.scheme != "https" or not public_host or parsed.username or parsed.password
                or parsed.port not in {None, 443} or parsed.path or parsed.query or parsed.fragment):
            blockers.append("A real HTTPS API origin is not configured")
    except ValueError:
        blockers.append("API origin is invalid")
    files = [path for path in MINI.rglob("*") if path.is_file()]
    allowed_files = {"app.js", "app.json", "app.wxss", "surface.wxss", "config.js", "project.config.json", "sitemap.json",
                     "services/backtest_core.js",
                     "services/portfolio_books.js", "services/investment.js", "services/investment_core.js", "services/portfolio_research.js", "services/portfolio_research_core.js", "services/public_quotes.js", "services/securities.js",
                     "services/api.js", "services/direct.js", "services/diagnostics.js", "services/page.js", "services/presentation.js", "services/favorites.js",
                     "services/workspace.js", "services/navigation.js", "services/identifiers.js", "services/files.js", "services/etf.js", "services/etf_live.js", "services/quotes.js", "services/alerts.js", "services/technical.js", "services/earnings.js", "services/validation.js", "services/paper.js", "services/news.js",
                     "static/instruments.js", "static/company_names.js", "static/security_products.js", "static/bootstrap.js", "static/research_reference.js", "static/news_rules.js", "static/logo.png",
                     "vendor/papaparse.min.js", "vendor/LICENSE", "vendor/xlsx.mini.min.js", "vendor/SHEETJS-LICENSE"}
    for page in app["pages"]:
        allowed_files.update(page + suffix for suffix in (".js", ".json", ".wxml", ".wxss"))
    allowed_files.update("components/workbench/index" + suffix for suffix in (".js", ".json", ".wxml", ".wxss"))
    for icon in ("overview", "portfolio", "market", "research", "settings", "refresh", "favorite", "share", "download", "arrow-left", "arrow-right", "trash"):
        allowed_files.update(f"static/{icon}-{state}.png" for state in ("default", "selected"))
    package = []
    for path in files:
        if path.name in {"README.md", "project.private.config.json"}:
            continue
        if path.relative_to(MINI).as_posix() not in allowed_files or path.is_symlink():
            errors.append(f"Unexpected package file: {path.relative_to(MINI)}")
            continue
        if path.suffix.lower() != ".png":
            source = path.read_text(encoding="utf-8")
            if re.search(r"(?:WECHAT_APP_SECRET|OPENAI_API_KEY|X_BEARER_TOKEN|appsecret\s*[:=])", source, re.I):
                errors.append(f"Server credential reference in package: {path.relative_to(MINI)}")
            if path.suffix == ".json":
                json.loads(source)
        package.append(path)
    for required in ("static/logo.png", "static/instruments.js"):
        if not (MINI / required).is_file():
            errors.append(f"Missing generated asset {required}; run scripts/sync_mini_assets.cjs")
    size = sum(path.stat().st_size for path in package)
    if size > 1_800_000:
        errors.append("Preparation package exceeds the conservative 1.8 MB budget")
    readiness = json.loads((ROOT / "docs/wechat-release/readiness.json").read_text(encoding="utf-8"))
    for gate in REQUIRED_GATES:
        value = readiness.get(gate, {})
        if value.get("confirmed") is not True or not str(value.get("evidence", "")).strip():
            blockers.append(f"Pending external acceptance: {gate}")
    return {"structural_errors": errors, "release_blockers": blockers, "package_bytes": size,
            "package_files": len(package), "ready_for_release": not errors and not blockers}, package


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", action="store_true", help="Fail if external release prerequisites are still pending")
    parser.add_argument("--package", action="store_true", help="Create source ZIP only after all release checks pass")
    args = parser.parse_args(argv)
    result, files = inspect()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["structural_errors"] or ((args.release or args.package) and result["release_blockers"]):
        return 1
    if args.package:
        destination = ROOT / "dist/wechat/STock-source.zip"
        destination.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in files:
                archive.write(path, path.relative_to(MINI).as_posix())
        print(f"Source package: {destination}; this does not upload or submit to WeChat")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
