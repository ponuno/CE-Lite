# tools/converter

Deterministic frontend for the CE-Lite asset pipeline.

```powershell
py -3.13 tools/converter/ce_convert.py scan "D:/FNV/Data" --out build/resolved_graph.json
py -3.13 tools/converter/ce_convert.py build "D:/FNV/Data" --recipes recipes/ --out build
py -3.13 tools/converter/ce_convert.py validate build/build-<id>
py -3.13 tools/converter/ce_convert.py verify build/build-<id>
py -3.13 tools/converter/ce_convert.py report build/build-<id> --open
```

The converter resolves game Data plus ordered mod folders (or a Mod Organizer 2
profile), selects portable recipes by content hash, applies safe fallbacks,
validates every replacement and writes a transactional overlay. It never edits
the source installation.

Canonical contract and limitations: `docs/CONVERTER.md`.

Tests:

```powershell
py -3.13 -B -m unittest discover -s tools/converter/tests -v
```
