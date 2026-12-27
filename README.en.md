<p align="center"><a href="README.md">简体中文</a> · <strong>English</strong></p>

<h1 align="center">Pokémon Research Pokédex</h1>

<p align="center"><strong>Chinese Q&amp;A · Team building · Image generation</strong></p>

<p align="center">
  <a href="#screenshots">Screenshots</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#results">Results</a>
</p>

Which Fire-type Pokémon first appeared in Generation I? The Pokédex lists all 12, links to each entry, and shows how it checked the count. You can also lock in your favorite teammates and search for a team that covers their weaknesses, or turn visual details from Pokédex entries into an image prompt.

[![National Pokédex with a species grid and a detail panel showing Bulbasaur’s types, abilities, and six base stats](docs/media/pokedex.png)](docs/media/pokedex.png)

**1,025 species · 18 types · 2,334 searchable documents**

The Pokédex, evidence-based Q&A, and team optimizer run on a CPU without an API key. [Optional models](#optional-models) add semantic search, natural-language explanations, and local image generation.

## Screenshots

<table>
  <tr>
    <th width="33%">Q&amp;A</th>
    <th width="33%">Team builder</th>
    <th width="34%">Workshop</th>
  </tr>
  <tr>
    <td align="center"><a href="docs/media/rag.png"><img src="docs/media/rag.png" alt="R2 lists all 12 Generation I Fire types and shows the query steps" width="100%"></a></td>
    <td align="center"><a href="docs/media/team.png"><img src="docs/media/team.png" alt="Six recommended team members, a score breakdown, and fitness over successive generations" width="100%"></a></td>
    <td align="center"><a href="docs/media/workshop.png"><img src="docs/media/workshop.png" alt="The workshop shows an expanded prompt and a locally generated image of a young, four-legged, fire-themed creature" width="100%"></a></td>
  </tr>
  <tr>
    <td valign="top">Inspect the filters and check every match.</td>
    <td valign="top">Lock members and track defensive coverage and fitness.</td>
    <td valign="top">Edit a prompt using Pokédex details and generate an image locally.</td>
  </tr>
</table>

Click any screenshot to enlarge it. The screenshots show the Chinese interface. The Q&A example uses local evidence only. The team score and workshop image each come from a single demo. See the [experiment records](docs/research/README.md) for aggregate results.

**Switch languages** using **中文 / EN** in the header or Settings. The app opens in Chinese by default. Your browser remembers your choice and syncs it across tabs on the same site. If local storage is blocked, the change lasts until you reload or close the page.

Search the Pokédex by English name, Chinese name, or number. The Q&A parser expects Chinese. Selecting an English example submits the corresponding Chinese question. Answers and source passages stay in their original language.

## Quick start

Clone or download the repository and run the commands from its root. You’ll need Python 3.11–3.13, npm, and Node.js (20.x from 20.19 onward, or 22.12 and above). The initial setup downloads dependencies and Pokédex data. The app fetches uncached artwork on demand.

### Windows / PowerShell

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

Setup creates the virtual environment, installs dependencies, builds the frontend, and populates the database. On subsequent runs, use only the second command. If port 8765 is busy, append `-Port 8766` and open the app on that port.

For tests and experiments on Windows, use `.\.venv\Scripts\python.exe` in place of `python` below if you haven’t activated the environment.

<details>
<summary><strong>Linux / macOS setup</strong></summary>

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python scripts/build_data.py
cd frontend
npm ci
npm run build
cd ..
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8765
```

</details>

Open the [local Pokédex](http://127.0.0.1:8765) or [API docs](http://127.0.0.1:8765/docs). In **问答** (Q&A), choose **R1** or **R2**. Paste a Chinese query from the first column.

| Query to paste | What to check |
|---|---|
| 皮卡丘的种族值是多少？ | Pikachu’s base stats are 35, 55, 40, 50, 50, and 90, totaling **320**. |
| 列出第一世代所有火属性宝可梦 | **12** Generation I Fire types match after checking both type slots and removing duplicate Pokédex IDs. |
| 水和地面双属性弱什么？ | A Water/Ground Pokémon takes **4×** damage from Grass and **0×** from Electric. |

To check the published numbers without installing the app, run `python docs/research/summarize.py`. The basic summary uses only the Python standard library.

## Architecture

![React calls FastAPI. A SQLite database built from a PokéAPI snapshot supports evidence-based answers, team optimization, and image prompts.](docs/media/architecture.en.svg)

**One snapshot, several ways to query it.** A [pinned PokéAPI snapshot](https://github.com/PokeAPI/pokeapi/tree/2bf639e5572812a67d2b94903fdcb9d095f5aeb2/data/v2/csv) covers the default forms of National Pokédex entries 1–1025 across Generations I–IX. The SQLite tables, NetworkX evolution graph, type chart, and search index all share this source. Search covers 1,025 species fact sheets, 1,025 Pokédex descriptions, and 284 ability descriptions.

**Retrieval and calculation.** The six most relevant passages may omit some of the 12 Fire types. The question engine uses SQL to filter by generation and type, traverses the graph for evolution queries, and multiplies two type modifiers for dual-type defenses. An optional language model can explain the evidence. If the model is unavailable, users can still inspect the computed answer and its sources.

**From descriptions to image prompts.** The workshop selects up to three entries for a theme and looks for visual cues such as flames, tails, or shells. Users can compare the original and expanded prompts before sending one to a separate Stable Diffusion 1.5 process. The workshop stores creations separately from Pokédex facts.

<details>
<summary>Data version, scope, and local storage</summary>

- `scripts/build_data.py` writes `data/pokedex.sqlite` and `data/manifest.json`. The manifest records sources, download times, and hashes. When a Chinese description is missing, the app labels the English fallback.
- English Pokédex entries and ability descriptions come from the matching snapshot in `data/raw/<commit>/`. If you deploy only the SQLite database, the app uses the available text in the database for missing English entries.
- The database covers default forms. The graph omits some evolution conditions. Defensive multipliers account for basic types only, excluding moves, abilities, items, weather, and Terastallization.
- The app caches artwork from [PokéAPI/sprites](https://github.com/PokeAPI/sprites) in `data/artwork/`. The artwork follows a moving upstream branch, separate from the pinned CSV snapshot.
- Teams, favorites, and browsing history stay in the current browser. The app handles each question independently and clears the conversation on refresh.

</details>

[Design and version notes](docs/architecture.md) · [Question engine](backend/engine.py) · [Team optimizer](backend/team_optimizer.py) · [Prompt builder](backend/creation_prompts.py)

## Results

### How many answers could we check automatically?

The [240 questions and reference answers](research/rag/questions.jsonl) cover facts, relationships, and rules. Each category contributes 20 development questions and 60 test questions. Three retrieval-augmented generation (RAG) modes answered the same 180 test questions, yielding 540 records in the first run.

![Of 180 questions, R0 passed 50, failed 1, and left 129 unscored. R1 and R2 each passed 173 and failed 7, with none unscored.](docs/media/rag-evaluation.en.svg)

- **R0** generates answers from up to six retrieved passages. The scorer extracted checkable fields from 51 answers, of which 50 passed. The other 129 answers remained unscored.
- **R1** executes full queries and applies the type rules. **R2** also reads lists in batches of up to 64, removes duplicate species IDs, and checks the final count. Both passed **173 of 180** checks and achieved a macro F1 of **0.900** on the 30 list questions. Batch checks gave no additional gain in this run.
- **Only 51 questions** were scorable across all three modes. R0 passed 50 of them, R1 passed 51, and R2 passed 51. None tested rules. The scorer checks fields extracted from prose for R0 and execution results for R1 and R2. These figures cannot establish which mode produces the most accurate answers overall.

The seven questions that failed in both R1 and R2 informed later parser fixes. The chart preserves the original results. Human review of the final answers and claim-by-claim citation checks are still pending.

[Evaluation guide](research/README.md) · [Per-question records](docs/research/rag-execution.csv) · [Scoring code](research/rag/scoring_v2.py)

### Team optimization with a genetic algorithm

The genetic algorithm beat random search on average in all three scenarios at the same evaluation budget. Its mean score exceeded the greedy baseline only in Generation I. The score measures defensive coverage and base stats. It does not predict battle win rates.

| Candidate pool | Genetic algorithm | Random search | Greedy |
|---|---:|---:|---:|
| Exclude Legendary and Mythical Pokémon | 95.151 ± 0.400 | 92.256 ± 0.476 | **95.671** |
| First appeared in Generation I | **93.379 ± 0.203** | 90.880 ± 0.708 | 93.084 |
| Lock Pikachu, Charizard, and Swampert | 93.424 ± 0.278 | 92.603 ± 0.305 | **93.571** |

Genetic and random search each used 20 seeds and evaluated 7,880 teams per run. The table reports means ± sample standard deviations. Greedy search ran once per scenario. See the [team summary](docs/research/team-summary.csv) for evaluation counts.

<details>
<summary>Fitness function, parameters, and reproduction commands</summary>

Each chromosome contains six distinct species IDs. The default pool excludes Legendary and Mythical Pokémon. Users can include them, filter by debut generation, or lock members.

```text
F = 100 × [0.50 C + 0.25 (1 − W) + 0.25 S]
C = number of attacking types resisted or blocked by at least one member / 18
W = max(0, largest number of members weak to any one type − 2) / 4
S = sum of all six members’ base stat totals / (6 × 720)
```

The optimizer evolves 80 teams over 100 generations. It uses three-way tournament selection, keeps two elites, and sets crossover probability to 0.9 and mutation probability per offspring to 0.2. The default seed is 42. A full run counts repeated teams toward the 7,880 evaluations. If only one team is possible, the optimizer simply scores it. A 2× or 4× weakness counts once per member, and the matrix shows the actual multiplier.

`POST /api/team/optimize` accepts `generation`, `include_special`, `locked_ids`, and `seed`. The same data, constraints, and seed reproduce the same result.

Run all three methods and generate comparison plots with the following commands.

```bash
python -m pip install -r requirements-experiments.txt
python scripts/run_team_experiments.py --output results/genetic-team
```

</details>

### Did LoRA or prompt expansion improve image–text similarity?

We trained a LoRA adapter on the Stable Diffusion 1.5 UNet for 1,500 steps using 667 examples. We chose the checkpoint at step 500 based on AI ratings of images from four separate validation prompts. Each of the four conditions used the same 24 requests and three seeds. Of 288 outputs, the safety checker filtered 21, leaving 267 with scores.

| Model | Original prompt | Expanded prompt |
|---|---:|---:|
| SD 1.5 | G0 · 0.3487 | G1 · 0.3436 |
| SD 1.5 + LoRA | G2 · 0.3500 | G3 · 0.3434 |

Only **9 requests** had valid scores for every condition and seed. The table reports mean CLIP cosine similarity for those nine requests. We averaged over seeds within each request before comparing conditions. Each dot below shows a paired mean difference. The lines show 95% bootstrap intervals from 10,000 resamples of the requests.

![Adding LoRA changed mean CLIP similarity by +0.001251 for original prompts and −0.000238 for expanded prompts. All four paired intervals include zero.](docs/media/clip-pairs.en.svg)

**All four intervals include zero.** This experiment found no reliable gain from LoRA or prompt expansion. CLIP measures image–text similarity. It cannot establish whether a creature has the intended type or whether an image looks good. Blinded human ratings are still pending.

[Training and evaluation](pokemon-lora/README.md) · [Per-image scores](docs/research/image-scores.csv) · [Full results and limitations](docs/research/README.md)

<details>
<summary>Recompute Q&amp;A, training, and image metrics offline</summary>

```bash
python docs/research/summarize.py
# Paired intervals require NumPy.
python docs/research/summarize.py --bootstrap
```

The script reads anonymized CSV files without network or model access. Use the separate team experiment script above to rerun the search comparisons.

</details>

## Optional models

### Semantic search

The default retriever uses character-level TF-IDF. To enable local E5 embeddings with FAISS, run these commands in the project’s virtual environment.

```bash
python -m pip install -r requirements-semantic.txt
python scripts/build_embeddings.py --allow-download
```

The second command downloads a pinned revision of `intfloat/multilingual-e5-small`, builds a 384-dimensional index, and records file hashes. If model loading fails, the interface identifies the fallback retriever.

### External chat model

On Windows, copy [config.example.json](config.example.json) to `config.local.json` and set the endpoint, model name, and API key locally. The `start.ps1` launcher gives nonempty file values priority. If you start Uvicorn directly, set the `POKE_LLM_BASE_URL`, `POKE_LLM_MODEL`, and `POKE_LLM_API_KEY` environment variables.

Use HTTPS for remote services. Local loopback endpoints may use HTTP. Keep credentials out of URLs, frontend code, and Git. An external provider receives the question and retrieved passages and may charge for requests. If the service is unavailable or unconfigured, the app still returns local results and evidence.

### Local image generation and LoRA

Image generation uses a separate Python environment and requires CUDA-enabled PyTorch, sufficient GPU memory, and several gigabytes of disk space. Follow the [PyTorch installation guide](https://pytorch.org/get-started/locally/) and review the [model terms](THIRD_PARTY_NOTICES.md) before downloading.

On Windows, run this command from an environment with CUDA-enabled PyTorch.

```powershell
powershell -ExecutionPolicy Bypass -File .\setup-generation.ps1 -BasePython (Get-Command python).Source -DownloadModel -VerifyImage
```

The defaults are `.venv-generation/` and `data/models/sd15/`. See [config.generation.example.json](config.generation.example.json) for custom paths. Setup generates a test image. The UI checks the model files and test result before reporting readiness. Run `python scripts/import_lora.py --help` for import options. You’ll need a deployment bundle for the same base model and its SHA-256 digest. The repository excludes trained weights.

## Development and testing

FastAPI serves the built frontend and API on the same origin. To develop the UI, run `npm run dev` in `frontend/`. Vite proxies `/api` requests to local port 8765. See the [deployment guide](deploy/README.md) for public hosting.

<details>
<summary>Regression tests and repository layout</summary>

Install dependencies and build the database first. Then run these commands from the repository root.

```bash
python -c "from pathlib import Path; Path('.tmp').mkdir(exist_ok=True)"
python -m pytest tests -q --basetemp=.tmp/pytest
cd frontend
npm test
npm run build
```

These tests check functionality and constraints. Use a dedicated `--basetemp` directory because pytest may clear its contents.

| Path | Contents |
|---|---|
| `backend/` | Pokédex queries, retrieval, model adapters, type rules, and team optimization |
| `frontend/src/` | React views, state management, and frontend tests |
| `scripts/` | Data builds, optional model setup, and team experiments |
| `research/rag/` | Questions, independent reference answers, and scoring rules |
| `pokemon-lora/` | Dataset cleaning, review replay, training, checkpoint recovery, blind evaluation, and export |
| `docs/research/` | Anonymized metrics, sample counts, analysis scripts, and limitations |
| `tests/` | Backend, benchmark, and scoring regression tests |
| `deploy/` | Deployment examples and instructions |
| `config*.example.json` | Templates for local configuration |

</details>

## License

The project’s original source code is available under the [MIT License](LICENSE). The [supplementary caption annotations](pokemon-lora/configs/ai-review-delta.json) use [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) separately. Pokémon names and artwork, third-party data, dependencies, and models remain subject to their respective terms. See [third-party notices](THIRD_PARTY_NOTICES.md). This unofficial educational and research project has no affiliation with or endorsement from the rights holders.

The repository includes screenshots and anonymized statistics. It excludes the built database, standalone artwork, training images, model weights, and raw conversations. Remove credentials, personal paths, and user content before filing an issue. See [SECURITY.md](SECURITY.md) for security reports.
