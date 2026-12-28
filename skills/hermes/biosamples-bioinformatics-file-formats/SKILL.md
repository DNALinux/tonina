---
name: biosamples-bioinformatics-file-formats
description: Reference corpus of 106 bioinformatics file formats - real sample files, format walkthroughs with gotchas and sources, format detection with confidence, structural validation, and test-fixture export
version: 1.0.1
platforms: [macos, linux]
metadata:
  hermes:
    tags: [bioinformatics, file-formats, sample-files, test-fixtures, format-detection, validation, fasta, fastq, sam, bam, vcf, genbank, pdb, mcp]
    category: bioinformatics
    requires_toolsets: [terminal]
---


## In Tonina

Tonina chat exposes the workspace through DNALinux MCP tools, not a host
terminal. Do not ask the user to run these shell commands or provide host paths.
Use `/workspace/...` paths with `list_files`, `read_text_file`, and
`write_text_file`; use `fetch_url_text` and `download_url` for public URLs; and
use `propose_analysis` when a catalog tool covers the analysis. If the commands
above require tools that are not available in this session, explain the
limitation rather than simulating execution.

# biosamples — Bioinformatics File Formats Reference Corpus

> **Container runtime:** the commands below use `podman`. On a host without Podman (for example Docker Desktop), substitute `docker` in place of `podman` and omit `--userns=keep-id`. The container runs as the unprivileged user `biosamples` (uid 1000), so under rootless Podman keep `--userns=keep-id` so exported files in the mounted directory remain owned by you; on Linux with Docker add `--user $(id -u):$(id -g)` if you hit permission errors. All other flags are identical.

`biosamples` is a reference collection of real files for bioinformatics file formats, packaged as the container `dnalinux/biosamples:2.0.0-src` (multi-arch `linux/amd64` + `linux/arm64`, ~705 MB, offline). It carries **106 format folders and 385 real sample files** (~199 MB) plus the service, MCP server, web app/REST API and a bundled agent skill.

Every format folder has a `README.md` with background, a line-by-line or field-by-field walkthrough, gotchas (`### Things a reader must cope with`), provenance (`Where they come from`), `Reference files`, and `Sources`. Sample files are real files from Py4Bio, Biopython `Tests`, htslib/samtools/bcftools/htsjdk, IGV testdata, ProteoWizard/HUPO-PSI/matchms, RCSB PDB, UCSC hgdownload, Gene Ontology, libSBML, Paxtools, Open Babel, AnnData and 10x Genomics. Index companions (`.bai`, `.csi`, `.tbi`, `.crai`, `.fai`, `.gzi`) sit next to their data.

Inside the image:

| Path | Contents |
|---|---|
| `/srv/biosamples/corpus/<slug>/` | Read-only format folder: sample files + `README.md` |
| `/srv/biosamples/catalog/catalog.json` | Generated catalog (metadata, file list, sizes, SHA256, sources) |
| `/srv/biosamples/app/skill/biosamples/` | Bundled skill: `SKILL.md`, `references/format-index.md`, `references/formats/<slug>.md` |
| `/work` | Writable volume for uploads and exported fixtures |

The image entrypoint is `biosamples`; pass subcommands directly. Use `--entrypoint sh` (or `cat`, `ls`, `grep`, `tar`) to run normal shell tools inside the image.

## When to Use

**Appropriate scenarios:**
- Explain a bioinformatics file format: rules, columns/fields, variants, gotchas, sources
- Find real example files or test fixtures (FASTA/FASTQ, SAM/BAM/CRAM, VCF/BCF, GFF/GTF, BED, PDB/mmCIF, mzML, Newick/NEXUS, GenBank/EMBL/UniProt, SDF/MOL2, and more)
- Identify the format of an unknown file (detection with confidence and evidence)
- Structurally validate a file and see which checks passed or failed
- List which format folders or sample variants exist for a topic

**Not suitable for:**
- Generic CSV/JSON/XML prose questions unrelated to the bioinformatics folders or sample files
- Proving biological or semantic correctness — validation is structural only
- Processing a file with a domain tool → use Biopython, samtools, bcftools, tabix, FastQC, etc.; this skill supplies corpus docs, samples, detection, validation, and fixture export

