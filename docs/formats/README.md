# Format contracts

| Document | Format | Version |
|---|---|---|
| `F3M.md` | F3M1 scene / F3M2 cell container | writer 5; reader 1–5 |
| `G5M.md` | G5M1 game-data sidecar | writer 5; reader 2–5 |
| `G6M.md` | G6M1 gameplay pack (quests, scripts, IR) | writer 1; reader 1 |
| `I5M.md` | I5M1 item catalog | 1 |
| `C3M.md` | C3M1 skinned character mesh + `characters.idx` | 1 |
| `W5M.md` | W5M1 world index | 1 |
| `T3X.md` | tex3ds texture container usage | external |
| `RECIPE.md` | unified portable recipe envelope | 1 |
| `TEXTURE-RECIPE.md` | texture-specific recipe fields/operations | 1 |

Every format document must specify:

- magic;
- version;
- endianness;
- field sizes and order;
- alignment;
- optional fields;
- compatibility rules;
- error handling.

Changes to a magic, version, field layout, coordinate convention or status
meaning require a decision record in `docs/decisions/`.
