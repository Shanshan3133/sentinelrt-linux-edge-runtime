"""Create bytes to be signed; key handling stays in OpenSSL/offline tooling."""
import argparse
import hashlib
import json
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("artifact", type=Path)
parser.add_argument("--version", type=int, required=True)
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
if args.version <= 0:
    parser.error("version must be positive")
size = args.artifact.stat().st_size
if not 0 < size <= 256 * 1024 * 1024:
    parser.error("artifact size must be 1 byte..256 MiB")
digest = hashlib.sha256()
with args.artifact.open("rb") as stream:
    while chunk := stream.read(1024 * 1024):
        digest.update(chunk)
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(json.dumps({"schema": 1, "version": args.version,
                                  "sha256": digest.hexdigest(), "size": size},
                                 sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
