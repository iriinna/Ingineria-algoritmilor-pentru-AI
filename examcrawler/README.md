## Quickstart

```bash
python -m venv .venv && source .venv/bin/activate    
pip install -r requirements.txt
python -m playwright install chromium                
python -m examcrawler list-adapters
python -m examcrawler pipeline --university all
python -m examcrawler validate
```

Before crawling, set a real contact address in `config/settings.yaml`. You can also set it explicitly with `EXAMCRAWLER_HOME`.

### Docker

```bash
docker compose build
docker compose run --rm examcrawler                    # = pipeline --university all
docker compose run --rm examcrawler list-adapters
```

`./data`, `./logs` and `./reports` are mounted into the container. The image includes Chromium
(Playwright), `tesseract-ocr`, `tesseract-ocr-ron` and poppler.

---

## CLI reference

| Command | Description |
|---|---|
| `crawl --university <slug\|a,b\|all> [--year YYYY] [--subject math\|physics\|programming] [--incremental/--no-incremental] [--ignore-robots]` | Discover and download subject and result PDFs. Incremental mode is on by default. |
| `extract [--path DATA_DIR] [--force]` | Extract every raw PDF into `data/extracted/`. PDFs whose sha256 is unchanged are skipped. |
| `build-dataset [--dedupe-threshold 0.85]` | Normalize, split, dedupe, and write `data/dataset/` plus `reports/dedup_report.json`. |
| `pipeline --university <slug\|all> [--ignore-robots] [--dedupe-threshold X]` | Runs `crawl → extract → build-dataset`. |
| `validate` | Re-validates every dataset JSON against `DatasetDocument`. Exits with code 1 if any file is invalid. |
| `sources` | Prints, per university, which sources the last crawl used and which gave nothing (and why). |
| `import-files FILE... --university <slug> [--year YYYY] [--subject S]` | Adds PDFs or .zip archives you downloaded by hand to `data/raw/` (for sources the crawler may not fetch, e.g. robots.txt). Then run `extract` and `build-dataset`. |
| `list-adapters` | Prints each adapter's slug, university, faculty, landing pages and `known_unknowns`. |

Every command writes a JSON-lines log to `logs/<stage>-<UTC timestamp>.log` and merges its
counters into `reports/run_summary.json`.

## Exercise fields

Besides its text, answer and solution, every exercise in `data/dataset/<uni>/<faculty>/<subject>/<year>.json` has:

| Field | Meaning |
|---|---|
| `exam_type` | `admission`, `contest` (UBB Mate-Info), `simulation` or `practice` (problem collections). Guessed from the file name/URL, then the page that links it; otherwise the adapter's `exam_type` default. |
| `faculty`, `year` | Same as the parent file. |
| `page` | Page of `source_file` where the exercise starts. For the split UniBuc papers this is the page in the split PDF. |
| `extraction` | How that page was read: `pymupdf`, `pdfplumber` or `ocr`. |
| `near_dup_group`, `group_size` | Duplicate group and its number of copies, counting dropped ones and those from other years or faculties (1 = unique). |

`data/dataset/members.jsonl` has one line per extracted exercise, dropped copies included, with the same
fields. `representative_id` is the exercise kept in the dataset for it. For dropped copies, `match_type`
(`exact`/`near`) and `similarity` compare them with that exercise; both are null when
`is_representative` is true. Copies in other years or faculties are kept, so they are their own
representatives and are linked only by `near_dup_group`.

## Adapters

| slug | University | Faculty | Notes |
|---|---|---|---|
| `upb` | Politehnica Bucharest | Common admission tests | physics.pub.ro/Admitere/subiecte.html (official archive) and admiterepoli.com/subiecte; mateinfo.ro is a **fallback** used only for (year, subject) pairs the other two lack. admiterepoli's MateInfoUB (UniBuc) sections are ignored. |
| `unibuc` | University of Bucharest | Mathematics and Computer Science (FMI) | Subjects are linked through Google Drive. Single files are converted to direct downloads; folders are logged as unsupported. |
| `upb_acs` | Politehnica Bucharest | Automatic Control and Computers | Also reads the central admitere.pub.ro archive and ignores files of other faculties. |
| `upb_etti` | Politehnica Bucharest | Electronics, Telecommunications and IT | Same central archive as ACS. Shared tests are linked through `near_dup_group`. |
| `ubb` | Babes-Bolyai University | Mathematics and Computer Science | Hungarian and German variants are excluded by pattern. |
| `ase` | Bucharest University of Economic Studies | Cybernetics, Statistics and Economic Informatics | ase.ro/simulare-admitere: CSIE simulations (subject + barem in one PDF, classified as math) and the official math models. English and Law tests are excluded. |
| `utcn` | Technical University of Cluj-Napoca | Automation and Computer Science | The official "Teste grila de matematica 2025" collection is a `direct_pdfs` entry (about 1000 items, incl. the 2018–2024 admission and simulation tests). Study plans are excluded. |
| `uaic` | Alexandru Ioan Cuza University of Iasi | Computer Science (FII) | Subjects are in FII-INFO.ZIP / FII-MATE.zip (2013–2025) and the yearly "Subiecte si bareme" posts, all on cdn-1.info.uaic.ro, whose robots.txt disallows everything: they are reported as blocked. Download them by hand and use `import-files --university uaic`. |

Each adapter's `config/adapters/<slug>.yaml` records its URLs, selectors, exclusions and
`known_unknowns`. Run `python -m examcrawler list-adapters` to print them.

## Adding a new university adapter

1. **Create `config/adapters/<slug>.yaml`.** Copy an existing YAML, then fill in `slug`,
   `university`, `university_slug`, `faculty`, `faculty_slug`, `base_urls`,
   `landing_pages.subjects` and `landing_pages.results`, the `selectors` (`year_regex` must have
   one capture group; `year_links`, `subject_links` and `results_links` control which sub-pages
   are followed), `results_keywords`, `exclude_patterns` (answer keys/`barem`, regulations,
   .docx, other languages), `exam_type` (the default, see above), `requires_js`, and `known_unknowns` (anything you could not verify).
3. **Create `examcrawler/crawler/adapters/<slug>.py`:**
   ```python
   from examcrawler.crawler.base import ConfigDrivenAdapter

   class MyUniAdapter(ConfigDrivenAdapter):
       slug = "<slug>"
   ```
   The registry finds it automatically. If the site needs special handling, override a hook:
   `candidate_pdf_url(href)` to rewrite or filter links, `is_unsupported_link(href)` to report
   links that cannot be crawled, or `fetch_page(url)`. You can also implement the three
   `discover_*` methods directly by subclassing `BaseAdapter`.
4. **Add subject aliases** to `config/subject_map.yaml` if the site uses new names.
6. **Dry run:** `python -m examcrawler crawl --university <slug>`. Then check
   `reports/crawl_failures.json`, `run_summary.json → years_discovered`, and the files in
   `data/raw/`. Record anything surprising in `known_unknowns`.


