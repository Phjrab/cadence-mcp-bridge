# Floorplan for placeholder at toy-parent

- Review digest `09ecdb7730f5b69628d17b6025ad0e3357ac07cc5d498bbdb55b55d4f6b82c95`
- Rule pack `c27f4d5505f9f7a8d37494785c597b94ebab85cfb38845a16673d04212bd64eb` (synthetic_placeholder)
- Outline (0, 0) to (40000, 30000) at 10 DBU/um, grid 5 DBU
- Metals PlaceholderLower/mock, PlaceholderUpper/mock

| Item | Identity | Position in DBU or members | Detail |
| --- | --- | --- | --- |
| Block | west | (5000, 7000) to (17500, 23000) | R0, toy-west |
| Block | east | (22500, 7000) to (35000, 23000) | MY, toy-east |
| Supply rail | top-rail | (0, 26000) to (40000, 29000) | horizontal, PlaceholderUpper/mock |
| Ground rail | bottom-rail | (0, 1000) to (40000, 4000) | horizontal, PlaceholderUpper/mock |
| Pin | PlaceholderIn | (5000, 15000) | west left, PlaceholderLower/mock |
| Pin | PlaceholderOut | (35000, 15000) | east right, PlaceholderLower/mock |
| Pin | PlaceholderTap | (20000, 30000) | outline top, PlaceholderUpper/mock |
| Match | toy-pair | toy-west, toy-east | mirror |

Review only. Obtain user approval before fork. DRC and LVS have not run.