## Procedure

All commands mount the current host directory at `/work`. Inputs on the host are visible inside the container as `/work/<name>`; exported fixtures land back in your directory. The `--entrypoint` examples need no mount because they read the bundled corpus.

### 1. List and locate formats

```bash
podman run --rm dnalinux/biosamples:2.0.0-src list
podman run --rm dnalinux/biosamples:2.0.0-src list fastq
```

`list` prints `slug`, file count, and title for all 106 folders; `list QUERY` keeps formats whose slug, title, summary, or sample filenames contain every query term (for example `list fastq` also shows `qual`, because the PHRED quality folder is a FASTQ companion).

There is no `search` subcommand in the CLI. For full-text README search, grep the corpus inside the container:

```bash
podman run --rm --entrypoint grep dnalinux/biosamples:2.0.0-src \
  -ril --include=README.md gvcf /srv/biosamples/corpus
```

Or use the REST/MCP `search` endpoints described below.

### 2. Read a format walkthrough

```bash
podman run --rm --entrypoint cat dnalinux/biosamples:2.0.0-src \
  /srv/biosamples/corpus/vcf/README.md
```

The bundled skill carries the same READMEs as markdown references. Read the index first to find a slug, then the per-format file:

```bash
podman run --rm --entrypoint cat dnalinux/biosamples:2.0.0-src \
  /srv/biosamples/app/skill/biosamples/references/format-index.md
podman run --rm --entrypoint cat dnalinux/biosamples:2.0.0-src \
  /srv/biosamples/app/skill/biosamples/references/formats/fastq.md
```

To extract the whole bundled skill tree to your host:

```bash
podman run --rm --entrypoint tar dnalinux/biosamples:2.0.0-src \
  -cf - -C /srv/biosamples/app/skill/biosamples . | tar -xf - -C ./biosamples-skill
```

List the samples in a folder and preview a real record:

```bash
podman run --rm --entrypoint ls dnalinux/biosamples:2.0.0-src /srv/biosamples/corpus/fastq
podman run --rm --entrypoint head dnalinux/biosamples:2.0.0-src -n 4 \
  /srv/biosamples/corpus/fastq/example.fastq
```

When explaining a format, cite the concrete rules from the `The format...` section, mention variants and gotchas from `Things a reader must cope with`, ground examples in real bytes from `read_sample`/`head` rather than guessing, and cite the links under `## Sources`. Do not invent format rules the README does not state.

### 3. Detect the format of an unknown file

Place the file in the current directory and pass its `/work` path:

```bash
podman run --rm --userns=keep-id -v "$(pwd)":/work -w /work \
  dnalinux/biosamples:2.0.0-src detect /work/unknown.dat
```

To detect without mounting, pass base64 content and the original filename:

```bash
podman run --rm dnalinux/biosamples:2.0.0-src \
  detect --base64 "$(base64 < unknown.dat | tr -d '\n')" --filename unknown.dat
```

Example output for `/srv/biosamples/corpus/fastq/example.fastq`:

```json
{
  "filename": "example.fastq",
  "candidates": [
    {
      "slug": "fastq",
      "score": 96,
      "confidence": "high",
      "evidence": [
        "4-line records: @header / sequence / + / quality of equal length",
        "filename extension hints fastq"
      ],
      "title": "FASTQ"
    }
  ],
  "notes": []
}
```

Detection inspects magic bytes, XML roots, text structure, and filename hints, scans up to 200,000 bytes, and transparently decompresses gzip/bzip2 content. Report the top candidate with its `confidence` (`high` ≥ 85, `medium` ≥ 60, `low` < 60) and `evidence`, and mention plausible alternatives when confidence is low. The filename extension is only a weak hint; content evidence matters. If the only result is `txt` with `low` confidence (for example `"plain text, no specific format signature"`), say the content is not distinctive rather than guessing. Use `validate` or a sample comparison to confirm.

### 4. Validate a file's structure

```bash
podman run --rm --userns=keep-id -v "$(pwd)":/work -w /work \
  dnalinux/biosamples:2.0.0-src validate /work/sample.fastq --format fastq
```

Omit `--format` (or pass `--format auto`) to use the top detection candidate; the result then includes `"detected"`. A valid file returns:

