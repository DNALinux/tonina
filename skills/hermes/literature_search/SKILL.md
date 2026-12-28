---
name: literature_search
description: Search and retrieve scientific literature from PubMed, Europe PMC, arXiv, bioRxiv/medRxiv and OpenAlex using the science-api container
version: 1.0.1
platforms: [macos, linux]
metadata:
  hermes:
    tags: [bioinformatics, literature, pubmed, europepmc, arxiv, biorxiv, openalex, citation, api]
    category: bioinformatics
    requires_toolsets: [terminal]
    envVars:
    - name: NCBI_API_KEY
      required: false
      description: NCBI API key. Raises PubMed/Entrez rate limits from 3 to 10 requests per second.
    - name: NCBI_TOOL
      required: false
      description: Tool name identifying the caller to NCBI. Required by NCBI policy alongside an email.
    - name: USER_EMAIL
      required: false
      description: Email identifying the caller to NCBI. Required by NCBI policy for Entrez calls.
    - name: OPENALEX_API_KEY
      required: false
      description: OpenAlex API key for higher rate limits and plan-gated features. Without one, requests share a small daily budget per IP address.
---


## In Tonina

Tonina chat exposes the workspace through DNALinux MCP tools, not a host
terminal. Do not ask the user to run these shell commands or provide host paths.
Use `/workspace/...` paths with `list_files`, `read_text_file`, and
`write_text_file`; use `fetch_url_text` and `download_url` for public URLs; and
use `propose_analysis` when a catalog tool covers the analysis. If the commands
above require tools that are not available in this session, explain the
limitation rather than simulating execution.

# Literature Search

> **Container runtime:** the commands below use `podman`. On a host without Podman (for example Docker Desktop), run the same commands with `docker` in place of `podman` — all flags used here are identical.

Searches five scholarly literature services and returns structured JSON. Covers indexed journal literature (PubMed, Europe PMC) and preprints (arXiv, bioRxiv, medRxiv), plus OpenAlex for citation-graph and bibliographic queries spanning both.

The container `dnalinux/science-api:1.4.0` carries the client script for each service. All of them call public APIs, so the container needs internet access — default container networking is fine, do **not** pass `--network=none`.

## When to Use

- **Finding papers on a topic** — PubMed for biomedical literature, Europe PMC for life-science literature with a wider reach including preprints
- **Finding preprints** — arXiv for physics, mathematics and quantitative biology; bioRxiv and medRxiv for life sciences
- **Getting a paper's details** — abstracts, full text, citation lists, reference lists
- **Bibliometrics** — citation counts, author and institution profiles, concept and topic tags via OpenAlex
- **Tracing a citation trail** — papers citing a given paper, or a paper's own references
- **Mapping related work** — works, authors, sources, topics, funders, publishers via OpenAlex
- **Finding literature linked to data** — PubMed records linked to a BioProject, or to gene/protein identifiers

Do not use this skill for reading a specific paper's full text at length — the fetch commands retrieve raw content for targeted extraction, not for summarization of whole documents.

## Choosing a Service

| Service | Script | Best for |
|---|---|---|
| PubMed | `pubmed_database/scripts/pubmed_api.py` | Biomedical literature; links between papers and genes, proteins, BioProject |
| Europe PMC | `literature_search_europepmc/scripts/europepmc_api.py` | Life-science literature, superset of PubMed; full text, citations, references |
| arXiv | `literature_search_arxiv/scripts/search_arxiv.py` | Preprints in physics, math, quantitative biology, CS |
| bioRxiv/medRxiv | `literature_search_biorxiv/scripts/search_by_dates.py` | Life-science preprints by date range or DOI |
| OpenAlex | `literature_search_openalex/scripts/openalex_cli.py` | Citation graph, bibliometrics, broad metadata across all fields |

Prefer **PubMed** for biomedical topics and **Europe PMC** when you need full text or citation trails — Europe PMC indexes PubMed plus preprints and offers richer retrieval. Use **OpenAlex** for citation counts and entity metadata rather than for literature search.

## Procedure

### 1. PubMed — search and fetch

`pubmed_api.py` takes the output file first, then the function name, then the arguments:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/pubmed_database/scripts/pubmed_api.py \
  /ftmp/search_results.json search_pubmed "BRCA1" --max_results 5
