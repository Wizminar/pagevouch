# Credits

**Adapted code**

- `creditlens/calc.py`: the allow-listed arithmetic evaluator follows `research_agent/tools/calculator.py` in
  [Shrey-Vhr/company-research-agent](https://github.com/Shrey-Vhr/company-research-agent), extended with `metric[year]`
  references, functions and bounded powers.

  > MIT License. Copyright (c) 2026 Shrey Vohra
  >
  > Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:
  >
  > The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.
  >
  > THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

**Ideas, no code copied**

- Whole pages instead of cut-down chunks: [alanslzrr/finqa-rag-chatbot](https://github.com/alanslzrr/finqa-rag-chatbot).
- Page-level recall and a held-out split: [StanislavV01/pdfctx](https://github.com/StanislavV01/pdfctx).
- Distrust of model-graded accuracy: [joaopaulotr/financebench-rag-eval](https://github.com/joaopaulotr/financebench-rag-eval).

**Data**

- [FinanceBench](https://github.com/patronus-ai/financebench) (Islam et al., 2023), CC-BY-NC-4.0. Filings are downloaded, not included.
  `evals/gold/financebench.json` holds its questions and answers with annotations added here, under the same licence.