```json
{
  "format": "fastq",
  "supported": true,
  "valid": true,
  "errors": [],
  "warnings": [],
  "checks": [
    {"name": "records", "ok": true, "detail": "3 records with matching sequence/quality lengths"}
  ],
  "title": "FASTQ"
}
```

A malformed record reports `"valid": false`, lists the failing check in `errors` (for example `"length: record 1: sequence 4 vs quality 2"`), and exits with status 1. That makes the command usable in a shell condition:

```bash
if podman run --rm -v "$(pwd)":/work dnalinux/biosamples:2.0.0-src \
    validate /work/sample.gff --format gff >/dev/null; then echo valid; fi
```

All 106 formats have structural validators in this image (`supported: true`). If a result ever returns `supported: false` (unknown slug or undetectable content), say there is no structural validator for that format and compare the file with a real sample instead of claiming validity. Quote `errors` with line/field detail, list `warnings` separately (they flag documented quirks of real files), and remember validation is read-only and structural, not a biological-correctness check.

### 5. Export real samples as test fixtures

```bash
podman run --rm --userns=keep-id -v "$(pwd)":/work -w /work \
  dnalinux/biosamples:2.0.0-src fixture fastq --file example.fastq --out /work/fixtures
```

This copies files from the read-only corpus into the mounted host directory and returns JSON with each exported path and SHA256:

```json
{
  "dest_dir": "/work/fixtures",
  "count": 1,
  "exported": [
    {
      "slug": "fastq",
      "path": "example.fastq",
      "exported": "/work/fixtures/fastq/example.fastq",
      "size": 234,
      "sha256": "10bc5b39327a363b0019193c9823bc424a6d5706197688fdbdd45023a1481a0c"
    }
  ],
  "errors": []
}
```

Files land under `<out>/<slug>/<relative path>`. Options:

- Omit `--file` to export every sample in each listed format; pass one or more slugs (`fixture fastq vcf --out /work/fixtures`).
- `--file PATH` is repeatable; when several slugs are given, the same relative path is looked up in each slug and missing paths appear in `errors` (exit status 1 if `errors` is non-empty). Use one slug per `--file` call.
- `--out DIR` defaults to `/work/fixtures`; it must point inside the mounted directory to reach the host.
- `--all` exports all 106 formats (~199 MB, including 49 MB FASTA and 28 MB 10x matrix samples).

On the host, verify a file matches the reported hash (`shasum -a 256` on macOS, `sha256sum` on Linux). Show small excerpts with `read_sample` (MCP) or `head` on the exported file; mention variants that matter (encoding, compression, wrapped lines, index sidecars).

### 6. Run the web app, REST API, and HTTP MCP server (optional)

The default container command serves the web app on port 8000:

```bash
podman run -d --rm --name biosamples -p 127.0.0.1:8000:8000 \
  -v "$(pwd)":/work dnalinux/biosamples:2.0.0-src
curl -s http://127.0.0.1:8000/healthz
# {"status":"ok","stats":{"formats":106,"files":385,"bytes":198738012}}
```

Services:

- **Web app**: `http://localhost:8000` (browse `/formats/<slug>`, previews, detect/validate forms, fixture zip downloads)
- **REST**: `GET /api/formats?q=`, `GET /api/search?q=&limit=`, `GET /api/formats/{slug}`, `GET /api/formats/{slug}/files`, `GET /api/formats/{slug}/preview/{path}?mode=auto|text|hex&max_bytes=`, `POST /api/detect`, `POST /api/validate`, `GET|POST /api/fixtures`, `GET /healthz`
- **MCP (streamable HTTP)**: `http://localhost:8000/mcp/`
- **Single-file download**: `GET /formats/{slug}/files/{path}`

Examples against host files in the mounted directory:

```bash
curl -s 'http://127.0.0.1:8000/api/search?q=gvcf&limit=3'
curl -s http://127.0.0.1:8000/api/formats/fastq
curl -s -F file=@sample.fastq http://127.0.0.1:8000/api/detect
curl -s -F file=@sample.fastq -F format=fastq http://127.0.0.1:8000/api/validate
curl -s -o fixtures.zip 'http://127.0.0.1:8000/api/fixtures?formats=fastq'
podman stop biosamples
```

