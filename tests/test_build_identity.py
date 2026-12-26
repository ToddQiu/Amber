import hashlib

from quant_news_monitor import build_identity


def test_launch_compatibility_and_ui_only_change(tmp_path, monkeypatch):
    ui = tmp_path / "ui"
    ui.mkdir()
    (ui / "app.js").write_bytes(b"a")
    (tmp_path / "z.py").write_bytes(b"x")
    (tmp_path / "a.json").write_bytes(b"{}")
    (tmp_path / "log.txt").write_bytes(b"ignore")
    manifest = "".join(f"{name}:{hashlib.sha256((tmp_path / name).read_bytes()).hexdigest().upper()}\n"
                       for name in ("a.json", "z.py"))
    monkeypatch.setattr(build_identity, "__file__", str(tmp_path / "z.py"))
    ids = build_identity.runtime_build_ids
    ids.cache_clear()
    try:
        backend, frontend = ids()
        assert backend == hashlib.sha256(manifest.encode()).hexdigest().upper()
        (ui / "app.js").write_bytes(b"b")
        assert ids() == (backend, frontend)
        ids.cache_clear()
        assert ids()[0] == backend
        assert ids()[1] != frontend
    finally:
        ids.cache_clear()
