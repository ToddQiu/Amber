"""Losslessly archive an inactive copy, verify every byte; never delete the source."""
import argparse
import hashlib
import json
import os
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def checksum(stream):
    return hashlib.file_digest(stream, 'sha256').hexdigest()


def verify(folder, archive, prefix):
    files = {p.relative_to(folder).as_posix(): p for p in folder.rglob('*') if p.is_file()}
    hashes = {}
    with zipfile.ZipFile(archive) as bundle:
        names = [info.filename for info in bundle.infolist() if not info.is_dir()]
        if len(set(names)) != len(names) or set(names) != {prefix + '/' + name for name in files}:
            raise ValueError('Archive file list differs from source; keep the source')
        for name, path in files.items():
            with path.open('rb') as original, bundle.open(prefix + '/' + name) as stored:
                hashes[name] = checksum(original)
                if hashes[name] != checksum(stored):
                    raise ValueError('Archive content differs from source: ' + name)
    return hashes


def pack(folder, archive, *, prefix=None):
    folder, archive = folder.resolve(), archive.resolve()
    allowed = (ROOT / 'dist', ROOT / '.qa-runtime', ROOT / 'data/backups')
    if not folder.is_dir() or not any(base in folder.parents for base in allowed):
        raise ValueError('Only inactive build copies or historical backups may be archived')
    if ROOT not in archive.parents or folder == archive or folder in archive.parents:
        raise ValueError('Archive must stay inside this project and outside the source directory')
    paths = [folder, *folder.rglob('*')]
    if any(p.is_symlink() or p.is_junction() for p in paths):
        raise ValueError('Linked paths must not be archived by this tool')
    prefix = prefix or folder.name
    if '/' in prefix or '\\' in prefix or prefix in {'', '.', '..'}:
        raise ValueError('Expected a single archive root name')
    if not archive.exists():
        archive.parent.mkdir(parents=True, exist_ok=True)
        temporary = archive.with_suffix(archive.suffix + '.partial')
        with zipfile.ZipFile(temporary, 'x', zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
            for path in sorted(paths):
                bundle.write(path, prefix + '/' + path.relative_to(folder).as_posix())
        verify(folder, temporary, prefix)
        os.replace(temporary, archive)
    hashes = verify(folder, archive, prefix)
    with archive.open('rb') as stream:
        archive_hash = checksum(stream)
    return {'source': str(folder), 'archive': str(archive), 'prefix': prefix,
            'archive_sha256': archive_hash, 'files': hashes, 'verified': True,
            'source_bytes': sum(p.stat().st_size for p in paths if p.is_file()),
            'archive_bytes': archive.stat().st_size}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--prefix')
    parser.add_argument('--receipt', type=Path, required=True)
    args = parser.parse_args()
    result = pack(args.folder, args.archive, prefix=args.prefix)
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    args.receipt.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({**result, 'files': len(result['files'])}))
