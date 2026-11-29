"""Install pinned CPU inference assets in STock's private runtime directory."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = "b11850"
MODEL = "qwen2.5-1.5b-instruct-q4_k_m.gguf"
COMMIT = "91cad51170dc346986eccefdc2dd33a9da36ead9"
MODEL_SHA = "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e"
RUNTIME_SHA = "eebd17dbf5cbb9f85675c3828a5365a5f72e3c964b996d5eb8d8ddb21d90adeb"


def digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def download(url, path, sha=None):
    if path.exists() and sha and digest(path) == sha:
        print("Verified existing:", path.name, flush=True)
        return
    partial = path.with_suffix(path.suffix + ".part")
    cmd = ["curl.exe", "--fail", "--location", "--retry", "3", "--connect-timeout", "30",
           "--max-time", "1800", "--silent", "--show-error", "--output", str(partial)]
    if os.name == "nt":
        import winreg
        cmd += ["--ssl-revoke-best-effort"]
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Internet Settings") as key:
            try:
                enabled = winreg.QueryValueEx(key, "ProxyEnable")[0]
                proxy = winreg.QueryValueEx(key, "ProxyServer")[0]
                if enabled and proxy.startswith("127.0.0.1:"):
                    cmd += ["--proxy", "http://" + proxy]
            except FileNotFoundError:
                pass
    print("Downloading:", path.name, flush=True)
    subprocess.run(cmd + [url], check=True)
    if sha and digest(partial) != sha:
        raise RuntimeError("Checksum mismatch: " + path.name)
    partial.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=ROOT / ".stock-assistant")
    args = parser.parse_args()
    home = args.directory.resolve()
    home.mkdir(parents=True, exist_ok=True)
    archive = home / ("llama-" + VERSION + ".zip")
    runtime_url = f"https://github.com/ggml-org/llama.cpp/releases/download/{VERSION}/llama-{VERSION}-bin-win-cpu-x64.zip"
    download(runtime_url, archive, RUNTIME_SHA)
    runtime = home / VERSION
    runtime.mkdir(exist_ok=True)
    with zipfile.ZipFile(archive) as zipped:
        for member in zipped.infolist():
            if not (runtime / member.filename).resolve().is_relative_to(runtime):
                raise RuntimeError("Unsafe archive path")
        zipped.extractall(runtime)
    model_url = f"https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/{COMMIT}/{MODEL}"
    download(model_url, home / MODEL, MODEL_SHA)
    download(f"https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/{COMMIT}/LICENSE", home / "Qwen-LICENSE.txt")
    download(f"https://raw.githubusercontent.com/ggml-org/llama.cpp/{VERSION}/LICENSE", home / "llama-LICENSE.txt")
    manifest = {"model": MODEL, "model_sha256": MODEL_SHA, "model_url": model_url,
                "runtime": VERSION, "runtime_sha256": RUNTIME_SHA, "runtime_url": runtime_url,
                "model_license": "Apache-2.0", "runtime_license": "MIT"}
    (home / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print("Installed and verified:", home, flush=True)


if __name__ == "__main__":
    main()
