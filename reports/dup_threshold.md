# Duplicate threshold

An automatic check with a language model compared 25 removed pairs with similarity in [0.85, 0.95) and 25 kept pairs in [0.75, 0.85), seed 42. Intervals are 95% Wilson.

| Measure | Rate |
|---|---|
| False merges (removed, but not the same exercise) | 0.0% [0.0%, 13.3%] (0/25) |
| Misses (kept, but the same exercise) | 96.0% [80.5%, 99.3%] (24/25) |

At most 2 wrong removals: **the removal threshold stays 0.85**.

| Pairs | Verdict | Count |
|---|---|---|
| removed | same | 25 |
| removed | parameter_variant | 0 |
| removed | different | 0 |
| kept | same | 24 |
| kept | parameter_variant | 1 |
| kept | different | 0 |
