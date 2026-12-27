test split, model ollama:qwen3.5:4b, 87 questions answered by every system

| System | Questions | n | Correct (95% CI) | Wrong | of which wrong scale | Abstained | Median s |
|---|---|---|---|---|---|---|---|
| baseline | number | 44 | 32% (18% to 45%) | 2 | 0 | 28 | 19.7 |
| baseline | yesno | 27 | 22% (7% to 37%) | 0 | 0 | 21 | 21.1 |
| baseline | unanswerable | 16 | 100% (100% to 100%) | 0 | 0 | 0 | 10.9 |
| right_filing | number | 44 | 32% (18% to 45%) | 4 | 0 | 26 | 25.4 |
| right_filing | yesno | 27 | 19% (4% to 33%) | 1 | 0 | 21 | 17.4 |
| right_filing | unanswerable | 16 | 100% (100% to 100%) | 0 | 0 | 0 | 11.7 |
| agent_no_graph | number | 44 | 41% (27% to 57%) | 14 | 2 | 12 | 28.2 |
| agent_no_graph | yesno | 27 | 56% (37% to 74%) | 4 | 0 | 8 | 25.3 |
| agent_no_graph | unanswerable | 16 | 100% (100% to 100%) | 0 | 0 | 0 | 25.6 |
| agent_no_checker | number | 44 | 68% (55% to 82%) | 12 | 0 | 2 | 9.1 |
| agent_no_checker | yesno | 27 | 59% (41% to 78%) | 6 | 0 | 5 | 21.9 |
| agent_no_checker | unanswerable | 16 | 88% (69% to 100%) | 2 | 0 | 0 | 15.0 |
| agent | number | 44 | 68% (55% to 82%) | 13 | 1 | 1 | 7.2 |
| agent | yesno | 27 | 63% (44% to 81%) | 5 | 0 | 5 | 18.2 |
| agent | unanswerable | 16 | 100% (100% to 100%) | 0 | 0 | 0 | 24.1 |

| Compared on number and yes/no questions | Only first correct | Only second correct | Exact McNemar p |
|---|---|---|---|
| right_filing vs baseline | 4 | 5 | 1.0000 |
| agent_no_graph vs right_filing | 18 | 4 | 0.0043 |
| agent vs agent_no_graph | 20 | 6 | 0.0094 |
| agent vs agent_no_checker | 2 | 1 | 1.0000 |
| agent vs baseline | 29 | 2 | <0.0001 |
