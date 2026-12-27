dev split, model ollama:qwen3.5:4b, 35 questions answered by every system

| System | Questions | n | Correct (95% CI) | Wrong | of which wrong scale | Abstained | Median s |
|---|---|---|---|---|---|---|---|
| baseline | number | 19 | 42% (21% to 63%) | 2 | 1 | 9 | 23.2 |
| baseline | yesno | 10 | 20% (0% to 50%) | 1 | 0 | 7 | 18.2 |
| baseline | unanswerable | 6 | 100% (100% to 100%) | 0 | 0 | 0 | 14.1 |
| agent | number | 19 | 79% (58% to 95%) | 3 | 0 | 1 | 7.4 |
| agent | yesno | 10 | 50% (20% to 80%) | 2 | 0 | 3 | 24.0 |
| agent | unanswerable | 6 | 100% (100% to 100%) | 0 | 0 | 0 | 21.5 |

| Compared on number and yes/no questions | Only first correct | Only second correct | Exact McNemar p |
|---|---|---|---|
| agent vs baseline | 12 | 2 | 0.0129 |