REST/MCP `detect`/`validate` accept a multipart `file` (up to 10 MB), JSON/form `content_base64`, or a `path` that must resolve inside `/work`. The fixture endpoints return a zip with a `manifest.json` of paths, sizes, and SHA256 hashes.

### 7. Connect an agent over MCP (optional)

Run the MCP server over stdio, for example in a Claude Code / Agent SDK MCP configuration:

```bash
podman run -i --rm -v "$(pwd)":/work dnalinux/biosamples:2.0.0-src mcp
```

```json
{
  "mcpServers": {
    "biosamples": {
      "command": "podman",
      "args": ["run", "-i", "--rm", "-v", "/absolute/path/to/work:/work", "dnalinux/biosamples:2.0.0-src", "mcp"]
    }
  }
}
```

The server exposes 9 tools: `list_formats`, `search_formats`, `get_format`, `list_samples`, `read_sample`, `detect_format`, `validate_file`, `export_fixture`, `export_fixtures`. `get_format(slug)` returns the full README markdown plus parsed `sections` (`format`, `gotchas`, `sources`), `provenance`, `references`, `sources`, and `files`; `read_sample(slug, path, mode="auto", max_bytes=8192)` previews text or hex; `export_fixture(slug, path?, dest_dir="fixtures")` and `export_fixtures(slugs, dest_dir)` copy samples into `/work`. When serving over HTTP, connect to `http://localhost:8000/mcp/` instead.

## Pitfalls

**The entrypoint is `biosamples`.** `podman run ... dnalinux/biosamples:2.0.0-src detect ...` works, but `... sh -c ...`, `cat`, or `ls` are not subcommands. Override the entrypoint: `--entrypoint sh` (or `cat`, `ls`, `grep`, `tar`, `head`). For shell snippets that rely on globs, use `--entrypoint sh -c '...'`.

**Container user is non-root (uid 1000).** Under rootless Podman keep `--userns=keep-id`; on Linux with Docker add `--user $(id -u):$(id -g)` if needed. Make the mounted directory writable by the container user so `fixture` can copy files into it.

**Inputs to detect/validate are capped at 10 MB.** This applies to the CLI, MCP, and REST alike (`InputError: input exceeds 10485760 bytes`). Several real corpus files are larger (49 MB `fasta/TAIR10_cds_20101214_updated`, 32 MB `obo/go-basic.obo`, 28 MB `matrix10x/matrix.mtx`, 27 MB `net/hg38.panTro6.net.gz`), so detect/validate cannot inspect them directly; use the format README, sample comparison, or a smaller variant instead. Fixture export has no such cap and can copy the large files.

**Detection is heuristic, not proof.** It combines magic bytes, XML roots, text structure, filename hints, and gzip/bzip2 decompression of the first 200 KB. Report confidence and evidence honestly; do not treat a `medium`/`low` match as certain, and do not fabricate a format when the result is only plain-text `txt`.

**Validation is structural, not semantic.** `valid: true` means the file satisfies the format's structural checks; it does not prove biological correctness or spec completeness. Warnings flag documented quirks of real files, not failures. With `--format auto`, the detected format is used — pass `--format SLUG` explicitly when detection could be ambiguous.

**Mount `/work` to keep outputs.** Without `-v "$(pwd)":/work`, `fixture` writes inside the ephemeral container and `--rm` deletes it. Output is nested as `<out>/<slug>/<path>`; passing `--out /work/fastq` produces `/work/fastq/fastq/example.fastq`, so prefer `--out /work/fixtures`.

**`fixture` without `--file` exports whole folders.** One slug copies all its samples; `--all` copies the entire ~199 MB corpus. Use `--file` to export just the sample(s) you need. `--file` applies to every slug listed on the command line, so pair it with a single slug.

**Corpus is read-only.** Detection and validation never modify files, and writes belong only in `/work`. Do not try to write into `/srv/biosamples/corpus`.

**No authentication or rate limiting.** The web app/REST/MCP service is meant for local or trusted use. Bind `127.0.0.1` (as shown) or front it with an authenticated reverse proxy before exposing port 8000; uploads are limited to 10 MB and processed in memory.

