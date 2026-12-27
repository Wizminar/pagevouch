# CreditLens

Ask a question about a US company's financial filings. CreditLens finds the right pages, works out the answer, and highlights each figure on the page it came from. If it cannot find the answer, or cannot find its figures on the pages, it says so.

> **Does American Water Works have positive working capital based on FY2022 data?**
> **No.** Current assets of $1,250 million less current liabilities of $2,811 million is -$1,561 million.

![The demo answering a question, with the figures highlighted on the filing page](docs/demo.png)

Pick a company to see its filings and what you can ask.

![The company grid with logos and the measured accuracy](docs/companies.png)

## Results

On 87 held-out questions, run once after the code was frozen, with the same free local model (Qwen 3.5 4B) for both systems:

| Correct answers | Plain RAG | CreditLens |
|---|---|---|
| Numbers and ratios (44) | 14 (32%) | **30 (68%)** |
| Yes/no (27) | 6 (22%) | **17 (63%)** |
| Both together (71) | 20 (28%) | **47 (66%)** |
| Not in the filings, should be declined (16) | 16 | 16 |

CreditLens alone was right on 29 questions and plain RAG alone on 2 (exact McNemar test, p < 0.001).

**The cost: CreditLens also gives more wrong answers, 18 against 2.** Plain RAG declined 49 of the 71 questions, while CreditLens declined 6. So when CreditLens answers it is right 72% of the time (47 of 65), against 91% (20 of 22) for plain RAG. Most of these mistakes are a wrong formula or conclusion built on real figures, which the checker does not catch. That is why the demo shows the formula and the pages.

Search alone, measured by whether an evidence page is in the top 5 (109 questions):

| Search | Right filing | Evidence page |
|---|---|---|
| Meaning only | 92% | 44% |
| Keyword only | 71% | 22% |
| Both, inside the named filings | **96%** | **52%** |

Full tables with confidence intervals are in [results/summary_test.md](results/summary_test.md).

## How it works

```mermaid
flowchart LR
    Q[Question] --> P[Planner<br/>picks filings and a formula]
    P --> R[Retriever<br/>searches pages, looks up figures]
    R --> A[Analyst<br/>answers]
    A --> C{Checker<br/>is every figure<br/>on its page?}
    C -- yes --> S[Answer with sources]
    C -- no, first time --> R
    C -- no, second time --> N[Declines to answer]
    M[(Milvus<br/>47,448 chunks)] --> R
    G[(Knowledge graph<br/>4,466 figures)] --> R
```

The model decides what to look for and reads text. Code does everything that has to be exact.

| Part | What it does | Built with |
|---|---|---|
| Search | Finds passages by meaning and by keyword, only inside the filings the question names | Milvus Lite, bge-small embeddings, BM25 |
| Knowledge graph | Links company, filing, line item, year, value and page | NetworkX, built by rules from the printed statements |
| Agents | Plan, retrieve, answer, check, with one retry | LangGraph, LangChain |
| Calculator | Runs formulas such as `current_assets[2022] - current_liabilities[2022]` | A small allow-listed Python evaluator |
| Model | Local and free by default | Qwen 3.5 4B through Ollama |
| Demo | Shows each agent's step live, the sum, and the highlighted page | FastAPI, HTML, CSS, JavaScript |

The graph checks itself: in all 119 filing-years where both totals were found, total assets equal liabilities plus equity. Filing-years that failed this check were removed.

## Run it

You need Python 3.12 and [Ollama](https://ollama.com). It was built on a Mac with 16 GB of memory.

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
ollama pull qwen3.5:4b
python -m creditlens.setup      # downloads 84 filings, builds the index and the graph
python server.py                # then open http://localhost:8000
```

**Cloud model (optional, not tested yet).** Install with `pip install -e ".[cloud]"` and set `ANTHROPIC_API_KEY`. The app then offers Claude Opus 5.6 as a second choice. This costs money per question.

**Repeat the evaluation**

```bash
pytest
python -m evals.retrieval test
python -m evals.answers run agent test
python -m evals.answers run baseline test
python -m evals.answers report test
```

## How it was tested

- **Questions:** [FinanceBench](https://github.com/patronus-ai/financebench), 150 questions written by people about real filings, plus 22 added here that the filings cannot answer.
- **Held-out companies:** the system was tuned on questions about 8 companies and tested once on the other 24.
- **Graded by code, not by another model:** a number must be within 1% or match the reference at its printed precision. Yes/no must match.
- **A fair baseline:** plain RAG uses the same model, the same freedom to decline and the same reply format. An early version of that format made both systems decline too soon and made the baseline look far worse than it is. It was fixed before testing.

## What it improves on

These projects were studied first. Each does something well, and each left a gap.

| Project | Gap | Here |
|---|---|---|
| [joaopaulotr/financebench-rag-eval](https://github.com/joaopaulotr/financebench-rag-eval) | Checks that the right document was found, not the right page | Measures whether the evidence page was found |
| [Shrey-Vhr/company-research-agent](https://github.com/Shrey-Vhr/company-research-agent) | Its critic, another model call, added no accuracy in its own tests | The checker is code that looks for each figure on the page |

## Limitations

- **Written answers are not graded by code.** 50 of the 150 questions need a prose answer. A script prepares 15 of them for blind grading by hand.
- **The checker proves figures, not reasoning.** It confirms that each number is on the page. It cannot tell that a formula left out a year or that a conclusion is backwards.
- **The test is small.** Read the confidence intervals, not only the percentages.
- **The test is not perfectly blind.** The step that matches a question to its filing was checked on all 150 questions, including test ones. It misses the right filing on 6.
- **References can be debatable.** For AES's inventory turnover the reference gives 9.5, using year-end inventory. CreditLens uses the average and gets 12.1, which is marked wrong.
- **Gaps in the graph.** If a company does not report one input of a ratio, the graph gives no answer for it and the model has to read the pages.
- **The answer types and the 22 unanswerable questions were added for this project** and have not been independently reviewed. For the figures described as not disclosed, a search of the filings found none.
- **Not financial advice.** It is a student project covering 84 filings.

## Next steps

- Fine-tune the small model on financial questions and measure whether it helps.
- Cross-check the graph against the SEC's official XBRL figures.
- Move the graph to Neo4j if it grows beyond these filings.

## Credits

Adapted code, ideas and data licences are listed in [NOTICE.md](NOTICE.md). FinanceBench is CC-BY-NC-4.0, so its questions are for non-commercial use. Company names and logos are trademarks of their owners, and CreditLens is not connected to any of them.
