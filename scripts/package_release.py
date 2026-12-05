"""Create a source/evidence archive without dependencies, local state or secrets."""

import hashlib, json, zipfile, os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
target = ROOT.parent / "equityai-source.zip"
skip_dirs = {
    "node_modules",
    ".next",
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".state",
    ".venv",
    ".private",
    ".vercel",
    "test-results",
    "playwright-report",
}
skip_files = {".env", "browser-failure.png", "chat-failure.png", "design-failure.png", "workspace-failure.png", "review-failure.png", "library-failure.png", "pilot-failure.png", "earnings-failure.png", "global-failure.png", "boards-failure.png", "memo-failure.png", "evidence-changes-failure.png", "operating-failure.png"}
files = []
def source_files():
    # Prune dependency and build directories before walking their contents.
    for folder, directories, names in os.walk(ROOT, followlinks=False):
        directories[:] = sorted(d for d in directories if d not in skip_dirs and not d.startswith('.next') and not (Path(folder)/d).is_symlink())
        for name in sorted(names):
            file = Path(folder)/name
            if not file.is_symlink():
                yield file

with zipfile.ZipFile(
    target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
) as archive:
    for file in source_files():
        relative = file.relative_to(ROOT)
        if (
            any(
                part in skip_dirs or part.startswith(".next") for part in relative.parts
            )
            or not file.is_file()
        ):
            continue
        if (
            (file.name.startswith(".env") and file.name != ".env.example")
            or file.name in skip_files
            or file.name.endswith((".db", ".db-wal", ".db-shm", ".pyc", ".tsbuildinfo", ".eqbackup"))
        ):
            continue
        archive.write(file, Path("equityai") / relative)
        files.append(str(relative))
with zipfile.ZipFile(target) as archive:
    assert archive.testzip() is None
    assert "equityai/README.md" in archive.namelist()
    assert not any(
        "/node_modules/" in name or name.endswith(".db") for name in archive.namelist()
    )
    assert not any(
        "/.private/" in name or "/.vercel/" in name for name in archive.namelist()
    )
report = {
    "archive": target.name,
    "files": len(files),
    "bytes": target.stat().st_size,
    "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
    "excluded": "dependencies, local databases/sessions, temp state and .env secrets",
}
(ROOT.parent / "equityai-release.json").write_text(
    json.dumps(report, indent=2), encoding="utf-8"
)
print(json.dumps(report, indent=2))