**`list QUERY` is not full-text search.** It filters fields and filenames by substring. Use REST `/api/search`, MCP `search_formats`, or `grep` inside the container for README text search.

**The image is large and multi-arch.** ~705 MB pull (all corpus files are bundled); everything runs offline afterwards. `latest` currently points to the same release, but pin `2.0.0-src` for reproducible runs.

## Verification

Check the CLI and format list:

```bash
podman run --rm dnalinux/biosamples:2.0.0-src --help
podman run --rm dnalinux/biosamples:2.0.0-src list fastq
```

`--help` lists the subcommands `build-catalog`, `serve`, `mcp`, `detect`, `validate`, `fixture`, `list`. `list fastq` prints:

```text
fastq             11  FASTQ
qual               1  PHRED quality
```

Detect and validate the bundled sample:

```bash
podman run --rm dnalinux/biosamples:2.0.0-src \
  detect /srv/biosamples/corpus/fastq/example.fastq
podman run --rm dnalinux/biosamples:2.0.0-src \
  validate /srv/biosamples/corpus/fastq/example.fastq --format fastq
```

Expected: detection returns `"slug": "fastq"`, `"score": 96`, `"confidence": "high"`, and evidence `"4-line records: @header / sequence / + / quality of equal length"` / `"filename extension hints fastq"`; validation returns `"supported": true`, `"valid": true`, with check `"3 records with matching sequence/quality lengths"`.

Export a fixture and confirm the hash matches:

```bash
podman run --rm --userns=keep-id -v "$(pwd)":/work dnalinux/biosamples:2.0.0-src \
  fixture fastq --file example.fastq --out /work/fixtures
ls -l fixtures/fastq/example.fastq
shasum -a 256 fixtures/fastq/example.fastq   # sha256sum on Linux
```

The JSON reports `"count": 1`, the exported path `/work/fixtures/fastq/example.fastq`, and SHA256 `10bc5b39327a363b0019193c9823bc424a6d5706197688fdbdd45023a1481a0c`; the host hash must match.

Check the MCP toolset and the service:

```bash
podman run --rm dnalinux/biosamples:2.0.0-src mcp --selftest
# {"ok": true, "tools": ["list_formats", "search_formats", "get_format", "list_samples",
#  "read_sample", "detect_format", "validate_file", "export_fixture", "export_fixtures"]}
```

With the server running, `curl -s http://127.0.0.1:8000/healthz` returns `{"status":"ok","stats":{"formats":106,"files":385,"bytes":198738012}}`.

## Key Options

| Command / option | Description |
|---|---|
| `biosamples list [QUERY]` | List 106 format folders (slug, file count, title), optionally filtered |
| `biosamples detect PATH` | Detect format from a file path; JSON candidates with score, confidence, evidence |
| `biosamples detect --base64 B64 --filename NAME` | Detect from base64 content without mounting |
| `biosamples validate PATH [--format SLUG]` | Structural validation (`auto` default uses detected format); exit 1 if invalid |
| `biosamples fixture SLUG... [--file PATH] [--out DIR] [--all]` | Copy real samples into `/work` (default `/work/fixtures`); JSON with SHA256 |
| `biosamples serve [--host HOST] [--port PORT]` | Web app + REST + MCP over HTTP (default `0.0.0.0:8000`) |
| `biosamples mcp` | MCP server over stdio (9 tools) |
| `biosamples mcp --selftest` | Print MCP tool names as JSON |
| `--entrypoint cat/ls/grep/head/tar/sh` | Read or search `/srv/biosamples/corpus/<slug>/README.md` and samples |

Container paths: corpus `/srv/biosamples/corpus/`, catalog `/srv/biosamples/catalog/catalog.json`, bundled skill `/srv/biosamples/app/skill/biosamples/`, work volume `/work`.

## Citation

Bassi, S., & González, V. (2026). biosamples [Data set]. Zenodo. https://doi.org/10.5281/zenodo.25534037

Version: container release `2.0.0-src` (upstream `v2.0.0`, corpus `v2026-12-22`), MIT license; sample files retain the licenses of their original sources.

Upstream repository: https://github.com/DNALinux/biosamples

Container source and build details: https://github.com/DNALinux/OmicsContainers/tree/main/containers/biosamples
