"""Sandbox entrypoint: copy PREDICTED.json to /output (no network, no secrets)."""
import os
import shutil
import sys

src = os.path.join(os.environ.get("MAKEFUN_BOT_DIR", "/bot"), "PREDICTED.json")
dst_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
os.makedirs(dst_dir, exist_ok=True)
try:
    shutil.copyfile(src, os.path.join(dst_dir, "PREDICTED.json"))
except OSError as err:
    print(f"PREDICTED.json could not be copied: {err}", file=sys.stderr)
    sys.exit(1)
