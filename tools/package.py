#!/usr/bin/env python3
"""Build the module's zip: byte-identical for every customer and every rebuild.

DEV-1766 / ARCHITECTURE 41: one artifact for everyone, with no key, no credential and no
customer data in it. The zip holds metanow_fiscalization/ at its top level, which is what both
an addons path and Odoo's module upload expect. Entries are sorted and stamped with one fixed
time, so the same source always gives the same bytes, and the SHA-256 written beside it is the
checksum a customer can compare with the one the efis web app shows.

Usage: package.py [--module NAME] [--out DIR] [--manifest]   (prints the zip path and its SHA-256)

--module picks the module (DEV-2429): metanow_fiscalization by default, the stock add-on
metanow_fiscalization_stock, or the Point of Sale add-on metanow_fiscalization_pos (DEV-2437),
which holds the Albanian cash register and the Kosovo till alike. Each module is its own zip, with
its own manifest.json; give each its own --out so the manifests do not overwrite each other. The default
is the base module, so the command and the bytes it produces are unchanged for it.

With --manifest it also writes manifest.json beside the zip: the file name, the module's
version, the size and the SHA-256, for the efis web app's Plugins page to read. The image build
runs it this way (Dockerfile, stage odoo-package); the web app never states a checksum it did
not read from this file.
"""

import argparse
import ast
import hashlib
import json
import sys
import zipfile
from pathlib import Path

ODOO_DIR = Path(__file__).resolve().parents[1]
MODULE = "metanow_fiscalization"
MODULES = (MODULE, "metanow_fiscalization_stock", "metanow_fiscalization_pos")
FIXED_TIME = (1980, 1, 1, 0, 0, 0)

# Nothing a customer must not receive, and nothing that is not the module.
EXCLUDED_DIRS = {"__pycache__", "tests"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".pem", ".key", ".p12", ".pfx", ".crt", ".cer", ".orig", ".rej"}
EXCLUDED_NAMES = {".DS_Store", ".env"}
MANIFEST_NAME = "manifest.json"


def manifest_version(module_dir):
    manifest = ast.literal_eval((module_dir / "__manifest__.py").read_text(encoding="utf-8"))
    return manifest["version"]


def files(module_dir):
    for path in sorted(module_dir.rglob("*")):
        relative = path.relative_to(module_dir)
        if path.is_dir() or EXCLUDED_DIRS.intersection(relative.parts):
            continue
        if path.suffix.lower() in EXCLUDED_SUFFIXES or path.name in EXCLUDED_NAMES:
            continue
        yield path, relative


def build(out_dir, module_dir=None, manifest=False, module=MODULE):
    if module not in MODULES:
        raise ValueError(f"{module} is not a module of this repository")
    module_dir = Path(module_dir or ODOO_DIR / module)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    version = manifest_version(module_dir)
    target = out_dir / f"{module}-{version}.zip"
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, relative in files(module_dir):
            info = zipfile.ZipInfo(f"{module}/{relative.as_posix()}", date_time=FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            info.create_system = 3
            archive.writestr(info, path.read_bytes(), compresslevel=9)
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    (out_dir / f"{target.name}.sha256").write_text(f"{digest}  {target.name}\n", encoding="ascii")
    if manifest:
        write_manifest(out_dir, target, version, digest, module)
    return target, digest


def write_manifest(out_dir, target, version, digest, module=MODULE):
    """The facts about the zip, as the web app reads them. Same zip, same bytes."""
    facts = {
        "module": module,
        "fileName": target.name,
        "version": version,
        "size": target.stat().st_size,
        "sha256": digest,
    }
    path = Path(out_dir) / MANIFEST_NAME
    path.write_text(json.dumps(facts, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--module", default=MODULE, choices=MODULES,
                        help="which add-on to build (default: the base module)")
    parser.add_argument("--out", default=str(ODOO_DIR.parent / "dist" / "odoo"))
    parser.add_argument("--manifest", action="store_true",
                        help=f"also write {MANIFEST_NAME} (file name, version, size, SHA-256) beside the zip")
    args = parser.parse_args(argv)
    target, digest = build(args.out, manifest=args.manifest, module=args.module)
    print(f"{target}\n{digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
