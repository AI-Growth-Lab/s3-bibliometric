<div align="center">

# S3 — Semantic Similarity Score

<!-- mcp-name: io.github.AI-Growth-Lab/s3-bibliometric -->

**Map the intellectual structure of a research field from what its papers say.**

The S3 bibliometric method reads the titles and abstracts of a field's papers, finds its research themes, and shows how
they cite and build on each other. Use it in your browser, from Claude or ChatGPT, in a notebook,
from Python or from R.

[![S3 downloads](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2FAI-Growth-Lab%2Fs3-bibliometric%2Fstats%2Fbadge.json&style=for-the-badge)](https://pypistats.org/packages/s3-bibliometric)

[![Paper](https://img.shields.io/badge/paper-J.%20Bus.%20Res.%20219%2C%20116582-0f6b74)](https://doi.org/10.1016/j.jbusres.2026.116582)
[![PyPI](https://img.shields.io/pypi/v/s3-bibliometric?label=PyPI&color=0f6b74)](https://pypi.org/project/s3-bibliometric/)
[![Downloads](https://img.shields.io/pypi/dm/s3-bibliometric?label=downloads&color=0f6b74)](https://pypistats.org/packages/s3-bibliometric)
[![S3 runs counted](https://img.shields.io/github/downloads/AI-Growth-Lab/s3-bibliometric/usage-counter/run.txt?label=S3%20runs%20counted&displayAssetName=false&color=0f6b74)](https://github.com/AI-Growth-Lab/s3-bibliometric/blob/main/docs/guide.md#the-usage-counter)
[![Guide](https://img.shields.io/badge/guide-step%20by%20step-0f6b74)](https://ai-growth-lab.github.io/s3-bibliometric/)
[![App](https://img.shields.io/badge/app-s3--bibliometric.com-0f6b74)](https://s3-bibliometric.com/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](https://github.com/AI-Growth-Lab/s3-bibliometric/blob/main/LICENSE)

**[Video tutorial (3 min)](https://youtu.be/xPJ_P2p9dtE)** ·
**[Step-by-step guide](https://ai-growth-lab.github.io/s3-bibliometric/)** ·
**[User guide](https://github.com/AI-Growth-Lab/s3-bibliometric/blob/main/docs/guide.md)** ·
**[Web app](https://s3-bibliometric.com/)** ·
**[Paper](https://doi.org/10.1016/j.jbusres.2026.116582)** ·
**[R package](https://github.com/AI-Growth-Lab/s3-bibliometric/tree/main/r)** ·
**[Propose an analysis](https://github.com/AI-Growth-Lab/s3-bibliometric/issues/new/choose)**

<a href="https://youtu.be/xPJ_P2p9dtE" title="Watch the 3-minute S3 tutorial on YouTube"><img src="https://img.youtube.com/vi/xPJ_P2p9dtE/maxresdefault.jpg" alt="S3 tutorial video: map a research field from titles and abstracts (3 minutes, YouTube)" width="640"></a>

▶ *Watch the 3-minute tutorial: export from Scopus, run S3, read the report.*

</div>

---

## 🚀 Start here: pick your way in

You need one file: your search results exported from Scopus as CSV
([how to export, step by step](https://ai-growth-lab.github.io/s3-bibliometric/scopus-export.html)).

| I want to… | Use | How to start |
|---|---|---|
| Get a map in my browser, nothing to install | **Web app** | Upload your export at **[s3-bibliometric.com](https://s3-bibliometric.com/)** (Scopus, Web of Science, Dimensions or OpenAlex) |
| Ask questions in plain language and get a literature-review report | **Claude Desktop or Claude Code** | Add S3 once, then ask *"Run S3 on my Scopus file and build the report"* ([guide](https://ai-growth-lab.github.io/s3-bibliometric/)) |
| Use ChatGPT or Claude.ai in the browser | **One command + upload** | Make the report with one command, then upload it to the chat ([guide](https://ai-growth-lab.github.io/s3-bibliometric/)) |
| Work in a notebook | **Google Colab or Jupyter** | Three cells: install, upload, run ([guide](https://ai-growth-lab.github.io/s3-bibliometric/)) |
| Write my own analysis | **Python library** | `pip install s3-bibliometric` ([user guide](https://github.com/AI-Growth-Lab/s3-bibliometric/blob/main/docs/guide.md)) |
| Work in R | **R package** | `remotes::install_github("AI-Growth-Lab/s3-bibliometric", subdir = "r")` ([docs](https://github.com/AI-Growth-Lab/s3-bibliometric/tree/main/r)) |

<details>
<summary><b>Quick start for Python, the command line and R</b></summary>

```bash
pip install s3-bibliometric
```

```python
import s3bib

res = s3bib.run_s3("scopus.csv")
res.communities()               # the research themes
res.answer("Q8")                # local vs global foundations of each theme
res.report("s3_report.html")    # the full report, organised for a literature review
```

Or in one command, without installing anything first ([uv](https://docs.astral.sh/uv/) runs it):

```bash
uvx --from s3-bibliometric s3bib report scopus.csv -o s3_report.html
```

In R:

```r
remotes::install_github("AI-Growth-Lab/s3-bibliometric", subdir = "r")
library(s3bibliometric)
res <- s3_run("scopus.csv")
s3_report(res, "s3_report.html")
```

S3 uses the text map, the published method, by default. For a hybrid map, use
`S3Config(map_weights="hybrid")`, `--map hybrid` or `map = "hybrid"`: S3 screens text plus each
citation relation at 5–40% weight and uses the best hybrid only when it raises both the silhouette
and the QI of the communities; otherwise it keeps the text map.

</details>

---

## ✨ What S3 gives you

- **The themes of your field**: communities of papers that say similar things, named by their
  distinctive terms.
- **What to read first**: the central papers of each theme, and its foundations inside the field
  (local citations) and beyond it (global citations).
- **How themes connect**: which themes cite and build on which, and the papers that bridge them.
- **How the field evolves**: growing and declining themes, and how they split over time.
- **Gaps and agenda**: knowledge gaps and emerging themes for your discussion section.
- **Methods and findings** (optional): methods, data, theories and findings per theme, from
  triples you upload or that Claude or ChatGPT extract from the abstracts.
- **Trust in the map**: the threshold choice (SII), coherence against other methods, an embedding
  map (UMAP) that shows how well the themes separate, and outliers that do not belong to the field.
- **Network indicators**: the map as a network (density, clustering, path length, small-world
  check, modularity on the citation and co-authorship layers) and each paper's position: degree,
  betweenness, PageRank, k-core, and its role as hub, connector or peripheral.

All of this comes as one HTML report organised for a literature review, with a methods paragraph
to adapt and reading lists for Zotero, EndNote or Mendeley.

---

## 🧭 How S3 works

S3 maps a field from *what papers say* rather than *who cites whom*. Citations come back in only to
describe and validate the themes. Full method in [`docs/method.md`](https://github.com/AI-Growth-Lab/s3-bibliometric/blob/main/docs/method.md).

```mermaid
flowchart LR
  A["📄 Titles + abstracts"] --> B["🧠 Embeddings<br/>(SBERT)"]
  B --> C["🔗 S3 similarity<br/>+ time ordering"]
  C --> D["🧩 Communities<br/>(Leiden)"]
  D --> E["🏷️ Themes<br/>(c-TF-IDF)"]
  E --> F["📈 Citation analysis<br/>(QI, MI)"]
  F --> G["🗺️ Intellectual<br/>structure"]
```

1. **Embeddings**: encode each title + abstract with `sentence-transformers/all-mpnet-base-v2`.
2. **S3 matrix + time-masking**: cosine similarity, then orient links by publication date
   (parameter `γ` optionally blends in citations; `γ = 0` is pure semantics).
3. **Community detection**: threshold the graph, partition with **Leiden**, keep the top-*N*
   *Conceptual Building Blocks* (elbow/scree).
4. **Topic characterisation**: label communities from distinctive terms (c-TF-IDF, optional LLM).
5. **Citation analysis**: Quality Index (QI), Maturity Index (MI), local/global citations.
6. **Intellectual structure**: the validated field map.

Metric definitions: [`docs/metrics.md`](https://github.com/AI-Growth-Lab/s3-bibliometric/blob/main/docs/metrics.md).
Input data and where to get it: [`docs/data-format.md`](https://github.com/AI-Growth-Lab/s3-bibliometric/blob/main/docs/data-format.md).

---

## 📚 Documentation

| | |
|---|---|
| [Step-by-step guide](https://ai-growth-lab.github.io/s3-bibliometric/) | Setup for Claude Desktop, Claude Code, ChatGPT, Colab and R, in pictures |
| [Map a research field from a Scopus export](https://ai-growth-lab.github.io/s3-bibliometric/map-research-field-from-scopus.html) | The short how-to, with code for Python, R, Colab and Claude |
| [Which tool when?](https://ai-growth-lab.github.io/s3-bibliometric/compare-bibliometric-tools.html) | S3, VOSviewer, bibliometrix, pyBibX and BERTopic compared |
| [Scopus export](https://ai-growth-lab.github.io/s3-bibliometric/scopus-export.html) | Which fields to tick, and why |
| [User guide](https://github.com/AI-Growth-Lab/s3-bibliometric/blob/main/docs/guide.md) | The full manual: maps and the hybrid screening, triples, networks, the three levels, the report, every option, the 28 Claude tools |
| [R package](https://github.com/AI-Growth-Lab/s3-bibliometric/tree/main/r) | `s3bibliometric`: the same results from R |
| [Method](https://github.com/AI-Growth-Lab/s3-bibliometric/blob/main/docs/method.md) · [Metrics](https://github.com/AI-Growth-Lab/s3-bibliometric/blob/main/docs/metrics.md) · [Data](https://github.com/AI-Growth-Lab/s3-bibliometric/blob/main/docs/data-format.md) | The method and its measures |

---

## 💡 Propose a new analysis

S3 already maps themes and their citations. There are many more ways to analyse the same data:
**funding**, author **collaboration**, **geography**, **temporal trends** or **research impact**
across the themes S3 finds. This repository is where you propose them.

```mermaid
flowchart LR
  A["💡 You propose an idea<br/>(open an issue)"] --> B["💬 Discussion"]
  B --> C["🔬 Authors test it on the app/data"]
  C -- validated --> D["🚀 Built into S3"]
  D --> E["📒 Recorded in /proposals"]
  E --> F["🎉 You're credited as a contributor"]
  C -- not yet --> G["🗄️ Parked / declined<br/>with feedback"]
```

1. **Open an [💡 Analysis idea](https://github.com/AI-Growth-Lab/s3-bibliometric/issues/new/choose) issue**: a guided form walks you through it.
2. The community and authors **discuss** whether it is feasible.
3. The authors **prototype and test it** on the app and the underlying data.
4. If it works, it is **built into the app and the library** for everyone, and recorded in [`proposals/`](https://github.com/AI-Growth-Lab/s3-bibliometric/blob/main/proposals/README.md).
5. **You are credited** in [`CONTRIBUTORS.md`](https://github.com/AI-Growth-Lab/s3-bibliometric/blob/main/CONTRIBUTORS.md) and in the repository's history.

Worked examples: [funding](https://github.com/AI-Growth-Lab/s3-bibliometric/blob/main/proposals/examples/0001-funding-analysis.md) and
[geography](https://github.com/AI-Growth-Lab/s3-bibliometric/blob/main/proposals/examples/0002-geographic-analysis.md). The full lifecycle, review criteria and
crediting rules are in [`docs/proposal-process.md`](https://github.com/AI-Growth-Lab/s3-bibliometric/blob/main/docs/proposal-process.md).

> Not every idea makes it into the app, but every serious proposal gets a fair review and concrete
> feedback.

---

## ❓ FAQ

<details>
<summary><b>Do I need to know how to code?</b></summary>

No. Use the [web app](https://s3-bibliometric.com/), or follow the
[step-by-step guide](https://ai-growth-lab.github.io/s3-bibliometric/) to run S3 from Claude, ChatGPT or a
Colab notebook by copying a few lines.
</details>

<details>
<summary><b>Which data can I use?</b></summary>

A Scopus CSV export works best: title and abstract are required, and references, authors,
affiliations, keywords and funding unlock more of the analysis. The web app also reads Web of
Science, Dimensions and OpenAlex exports; the Python library reads Web of Science and OpenAlex
exports that have Title and Abstract columns. See the
[Scopus export guide](https://ai-growth-lab.github.io/s3-bibliometric/scopus-export.html).
</details>

<details>
<summary><b>Where does my data go?</b></summary>

With the Python library (Claude Desktop, Claude Code, the command line, R or Jupyter), S3 runs on
your own computer. In Google Colab it runs on Google's servers, and with the web app your file is
uploaded to the app. Extracting triples with Claude or ChatGPT sends titles and abstracts to that
service.
</details>

<details>
<summary><b>How is S3 different from citation-based maps?</b></summary>

Bibliographic coupling and co-citation group papers by who they cite, so new papers with few
citations and papers without reference lists are hard to place. S3 groups papers by what they say,
then uses citations to describe and validate the themes. The paper compares S3 with bibliographic
coupling, BERTopic and random clusters (Tables 5–7).
</details>

---

## 🔢 Help show that S3 is used

Two live numbers are at the top. **S3 downloads** is the total from PyPI since the first version (November
2026), updated every day; it leaves out mirror sites but includes automated downloads. **S3 runs counted** is
finished S3 runs of people who agreed to be counted; it is a minimum, because GitHub counts runs close together on one computer as one. Counting runs is **off unless you say yes**, and sends only that a run finished: no name, file, papers or settings.

| Where you use S3 | How to be counted |
|---|---|
| Claude Desktop, Claude Code | Claude asks you once; answer yes or no |
| Terminal | `s3bib report` asks once, or run `s3bib count-usage on` |
| Python, Colab | `s3bib.count_usage(True)` |
| R | `s3_count_usage(TRUE)` |

[Exactly what is sent, and how to switch it off](https://github.com/AI-Growth-Lab/s3-bibliometric/blob/main/docs/guide.md#the-usage-counter)

---

## 📂 Repository structure

<details>
<summary>Show the folders</summary>

```
.
├── README.md                  ← you are here
├── src/s3bib/                 ← the Python library, command line and Claude (MCP) server
├── r/                         ← the R package s3bibliometric
├── tests/                     ← tests on real data (Python); r/tests for R
├── docs/
│   ├── guide.md               ← the full user guide
│   ├── method.md              ← how the S3 method works
│   ├── metrics.md             ← QI, MI, TCI, silhouette, citation definitions
│   ├── data-format.md         ← input data and where to get it
│   ├── proposal-process.md    ← the submit → test → implement → credit lifecycle
│   ├── index.html             ← step-by-step guide (ai-growth-lab.github.io/s3-bibliometric)
│   └── scopus-export.html     ← how to export from Scopus
├── proposals/                 ← 💡 the catalogue of analysis ideas and their status
├── examples/                  ← implemented analyses (notebooks / outputs)
├── notebooks/                 ← exploratory notebooks
├── data/                      ← where input data goes (large exports stay out of git)
├── CONTRIBUTORS.md            ← 🎉 people credited for accepted ideas and contributions
├── CONTRIBUTING.md            ← how to contribute
├── CODE_OF_CONDUCT.md
├── CITATION.cff
├── pyproject.toml
└── LICENSE                    ← MIT
```

</details>

---

## 🤝 Contributing

The main way to contribute is to **[propose an analysis](https://github.com/AI-Growth-Lab/s3-bibliometric/issues/new/choose)**.
You can also improve the method or the code, add a worked example from your own field to
[`examples/`](https://github.com/AI-Growth-Lab/s3-bibliometric/blob/main/examples/README.md), or fix the docs: see
[`CONTRIBUTING.md`](https://github.com/AI-Growth-Lab/s3-bibliometric/blob/main/CONTRIBUTING.md). Everyone whose proposal is
accepted, or who contributes code or docs, is credited in
[`CONTRIBUTORS.md`](https://github.com/AI-Growth-Lab/s3-bibliometric/blob/main/CONTRIBUTORS.md). Please be respectful: see the
[Code of Conduct](https://github.com/AI-Growth-Lab/s3-bibliometric/blob/main/CODE_OF_CONDUCT.md).

## 📣 Citation

If you use S3, please cite the paper (also in [`CITATION.cff`](https://github.com/AI-Growth-Lab/s3-bibliometric/blob/main/CITATION.cff),
which GitHub's **Cite this repository** button reads):

> Bekamiri, H., Østergaard, C. R., & Timmermans, B. (2027). Semantic similarity score: A new method
> for mapping intellectual structures in business research. *Journal of Business Research*, 219,
> 116582. https://doi.org/10.1016/j.jbusres.2026.116582

<details>
<summary>BibTeX</summary>

```bibtex
@article{bekamiri2027s3,
  author  = {Bekamiri, Hamid and {\O}stergaard, Christian R. and Timmermans, Bram},
  title   = {Semantic similarity score: A new method for mapping intellectual structures in business research},
  journal = {Journal of Business Research},
  volume  = {219},
  pages   = {116582},
  year    = {2027},
  doi     = {10.1016/j.jbusres.2026.116582}
}
```

</details>

## 📜 License

Released under the [MIT License](https://github.com/AI-Growth-Lab/s3-bibliometric/blob/main/LICENSE).

## 🙏 Acknowledgements

Created by [Hamid Bekamiri](https://github.com/HamidBekamiri) with co-authors
[Christian Richter Østergaard](https://orcid.org/0000-0003-1782-202X) and Bram Timmermans
(see [`CONTRIBUTORS.md`](https://github.com/AI-Growth-Lab/s3-bibliometric/blob/main/CONTRIBUTORS.md)). The app was built with
substantial AI-assisted ("vibe") coding; community ideas and contributions to extend and strengthen
it are warmly welcomed.
