# Frozen 28 November fixture baseline

The original synthetic benchmark and Curator receipts are preserved here. The counts below classify the original recorded API status. A successful execution can still return the wrong answer. The report did not retain executed rows, so it does not distinguish grain, filtering, projection and calculation defects within that category.

| Mode | Correct | Joins correct | Business correct | Successful executions with a mismatch | Clarifications |
| --- | ---: | ---: | ---: | ---: | ---: |
| Automatic | 20/32 | 1/8 | 5/8 | 12 | 0 |
| Typed | 16/32 | 0/8 | 2/8 | 11 | 5 |
| SQL fallback | 16/32 | 1/8 | 1/8 | 7 | 9 |

The approved regional view left automatic mode at 20/32 and moved typed mode from 16/32 to 18/32. The intentionally wrong view moved automatic mode from 20/32 to 18/32. Rollback restored 20/32.

[Raw comparison](fixture-comparison.json) · [Raw Curator receipts](fixture-curator.json)
