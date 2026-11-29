"""Verify every shipped byte and the portable package's privacy boundary."""
import hashlib
import json
import sys
import zipfile
from pathlib import Path, PurePosixPath


def verify(filename):
    path = Path(filename)
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        assert len(names) == len(set(names)), "Duplicate archive entries"
        root = names[0].split("/")[0] + "/"
        manifest_name = root + "manifest-sha256.json"
        manifest = json.loads(archive.read(manifest_name))
        assert set(names) == {root + name for name in manifest} | {manifest_name}
        for name, expected in manifest.items():
            relative = PurePosixPath(name)
            assert not relative.is_absolute() and ".." not in relative.parts
            assert relative.suffix.lower() not in {".db", ".sqlite", ".sqlite3", ".log", ".jsonl", ".pem", ".key", ".pfx"}
            with archive.open(root + name) as handle:
                assert hashlib.file_digest(handle, "sha256").hexdigest() == expected, name
        app = root + "resources/app/"
        config = json.loads(archive.read(app + "default-config.json"))
        assert config["portfolio"] == {"positions": [], "principal_cny": 0}
        assert config["analysis"]["mode"] == "rules"
        assert app + "config.json" not in names
        for name in names:
            if name.startswith(app + "data/"):
                assert name.startswith(app + "data/translation-models/"), name
        for name in ("main.cjs", "portable-backend.cjs", "default-config.json"):
            text = archive.read(app + name).decode("utf-8").replace("\\\\", "\\")
            for private_path in ("C:\\Users\\X1", "E:\\CodeX", "D:\\Relocated"):
                assert private_path not in text
    with path.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    expected = path.with_suffix(".zip.sha256").read_text().split()[0]
    assert digest == expected
    print(json.dumps({"archive": str(path), "file_count": len(names), "sha256": digest,
                      "all_hashes_match": True, "personal_data_check": "passed"}, indent=2))


if __name__ == "__main__":
    verify(sys.argv[1])
