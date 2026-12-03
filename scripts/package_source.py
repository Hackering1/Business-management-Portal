"""Build a source-only BizSuite ZIP from the project directory."""
import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

SOURCE_FOLDERS = (
    ".github", "accounts", "clients", "companies", "config", "core", "documents",
    "enquiries", "invoices", "payments", "purchase_orders", "quotations", "reports",
    "scripts", "static", "templates", "vendors", "inventory", "docs/transformation",
)
ROOT_FILES = (
    ".dockerignore", ".env.example", ".gitignore", "AUDIT_FIXES.md",
    "BizSuite_Phase6_Security_Enhancements_Report.md", "Caddyfile", "Dockerfile",
    "README.md", "INVENTORY_IMPLEMENTATION.md", "INVENTORY_DATABASE_QUERIES.sql", "INVENTORY_FILE_MANIFEST.txt", "REMEDIATION_REPORT.txt", "compose.local.yml", "docker-compose.yml", "manage.py",
    "requirements.lock", "requirements.txt",
    "WORKSPACE_ARCHITECTURE_AUDIT.txt", "WORKSPACE_VERIFICATION.txt",
)
SOURCE_SUFFIXES = {".css", ".html", ".js", ".md", ".ps1", ".py", ".sh", ".txt", ".yml", ".yaml", ".woff", ".woff2", ".png"}
EXCLUDED_DIRS = {"__pycache__", ".venv", "venv", "media", "backups", ".git"}
LOCAL_BRAND_FILES = {"static/branding/technext-mark.png", "static/branding/technext-wordmark.png"}


def sources(root):
    for name in ROOT_FILES:
        path = root / name
        if path.is_file() and not path.is_symlink():
            yield path
    for directory in SOURCE_FOLDERS:
        for path in sorted((root / directory).rglob("*")):
            relative = path.relative_to(root)
            if (path.is_file() and not path.is_symlink() and (path.suffix in SOURCE_SUFFIXES or path.name == "LICENSE")
                    and relative.as_posix() not in LOCAL_BRAND_FILES
                    and not (set(relative.parts) & EXCLUDED_DIRS) and not path.name.startswith(".")):
                yield path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    with ZipFile(args.destination, "x", ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sources(root):
            archive.write(path, Path("BizSuite") / path.relative_to(root))
    print(f"Source archive created: {args.destination}")


if __name__ == "__main__":
    main()
