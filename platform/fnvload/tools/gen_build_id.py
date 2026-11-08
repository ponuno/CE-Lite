#!/usr/bin/env python3
"""A fresh identity at link time, even when main.o did not change."""
import argparse
from datetime import datetime, timezone
import uuid

ap = argparse.ArgumentParser()
ap.add_argument('--out', required=True)
args = ap.parse_args()
identity = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ') + '-' + uuid.uuid4().hex[:12]
with open(args.out, 'w') as f:
    f.write('const char fnvload_build_id[] = "' + identity + '";\n')
