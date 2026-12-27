test split, model ollama:qwen3.5:4b, 87 questions answered by every system

| System | Questions | n | Correct (95% CI) | Wrong | of which wrong scale | Abstained | Median s |
|---|---|---|---|---|---|---|---|
| baseline | number | 44 | 32% (18% to 45%) | 2 | 0 | 28 | 19.7 |
| baseline | yesno | 27 | 22% (7% to 37%) | 0 | 0 | 21 | 21.1 |
| baseline | unanswerable | 16 | 100% (100% to 100%) | 0 | 0 | 0 | 10.9 |
| agent | number | 44 | 68% (55% to 82%) | 13 | 1 | 1 | 7.2 |
| agent | yesno | 27 | 63% (44% to 81%) | 5 | 0 | 5 | 18.2 |
| agent | unanswerable | 16 | 100% (100% to 100%) | 0 | 0 | 0 | 24.1 |

| Compared on number and yes/no questions | Only first correct | Only second correct | Exact McNemar p |
|---|---|---|---|
| agent vs baseline | 29 | 2 | <0.0001 |