```

The output is a plain JSON array of PMIDs:

```json
["43161670", "43161470", "43161095"]
```

Available functions: `search_pubmed`, `fetch_article_abstracts`, `find_linked_biological_data`, `discover_available_links`, `get_full_text_pmc`, `verify_medical_spelling`, `global_database_discovery`, `match_raw_citations`, `cache_results_history`, `fetch_database_summary`.

Fetch abstracts for specific PMIDs:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/pubmed_database/scripts/pubmed_api.py \
  /ftmp/abstracts.json fetch_article_abstracts "43161670"
```

Some PMIDs have no abstract record and return an empty array.

### 2. Europe PMC — search, full text, citations

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/literature_search_europepmc/scripts/europepmc_api.py \
  search "CRISPR base editing" --max_results 10 --output /ftmp/epmc.json
```

Sort with the Europe PMC syntax, e.g. `--sort "CITED desc"` or `--sort "P_PDATE_D desc"`. Use `--result_type lite` for a lighter record.

Full text by PMCID — the PMCID is positional and `--format` selects plain text or raw XML:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/literature_search_europepmc/scripts/europepmc_api.py \
  get_fulltext PMC8371605 --format text --output /ftmp/fulltext.txt
```

The citation trail needs the source database as well as the article ID — `MED` for PubMed, `PMC` for PubMed Central, `PPR` for preprints:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/literature_search_europepmc/scripts/europepmc_api.py \
  get_citations MED 35113657 --output /ftmp/citations.json

podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/literature_search_europepmc/scripts/europepmc_api.py \
  get_references MED 35113657 --output /ftmp/references.json
```

Both return a `citations` array alongside a `hitCount`.

### 3. arXiv — search and download

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/literature_search_arxiv/scripts/search_arxiv.py \
  --query "au:einstein AND cat:quant-ph" --max_results 5
```

Sort with `--sort_by {relevance,lastUpdatedDate,submittedDate}` and `--sort_order {ascending,descending}`. Search by ID list with `--id_list`.

Download the PDF or the LaTeX source:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/literature_search_arxiv/scripts/download_paper.py \
  --id 2305.10601 --format pdf --output /ftmp/paper.pdf

podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/literature_search_arxiv/scripts/download_paper_source.py \
  --id 2010.11645 --output /ftmp/source.tar.gz
```

### 4. bioRxiv / medRxiv — by date range or DOI

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/literature_search_biorxiv/scripts/search_by_dates.py \
  --server biorxiv --start_date 2026-01-01 --end_date 2026-03-31 \
  --category neuroscience --include_abstracts
```

Filter by author or keywords with `--author` and `--keywords`, and combine with `--match_logic {AND,OR}`.

By DOI:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/literature_search_biorxiv/scripts/search_by_doi.py \
  --doi 10.1101/2025.04.03.646846
```

Use `--server medrxiv` for clinical preprints.

### 5. OpenAlex — entity lookup, filtering, bibliometrics

OpenAlex writes to **stdout**, not to a file, so redirect the output:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/literature_search_openalex/scripts/openalex_cli.py \
  filter works --search "base editing" --filter "is_oa:true" \
  --sort cited_by_count:desc --per-page 25 > works.json
```

Resolve a name to an OpenAlex ID — the entity type comes first:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/literature_search_openalex/scripts/openalex_cli.py \
  resolve works "CRISPR" --per-page 5 > resolved.json
