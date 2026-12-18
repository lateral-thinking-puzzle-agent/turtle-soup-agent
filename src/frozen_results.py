"""Verify current sources or immutable archived sources of completed trials."""
import hashlib
from pathlib import Path
import zipfile


def verify_hashes(root, hashes, archive, *, complete=False):
    root, archive = Path(root), Path(archive)
    archived = []
    for name, expected in hashes.items():
        current = root / name
        actual = hashlib.sha256(current.read_bytes()).hexdigest() if current.exists() else None
        if actual == expected:
            continue
        saved = archive / name
        saved_bytes = saved.read_bytes() if saved.exists() else None
        if complete and saved_bytes is None:
            package = archive.parent / 'handoff/structured_memory_full50.zip'
            if package.exists():
                member = 'data/results/live/' + archive.parent.name + '/' + archive.name + '/' + name
                with zipfile.ZipFile(package) as bundle:
                    if member in bundle.namelist():
                        saved_bytes = bundle.read(member)
        if not complete or saved_bytes is None or hashlib.sha256(saved_bytes).hexdigest() != expected:
            raise ValueError(f'Frozen source changed without valid completed archive: {name}')
        archived.append(name)
    return archived
