# PageVouch

[![tests](https://github.com/Wizminar/pagevouch/actions/workflows/tests.yml/badge.svg)](https://github.com/Wizminar/pagevouch/actions/workflows/tests.yml)

Ask a question about a US company's financial filings. PageVouch finds the right pages, works out the answer, and highlights each figure on the page it came from. If it cannot find the answer, or cannot find its figures on the pages, it says so.

> **Does American Water Works have positive working capital based on FY2022 data?**
> **No.** Current assets of $1,250 million less current liabilities of $2,811 million is -$1,561 million.

![The demo answering a question, with the figures highlighted on the filing page](docs/demo.png)

## What you can do

- **Ask** a question in plain words. You see the figures, the calculation and the filing page side by side.
- **Browse 32 companies** and their key figures. Choose a figure to see where it is printed.
- **Choose the model** in Settings: free on your own computer, on another server, or through an API key.

| Companies | Settings |
|---|---|
| ![A table of companies with revenue and net income](docs/companies.png) | ![Choosing where the model runs](docs/settings.png) |

**Contents:** [Results](#results) | [How it works](#how-it-works) | [Install](#install) | [Choosing a model](#choosing-a-model) | [How it was tested](#how-it-was-tested) | [Limitations](#limitations)

## Results

On 87 held-out questions, run once after the code was frozen, with the same free local model (Qwen 3.5 4B) for both systems:

| Correct answers | Plain RAG | PageVouch |
|---|---|---|
| Numbers and ratios (44) | 14 (32%) | **30 (68%)** |
| Yes/no (27) | 6 (22%) | **17 (63%)** |
| Both together (71) | 20 (28%) | **47 (66%)** |
| Not in the filings, should be declined (16) | 16 | 16 |

PageVouch alone was right on 29 questions and plain RAG alone on 2 (exact McNemar test, p < 0.001).

**The cost: PageVouch also gives more wrong answers, 18 against 2.** Plain RAG declined 49 of the 71 questions, while PageVouch declined 6. So when PageVouch answers it is right 72% of the time (47 of 65), against 91% (20 of 22) for plain RAG. Most of these mistakes are a wrong formula or conclusion built on real figures, which the checker does not catch. That is why the demo shows the formula and the pages.

### What each part adds

Each row changes one thing. "Not in the filings" is the 16 questions that should be declined.

| Version | Right, of 71 | Wrong | Declined | Not in the filings: declined, of 16 |
|---|---|---|---|---|
| Plain RAG | 20 (28%) | 2 | 49 | 16 |
| + search inside the right filing | 19 (27%) | 5 | 47 | 16 |
| + agents, without the graph or its figures | 33 (46%) | 18 | 20 | 16 |
| + knowledge graph (PageVouch) | **47 (66%)** | 18 | 6 | 16 |
| PageVouch without the checker | 46 (65%) | 18 | 7 | 14 |

- **The agents and the knowledge graph made the difference.** Each one's gain is statistically significant (p = 0.004 and p = 0.009).
- **Better search alone did not help** this small model answer more questions.
- **The checker did not measurably raise accuracy.** One more question was right with it, which could be chance. It did stop two made-up answers to questions the filings don't cover, too few to be sure of the effect.

### Search on its own

Search alone, measured by whether an evidence page is in the top 5 (109 questions):

| Search | Right filing | Evidence page |
|---|---|---|
| Meaning only | 92% | 44% |
| Keyword only | 71% | 22% |
| Both, inside the named filings | **96%** | **52%** |

Full tables with confidence intervals are in [results/summary_test.md](results/summary_test.md). Ignore the seconds there: the computer was busy with other work during some runs. The answering code has not changed since the test. The interface, the model settings and the project's name have.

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
| Model | Local and free by default, or your own server or API key | Qwen 3.5 4B through Ollama |
| Demo | Shows each agent's step live, the sum, and the highlighted page | FastAPI, HTML, CSS, JavaScript |

The graph checks itself: in all 119 filing-years where both totals were found, total assets equal liabilities plus equity. Filing-years that failed this check were removed.

## Install

You need:

- **Python 3.12** or newer
- **[Ollama](https://ollama.com/download)**, to run the model for free on your computer. Skip it if you will only use an API key.
- **About 7 GB of free disk space**, including the model. Linux needs a few GB more, because PyTorch brings its graphics card files. It was built on a Mac with 16 GB of memory.

Setup downloads the 84 filings from FinanceBench and builds the search index. You only do it once. Installing and setting up took about 10 minutes on that Mac, not counting the model download.

### macOS

```bash
brew install python@3.12 git
git clone https://github.com/Wizminar/pagevouch.git
cd pagevouch
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e .
ollama pull qwen3.5:4b
python -m pagevouch.setup
python server.py
```

### Windows

In PowerShell, with [Python 3.12](https://www.python.org/downloads/) and [Git](https://git-scm.com/download/win) installed:

```powershell
git clone https://github.com/Wizminar/pagevouch.git
cd pagevouch
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e .
ollama pull qwen3.5:4b
python -m pagevouch.setup
python server.py
```

If PowerShell refuses to run the activate script, run `Set-ExecutionPolicy -Scope Process RemoteSigned` and try that line again. It only affects the open window.

### Linux

On Ubuntu 24.04 or Debian 13. Other distributions need the same packages under their own names.

```bash
sudo apt install python3 python3-venv git
git clone https://github.com/Wizminar/pagevouch.git
cd pagevouch
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
ollama pull qwen3.5:4b
python -m pagevouch.setup
python server.py
```

**Then open http://localhost:8000.** Next time, activate the environment and run `python server.py`.

### What has been checked

GitHub installs PageVouch and runs its tests on macOS, Windows and Linux after every change. The full setup and the app itself have only been run on a Mac with Apple silicon.

### If something goes wrong

| What you see | What to do |
|---|---|
| "Can't reach the model" | Start Ollama, or open its app. |
| "That model isn't installed" | Run `ollama pull qwen3.5:4b`. |
| "Can't open the search index" | Close any other copy of PageVouch or a running evaluation. The index allows one program at a time. If you never ran setup, run it. |
| Setup stopped halfway | Run it again. It skips the steps that finished. |
| Answers are slow | The model shares memory with your other apps. Close some, or choose another model in Settings. |

## Choosing a model

Open **Settings** in the app.

| Option | What you enter | Cost and privacy |
|---|---|---|
| This computer | Pick any model you have in Ollama | Free. Nothing leaves your computer. |
| Another server | Its address, such as `http://192.168.1.20:11434` for Ollama, or an OpenAI-compatible server such as vLLM or LM Studio | Your question and the pages it reads go to that server. |
| API key | Anthropic, OpenAI, Google Gemini, Groq, or another OpenAI-compatible service | You pay the provider. Your question and the pages it reads go to them. |

Keys stay in memory until the server stops. They are never written to disk, never shown again, and only sent to the provider you entered them for. The app only listens on your own computer.

**The results above are for Qwen 3.5 4B only.** The API key providers have not been tried with a real key yet, and other models' accuracy has not been measured.

## Repeat the evaluation

```bash
pip install -e ".[dev]"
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
| [Shrey-Vhr/company-research-agent](https://github.com/Shrey-Vhr/company-research-agent) | Its critic, another model call, added no accuracy in its own tests | The checker is code that looks for each figure on the page. It added little accuracy here too (see [what each part adds](#what-each-part-adds)) |

## Limitations

- **Written answers are not graded by code.** 50 of the 150 questions need a prose answer. A script prepares 15 of them for blind grading by hand.
- **The checker proves figures, not reasoning.** It confirms that each number is on the page. It cannot tell that a formula left out a year or that a conclusion is backwards.
- **The test is small.** Read the confidence intervals, not only the percentages.
- **The test is not perfectly blind.** The step that matches a question to its filing was checked on all 150 questions, including test ones. It misses the right filing on 6.
- **References can be debatable.** For AES's inventory turnover the reference gives 9.5, using year-end inventory. PageVouch uses the average and gets 12.1, which is marked wrong.
- **Some figures in the graph are wrong.** A few come from tables that cover only the parent company, one group or one quarter. For example, American Express's revenue was read from a parent-only table. The Companies pages leave these out, but the answering code tested above still uses them.
- **Gaps in the graph.** If a company does not report one input of a ratio, the graph gives no answer for it and the model has to read the pages.
- **The answer types and the 22 unanswerable questions were added for this project** and have not been independently reviewed. For the figures described as not disclosed, a search of the filings found none.
- **Not financial advice.** It is a student project covering 84 filings.

## Next steps

- Fine-tune the small model on financial questions and measure whether it helps.
- Remove the wrong figures from the graph and run the test again on new questions.
- Cross-check the graph against the SEC's official XBRL figures.
- Move the graph to Neo4j if it grows beyond these filings.

## Credits

Adapted code, ideas and data licences are listed in [NOTICE.md](NOTICE.md). FinanceBench is CC-BY-NC-4.0, so its questions are for non-commercial use. Company names and logos are trademarks of their owners, and PageVouch is not connected to any of them.