```

Entity types available to `resolve` and `filter`: `works`, `authors`, `sources`, `institutions`, `topics`, `domains`, `fields`, `subfields`, `sdgs`, `countries`, `continents`, `languages`, `keywords`, `publishers`, `funders`, `awards`, `work-types`, `source-types`, `institution-types`, `licenses`.

Fetch one entity by its ID with `get`, and check the current rate limit with `rate-limit`.

## Pitfalls

**PubMed output file comes first.** `pubmed_api.py` is invoked as `<output_file> <function> <args>`, not the usual `<function> <args> --output`. Putting the function name first prints `Error: Unknown function`.

**Some all-caps acronyms return zero hits in PubMed.** `BRISPR` in all caps returns 0 results, while `CRISPR` returns about 73,000 — NCBI reports a `quotedphrasesnotfound` warning for the former and silently returns an empty array. Other acronyms such as `PCR`, `DNA` and `GWAS` are unaffected, so this is specific rather than a general problem with uppercase terms. When a search returns nothing for a term you know exists, retry with different capitalization or a synonym before concluding the literature is absent.

**PubMed and Europe PMC are not interchangeable.** PubMed is MEDLINE plus more; Europe PMC additionally indexes preprints, patents, agricola and more, and its PMIDs and PMCIDs are the same identifiers, but coverage differs. Use Europe PMC when a PubMed search returns nothing relevant.

**Europe PMC PDF download is blocked.** `download_pdf` fetches the rendered PDF through the website, which sits behind a Cloudflare bot challenge. The request fails with `HTTP Error 403` regardless of `POLITE_HTTP_USER_AGENT`, because the challenge needs a real browser. Use `get_fulltext` instead, which goes through the API and works — with `--format text` for plain text or `--format xml` for the raw JATS.

**Some PMCIDs have no retrievable full text.** `get_fulltext` returns `HTTP Error 500` for a PMCID that is not in the open-access subset. If a full-text fetch fails with a 500, check that the article is actually available in full text on Europe PMC.

**Europe PMC citation commands need a source database.** `get_citations` and `get_references` take `<source> <article_id>` — `MED`, `PMC` or `PPR` — not just the article ID.

**arXiv category filters are precise.** `cat:quant-ph` is a category, not a keyword. Use `--query "cat:quant-ph AND ti:\"dark matter\""`.

**bioRxiv date filters need both dates.** `--start_date` and `--end_date` are both required for a date-range search; a DOI lookup needs neither.

**OpenAlex writes to stdout, not to a file.** It has no `--output` flag, so redirect the output. The same is true of `resolve` and `get`.

**OpenAlex without an API key shares a small daily budget per IP.** Set `OPENALEX_API_KEY` for heavy use. The `--api-key` flag overrides the environment variable. Without a key the response carries a `meta.notice` explaining the shared budget — that notice is informational, not an error.

**`download-pdf` on OpenAlex costs money.** It is billed per request, so do not call it speculatively.

**OpenAlex `filter` sorts and `--per-page`.** Maximum is 100 per page; `--per-page` above that is rejected.

**Output files land in the mounted directory.** Use `-v $(pwd):/ftmp -w /ftmp` and absolute `/ftmp/...` paths so the results are written to the host.

**NCBI asks for a tool name and email.** Set `NCBI_TOOL` and `USER_EMAIL`; requests without them are throttled more aggressively and may be rejected.

## Verification

A PubMed search that reached the API returns a JSON array of PMIDs whose length matches `--max_results`:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/pubmed_database/scripts/pubmed_api.py \
  /ftmp/search_results.json search_pubmed "crispr" --max_results 3 \
  && jq 'length' /ftmp/search_results.json
```

An Europe PMC search returns a `hitCount` alongside the results:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/literature_search_europepmc/scripts/europepmc_api.py \
  search "CRISPR" --max_results 5 --output /ftmp/epmc.json \
  && jq '.hitCount' /ftmp/epmc.json
```

An OpenAlex filter returns a `meta` block with a `count`:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/literature_search_openalex/scripts/openalex_cli.py \
  filter works --search "crispr" --per-page 3 > oa.json \
  && jq '.meta.count' oa.json
```

If a search returns zero hits unexpectedly, check that the query reached the API by looking for the metadata fields rather than assuming an empty result set.

## Citation

When the user asks for a citation, provide the appropriate one:

- **PubMed** — NCBI's citing guidance: https://pubmed.ncbi.nlm.nih.gov/disclaimer/
- **Europe PMC** — https://europepmc.org/
- **arXiv** — https://info.arxiv.org/help/api/index.html
- **bioRxiv/medRxiv** — https://api.biorxiv.org/ and https://www.biorxiv.org/content/about-biorxiv
- **OpenAlex** — https://help.openalex.org/

The upstream license and terms-of-use table travels with the image at `/opt/science-skills/SKILL_LICENSES.md`.
