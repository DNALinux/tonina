# Tonina

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25733735.svg)](https://doi.org/10.5281/zenodo.25733735)
[![License](https://img.shields.io/badge/License-GPL%20v3-orange.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/DNALinux/tonina?label=release&color=2563eb)](https://github.com/DNALinux/tonina/releases/latest)
[![Python](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)

This repository is the home of the **DNALinux workspace application** and the
**Tonina bioinformatics skills**. The application (Django + React) lives at the
repository root; the skills remain under `skills/hermes/` and `skills/openclaw/`.
The plan's `dnalinux/` tree maps to this repository root.

## DNALinux Workspace Application

An AI-powered bioinformatics workspace: researchers manage workspace data, chat
with an assistant that proposes reviewable plans, and run real containerized
tools after approval.

**Status: MVP complete (Phases 0–5).** The workspace has file management,
streaming chat, a server-built/validated plan pipeline, real rootless-Podman
execution with output validation/artifacts/provenance, the DNALinux MCP agent
tools, and production systemd/nginx/install/backup packaging.

- Phase 0 evidence: [`phase0-verification.md`](phase0-verification.md)
- Phase 1 status: [`phase1-status.md`](phase1-status.md)
- Phase 2 status: [`phase2-status.md`](phase2-status.md)
- Phase 3 status: [`phase3-status.md`](phase3-status.md)
- Phase 4 status: [`phase4-status.md`](phase4-status.md)
- Phase 5 status: [`phase5-status.md`](phase5-status.md)
- Plan revision: [`plan-rev9.md`](plan-rev9.md)
- Security review: [`docs/security-review.md`](docs/security-review.md)
- Known limitations: [`docs/known-limitations.md`](docs/known-limitations.md)

### Core guarantees

- A file's identity is a `file_id` (UUID), never its path. Renames preserve the ID.
- Every path is resolved server-side and symlink-safe; workspace-root escapes are
  rejected. Host paths are never returned to the browser.
- External host-side changes are reconciled: a vanished file's row becomes
  `missing`; a new path gets a new ID.
- SQLite runs in WAL mode with IMMEDIATE transactions and a busy timeout.
- Uploads stream to disk and respect a configurable size limit.
- Chat messages are persisted by Django; Hermes session IDs are references.
  Token deltas are streamed but not persisted individually.
- Hermes's built-in toolsets are disabled on the `api_server` platform. Chat
  itself has no execution tools; the DNALinux MCP tool surface arrives in Phase 4.
- Plans are built server-side from an allowlist; images, digests, output paths,
  and slot names never come from the model. Approval re-resolves every input.
- Tool images are pinned to catalog digests and verified before every run.
  Execution failure and output-validation failure are distinct; exit code zero
  alone is never success. A failed/interrupted run is never rerun automatically.
- When a run from a chat ends, the assistant replies there with how it went and
  what each result file is for. Settings → General turns this off per workspace.

### Stack

- Python 3.12+ (verified on 3.14), Django 5.2 LTS, Django REST Framework,
  drf-spectacular, Django Channels + Daphne, httpx, Pydantic, jsonschema, PyYAML
- SQLite (WAL) only — no Redis, Celery, or PostgreSQL
- Rootless **Podman** for tool execution (argv arrays; workspace-only mounts)
- React 19, TypeScript, Vite, Tailwind CSS, TanStack Query, Zustand, Lucide,
  React Markdown with syntax highlighting

### Application layout

```
backend/
  config/            Django settings, URLs, ASGI/WSGI
  apps/accounts/     session login/logout/me + CSRF
  apps/workspaces/   workspace models, settings, lifecycle
  apps/files/        WorkspaceFile identity, uploads, previews, search
  apps/s3/           S3 config, rclone mount manager, settings/status API
  apps/chat/         conversations, messages, ChatService, WebSocket consumer
  apps/agent/        Hermes adapter, MCP server + management command, AgentRun
  apps/inference/    Hermes/Ollama status + global assistant model selection
  apps/tool_catalog/ catalog models + YAML loader
  apps/runs/         plans, plan builder, adapters, runs, artifacts
  apps/runtime_service/ claim/execute/validate/reconcile loop
  apps/events/       EventRecord outbox + runs WebSocket
  apps/system/       health + sanitized diagnostics
  services/          path safety, storage provider, Podman client
  tests/             pytest suite
frontend/            React SPA (Vite)
deploy/              install/backup scripts, systemd units, nginx config
tool-catalog/        tools.yaml (pinned digests + contracts)
docs/                security review + known limitations
phase0-verification.md
phase1-status.md
phase2-status.md
phase3-status.md
plan.md / plan-rev1.md … / plan-rev9.md
skills/              Tonina skills (Hermes and OpenClaw trees)
```

### Quick start (application)

```bash
# 1. Configuration
cp .env.example .env
# edit DJANGO_SECRET_KEY; workspaces go in ~/DNALinuxWorkspaces unless you set
# DNALINUX_WORKSPACE_ROOT
# set HERMES_API_SERVER_KEY to the API_SERVER_KEY from ~/.hermes/.env

# 2. Hermes gateway (if not installed as a service)
hermes gateway run          # or: hermes gateway start

# 3. Backend
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements-dev.txt
cd backend
../.venv/bin/python manage.py migrate       # also loads tool-catalog/tools.yaml
../.venv/bin/python manage.py createsuperuser
../.venv/bin/python manage.py runserver 127.0.0.1:8000
```

```bash
# 4. Runtime Service (third terminal; requires rootless Podman)
cd backend
../.venv/bin/python manage.py run_runtime
# images are pulled on demand and verified against the catalog digests
```

```bash
# 5. Register the DNALinux MCP tool server with Hermes
#    (<repo> is the full path of the folder where you cloned this repository;
#    use the user id and a workspace UUID you created above)
hermes mcp add dnalinux \
  --command <repo>/.venv/bin/python \
  --args <repo>/backend/manage.py run_mcp_server \
         --user-id <user-id> --workspace-id <workspace-uuid>
# then set platform_toolsets.api_server: [dnalinux] in ~/.hermes/config.yaml
# and restart the gateway: hermes gateway restart
```

```bash
# 6. Frontend (second terminal)
cd frontend
npm install
npm run dev
# open http://localhost:5173
```

The SPA talks to Django through the Vite proxy (`/api`, `/health`, `/ws`) so
session cookies, CSRF, and WebSockets stay same-origin in development. Django's
`runserver` uses Daphne because `daphne` is installed, so ASGI/WebSockets work
without a separate server.

The MCP server runs as one configured DNALinux user over stdio and authorizes
every workspace, plan, and run against that user. Hermes should expose only this
server on the API-server platform (`platform_toolsets.api_server: [dnalinux]`);
all built-in tool sets stay disabled. **All skills in `skills/hermes` are
available by default** (`DNALINUX_ENABLED_SKILLS=*`); a comma-separated list can
restrict the prompt/`get_skill`, mirrored in
`skills.platform_disabled.api_server`. Each user can narrow this further with
catalogs (Settings → Catalogs, see `docs/catalogs.md`). See `phase4-status.md` and
`plan-rev7.md`.

### Production deployment

```bash
sudo deploy/install.sh --domain dnalinux.example.org
```

The installer creates the venv, builds the SPA, migrates (loading the catalog),
collects static files, installs systemd units (`dnalinux-web`,
`dnalinux-runtime`, daily maintenance) and the nginx site, and starts the
services. It never overwrites an existing `.env`. See
[`deploy/README.md`](deploy/README.md) for service details, HTTPS/TLS, MCP
registration, backups, and upgrades.

The installer was validated with `--dry-run` and syntax checks here, not
executed end-to-end on a clean host; review it before running. TLS certificates
are operator-supplied.

### Tests (application)

```bash
# Backend (99 tests)
cd backend
../.venv/bin/python -m pytest

# Frontend (15 tests)
cd frontend
npm test
npm run build

# E2E (3 Playwright tests; fake Hermes, disposable DB/workspaces)
cd frontend
npm run e2e
```

### API surface (Phases 1–3)

```
POST /api/v1/auth/login/ | logout/
GET  /api/v1/auth/csrf/ | me/
GET  /api/v1/workspaces/                 POST (create)
GET/PATCH/DELETE /api/v1/workspaces/{id}/
GET/PATCH /api/v1/workspaces/{id}/settings/
GET  /api/v1/workspaces/{id}/files/?path=<dir>
POST /api/v1/workspaces/{id}/files/upload/          multipart: file, path
POST /api/v1/workspaces/{id}/files/mkdir/           {path}
POST /api/v1/workspaces/{id}/files/delete-dir/      {path}
GET  /api/v1/workspaces/{id}/files/search/?q=
GET/PATCH/DELETE /api/v1/workspaces/{id}/files/{file_id}/
GET  /api/v1/workspaces/{id}/files/{file_id}/content/
GET  /api/v1/workspaces/{id}/files/{file_id}/download/
GET  /api/v1/workspaces/{id}/conversations/
POST /api/v1/workspaces/{id}/conversations/          {title?}
GET/PATCH/DELETE /api/v1/workspaces/{id}/conversations/{conversation_id}/
GET  /api/v1/workspaces/{id}/conversations/{conversation_id}/messages/
POST /api/v1/workspaces/{id}/conversations/{conversation_id}/messages/  {content}
POST /api/v1/workspaces/{id}/conversations/{conversation_id}/regenerate/
GET  /api/v1/inference/status/
GET/PUT /api/v1/inference/model/                    # global Hermes model + restart
GET  /api/v1/tools/ | tools/{id}/ | tools/{id}/validate/    # smoke test
GET  /api/v1/plans/ | plans/{id}/ | plans/{id}/approve/ | plans/{id}/reject/
GET  /api/v1/runs/ | runs/{id}/ | runs/{id}/logs/ | runs/{id}/artifacts/ | runs/{id}/cancel/
GET  /api/v1/system/status/
GET/PATCH/DELETE /api/v1/s3/settings/ | POST s3/test/ | GET s3/status/
GET  /health

WS   /ws/chat/{conversation_id}/     # message.send, message.stop, message.regenerate
WS   /ws/runs/{workspace_id}/        # EventRecord replay + live run events/logs
```

OpenAPI schema: `/api/schema/`; Swagger UI: `/api/docs/`.

### Configuration

All settings are environment-driven; see `.env.example`. The repository-root
`.env` is loaded automatically in development. In production, inject the same
variables through the systemd unit's `EnvironmentFile=`.

Workspace storage lives at
`$DNALINUX_WORKSPACE_ROOT/<workspace-directory>/{data,references,results,scripts,runs}`.
Only workspace-relative paths are exposed; canonical paths look like
`/workspace/data/sample_R1.fastq.gz`.

Execution-related variables: `DNALINUX_CATALOG_PATH`, `DNALINUX_PODMAN_BINARY`,
`DNALINUX_RUNTIME_POLL_SECONDS`, `DNALINUX_VALIDATE_IN_CONTAINER`, and
`DNALINUX_LOG_TAIL_BYTES` (see `.env.example`). The Runtime Service needs a
rootless Podman installation and pulls `dnalinux/*` images on demand.

### S3 workspace storage

Set `DNALINUX_S3_ENABLED=true` with a bucket (and optional base prefix, region,
custom endpoint, and access keys) in `.env`, or configure it from
**Settings → S3 Storage**. The same settings can be changed in the UI; UI
overrides live in a mode-0600 host state file under `DNALINUX_S3_STATE_DIR`
(never the database or API responses). If no access keys are configured, the
EC2 instance role is used.

The `dnalinux-s3-mount` service runs `manage.py run_s3_mounts` and mounts each
workspace's prefix at `$DNALINUX_WORKSPACE_ROOT/<workspace>/s3` with
`rclone mount` (FUSE), so the existing Files UI, agent tools, and tool
containers can read/write S3 objects as `/workspace/s3/...`. Deleting a
workspace unmounts `s3/` but keeps objects in the bucket. Requires the `rclone`
and `fuse3` packages and `user_allow_other` in `/etc/fuse.conf` (installed by
`deploy/install.sh`). Workspace-global file search excludes `s3/` to avoid
expensive full-bucket walks.

### Execution model

`POST /api/v1/plans/` builds and validates a plan from the agent allowlist.
Approval creates an `AnalysisRun`; `manage.py run_runtime` claims steps, verifies
the pinned image digest, enforces chained-input validation gates, executes under
rootless Podman, validates outputs, registers artifacts, and writes provenance.
Execution and validation failures are distinguished; interrupted runs are never
rerun automatically. Plan proposals from the assistant arrive through the
DNALinux MCP server in Phase 4; during Phase 3, plans can be submitted through
the API or the Plans page's JSON panel.

### Deliberately deferred (application)

Per the plan: AWS Batch, an integrated terminal, messaging platforms,
biological previews/editing, sample registries, a workflow engine, NCBI
Datasets retrieval, and multi-user roles. All MVP phases (chat, plan approval,
execution, MCP agent tools, production packaging) are implemented. Remaining
scope and accepted risks are in
[`docs/known-limitations.md`](docs/known-limitations.md) and
[`docs/security-review.md`](docs/security-review.md). See plan-rev6.md §2.
The executable catalog (including GEO, Seurat, SRA Toolkit, and via-align) is
documented in [`docs/tool-catalog.md`](docs/tool-catalog.md).

### Phase 5 (production readiness) summary

Systemd units (web/runtime/daily maintenance), an nginx SPA+proxy+WebSocket
config with CSP/security headers, an idempotent `deploy/install.sh`, and
`deploy/backup.sh` are in place. Runtime hardening adds live-container adoption,
host-path redaction, `podman unshare` workspace cleanup, and outbox/log-tail
retention. SPAdes 4.2.0 and Biopython 1.89 are integrated, so all six initial
tools are available and validated. A Playwright suite covers the core UI with a
fake Hermes. See `phase5-status.md`.

### Phase 4 (agent tools) summary

`manage.py run_mcp_server` exposes the twelve DNALinux tools over MCP stdio:
file/catalog inspection, bounded text reads and small text-file writes
(including manifests and marker tables), server-validated plan proposals
linked to the conversation, report-only `start_analysis`, run status/logs/
artifacts, and enabled-skill guidance. Hermes runs with only this MCP toolset on
the API-server platform; all Tonina skills are available by default. See
`phase4-status.md`. A live run verified the agent calling `list_tools`,
proposing a linked FastQC plan, and accurately reporting the executed run's
status and artifacts.

### Phase 3 (execution) summary

The catalog now pins thirteen tools (48 runnable versions): FastQC 0.12.1,
fastp 1.3.3, BWA 0.7.17 index/mem, samtools 1.20 sort/index, SPAdes 4.2.0,
Biopython 1.89 (sequence statistics, format conversion, sequence metrics,
translation, pairwise alignment, distance trees, tree reports, tree comparison,
consensus trees, protein properties, codon usage, PDB/mmCIF structure reports,
ligand and chain contacts, restriction analysis, motifs, Entrez search/fetch, and
BLAST), pyDOCK 0.9.0 (blastermaster receptor preparation, ligand building,
docking, pose scoring, and ZINC22 query), Protein Figure 1.0.0 (structure
rendering and region highlighting), GEO sample download, six Seurat
operations on 10x single-cell
data, single-cell RNA QC with scanpy, SRA Toolkit prefetch/paired/single fasterq-dump, and via-align pairwise
alignment/superposition, folder search, and all-vs-all comparison. Plans are
server-built and re-resolved at approval. The Runtime Service executes with
rootless Podman, validates outputs (including `samtools quickcheck`,
RDS/PNG/CSV/gzip checks, `vdb-validate`, and via-align TSV/PDB checks),
registers artifacts, and records provenance. Scenario 1 (FastQC+fastp),
Scenario 3 (BWA index→mem→samtools sort→index), SPAdes, Biopython, the full
Seurat chain, SRA prefetch/fasterq-dump, GEO→Seurat load/QC, and all four
via-align operations passed real runs on arm64/amd64. See `phase3-status.md`
and [`docs/tool-catalog.md`](docs/tool-catalog.md).

### Phase 2 (web chat) summary

Conversations, messages, AgentRun records, `ChatService`, the WebSocket chat
consumer, stop/regenerate, and read-only inference status are implemented.
Hermes's `api_server` toolset is restricted to no tools in this phase; the
DNALinux MCP surface arrives in Phase 4. See `phase2-status.md`.

### Phase 0 (Hermes) summary

Hermes Agent v1.0.3 (2026.9.24, commit `0d1146454c1f`) is installed and its API
server was verified against the Phase 0 checklist: streaming, session mapping,
built-in and MCP tool calling, `external_dirs` skills, and honest crash recovery.
See `phase0-verification.md` for commands and results.

## Tonina Skills

**Tonina** is a curated collection of bioinformatics tools packaged as reusable **Skills** designed to work with AI agents like [Hermes](https://hermes-agent.nousresearch.com/). These modular, well-documented tools enable genomic analysis and sequence processing through intelligent agent-driven workflows, including sequence quality control, genome assembly, alignment, and annotation.

Tonina is optimized to run on Linux and macOS. It integrates seamlessly with [DNALinux](https://dnalinux.com/), a specialized Linux environment developed by [Toyoko Bio](https://toyoko.io/) to provide a complete bioinformatics stack with agent support.

## Overview

Tonina is part of the [DNALinux](https://dnalinux.com/) ecosystem and serves as a complementary project to [OmicsContainers](https://github.com/DNALinux/OmicsContainers). While OmicsContainers provides containerized versions of bioinformatics software hosted on [Docker Hub](https://hub.docker.com/u/dnalinux), Tonina offers lightweight, self-contained implementations and integrations designed for direct use with AI agents, enabling seamless integration into intelligent analysis pipelines.

### What's a Skill?

A **Skill** in Tonina is a self-contained tool or utility designed to be invoked by AI agents (such as Hermes), documented with:
- A clear description of its purpose and use cases
- CLI reference and usage examples
- Implementation details (Docker-based or native)
- When and how to use it in your workflow
- Structured metadata for agent discovery and execution

Each Skill is located in its own directory within `/skills/` and comes with a `SKILL.md` documentation file that includes machine-readable metadata enabling agents to understand and execute the tool appropriately.

Skills are provided in two platform-specific flavours, each in its own tree:

- `skills/hermes/<skill-name>/SKILL.md` — Hermes format (`metadata.hermes`), with the fuller `When to Use` / `Procedure` / `Pitfalls` / `Verification` structure
- `skills/openclaw/<skill-name>/SKILL.md` — OpenClaw format (`metadata.openclaw`), more concise and action-oriented

The Hermes variant is the reference version; the OpenClaw variant carries the same commands and examples in a shorter form.

Tonina runs wherever Hermes runs, making it ideal for both local development and production environments in Linux/macOS systems and the [DNALinux](https://dnalinux.com/) platform.

## Available Skills

Tonina includes 45 skills for bioinformatics analysis. The links below point at the Hermes
format; the OpenClaw variants live in `skills/openclaw/<skill-name>/SKILL.md` (21 of the 45
are available there — the scRNA-seq and GEO skills are Hermes-only, and Linux-only).

### Sequence Quality & Processing

- **[FastQC](skills/hermes/fastqc/SKILL.md)** — Quality control for raw sequencing data; identifies potential artifacts and systematic errors
- **[Fastp](skills/hermes/fastp/SKILL.md)** — All-in-one FASTQ preprocessor for adapter trimming, filtering, and QC
- **[PEAR](skills/hermes/pear/SKILL.md)** — Merge overlapping paired-end Illumina reads into single assembled sequences
- **[SeqSample](skills/hermes/seqsample/SKILL.md)** — Lightweight Python utility to subsample or generate FASTA/FASTQ sequences for testing and validation

### Sequence Alignment & Mapping

- **[BWA-MEM](skills/hermes/bwamem/SKILL.md)** — Map short reads to reference genomes with high accuracy
- **[Minimap2](skills/hermes/minimap2/SKILL.md)** — Versatile sequence alignment for DNA, mRNA, and long reads against large databases
- **[Samtools](skills/hermes/samtools/SKILL.md)** — Manipulate, convert, sort, index, and query SAM, BAM, and CRAM alignment files

### Genome Assembly

- **[SPAdes](skills/hermes/spades/SKILL.md)** — De novo genome assembler for bacteria, plasmids, single-cell, and metagenomic data

### Variant Discovery & Manipulation

- **[GATK](skills/hermes/gatk/SKILL.md)** — SNP and indel calling for germline and somatic variants in high-throughput sequencing data
- **[BCFtools](skills/hermes/bcftools/SKILL.md)** — Variant calling and VCF/BCF file manipulation

### Sequence Analysis & Primer Design

- **[Primer3](skills/hermes/primer3/SKILL.md)** — Design PCR primers, hybridization probes, and sequencing primers from DNA sequences
- **[Biopython](skills/hermes/biopython/SKILL.md)** — Python toolkit for molecular biology: sequence manipulation, file parsing, BLAST, phylogenetics, and structural bioinformatics

### Clustering, Alignment & Phylogeny

- **[via-align](skills/hermes/via-align/SKILL.md)** — Pairwise protein structure alignment and structural similarity searches across PDB/mmCIF files and databases
- **[Clustal Omega](skills/hermes/clustalo/SKILL.md)** — Multiple sequence alignment for proteins and nucleotides at large scale
- **[MUSCLE](skills/hermes/muscle/SKILL.md)** — Fast and accurate multiple sequence alignment
- **[CVTree](skills/hermes/cvtree/SKILL.md)** — Generate phylogenetic trees from whole-genome sequences using composition vector analysis
- **[Jellyfish](skills/hermes/jellyfish/SKILL.md)** — Fast, memory-efficient counting of k-mers in DNA sequences

### Molecular Docking

- **[pyDOCK](skills/hermes/pydock/SKILL.md)** — Molecular docking and virtual screening with UCSF DOCK 3.8 in Python: receptor grid preparation, ligand building, ZINC22 streaming, and pose scoring

### Structural Visualization

- **[Protein Figures](skills/hermes/protein_figure/SKILL.md)** — Publication-ready 3D protein structure figures with PyMOL-PUB and PyMOL 2.5.0: journal layouts, highlights, RMSD overlays, surfaces, active sites, mutation sites, and protein-protein interfaces

### Scientific Figure Design

- **[BioFigure](skills/hermes/biofigure/SKILL.md)** — Publication-ready biological and multi-omics figures with BioFigure 3.9.4: figure catalog search, ggplot2/ComplexHeatmap rendering, journal layouts, and design/statistical gates

### File Formats & Test Data

- **[biosamples](skills/hermes/biosamples-bioinformatics-file-formats/SKILL.md)** — Reference corpus of 106 bioinformatics file formats: real sample files, format walkthroughs, detection, structural validation, and test-fixture export

### Data Retrieval & Processing

- **[NCBI Datasets](skills/hermes/ncbidatasets/SKILL.md)** — Download genomic data and metadata from NCBI databases
- **[SRA Toolkit](skills/hermes/sra-toolkit/SKILL.md)** — Retrieve, convert, and analyze sequencing data from the NCBI Sequence Read Archive
- **[GEO Sample Download](skills/hermes/geo_download/SKILL.md)** — Download the processed supplementary files of any GEO sample (GSM accession), such as 10x count matrices *(Linux only, Hermes only)*

### Protein & Annotation Databases

All of the skills below run in the `dnalinux/science-api:1.4.0` container, which carries the API clients from the [Google DeepMind science-skills](https://github.com/google-deepmind/science-skills) collection.

- **[UniProt](skills/hermes/uniprot_database/SKILL.md)** — Search and retrieve protein metadata, function, taxonomy and sequences from UniProtKB, UniParc and UniRef
- **[Ontology & Protein Function](skills/hermes/ontology_protein_function/SKILL.md)** — Gene Ontology annotations, protein domains and families, and ontology term lookup via QuickGO, InterPro and EMBL-EBI OLS
- **[Pathway & Network](skills/hermes/pathway_network/SKILL.md)** — Curated pathways from Reactome and protein interaction networks and functional enrichment from STRING
- **[Gene Expression](skills/hermes/gene_expression/SKILL.md)** — Tissue expression, eQTLs and subcellular location from GTEx and the Human Protein Atlas

### Genomic & Structural Databases

- **[Genome Annotation](skills/hermes/genome_annotation/SKILL.md)** — Gene models, transcripts, sequences and variant effects from Ensembl, plus sequences and cross-database links from NCBI E-utilities
- **[Variant Databases](skills/hermes/variant_databases/SKILL.md)** — Allele frequencies and gene constraint from gnomAD, clinical significance from ClinVar, and reference SNP records from dbSNP
- **[Regulatory Elements](skills/hermes/regulatory_elements/SKILL.md)** — Transcription factor binding motifs and sites from JASPAR, UCSC, UniBind and ENCODE SCREEN
- **[Protein Structure](skills/hermes/protein_structure/SKILL.md)** — Experimental structures from PDB, predicted models with confidence metrics from AlphaFold DB, and structural similarity search via Foldseek

### Sequence & Chemical Search

- **[Protein Sequence Search](skills/hermes/protein_sequence_search/SKILL.md)** — Homology search with MMseqs2 and BLAST, and multiple sequence alignment with Clustal Omega
- **[Chemical Database](skills/hermes/chemical_database/SKILL.md)** — Compound identifiers, properties and safety from PubChem, and bioactivity, mechanisms and indications from ChEMBL
- **[Drug & Clinical](skills/hermes/drug_clinical/SKILL.md)** — Adverse events and labels from openFDA, trial records from ClinicalTrials.gov, and target-disease associations from Open Targets
- **[Literature Search](skills/hermes/literature_search/SKILL.md)** — Scholarly literature from PubMed, Europe PMC, arXiv, bioRxiv/medRxiv and OpenAlex

### File Manipulation & Coordinate Operations

- **[Tabix](skills/hermes/tabix/SKILL.md)** — Fast indexing and querying of TAB-delimited genomic position files
- **[bedGraph to bigWig](skills/hermes/bedgraphtobigwig/SKILL.md)** — Convert bedGraph coverage files to binary bigWig format for efficient visualization

### Single-Cell RNA-seq (scanpy)

- **[Single-Cell RNA QC](skills/hermes/single_cell_rna_qc/SKILL.md)** — Quality control of one sample with scanpy: MAD-based outlier filtering, before/after plots, and `.h5ad` output *(Linux only, Hermes only)*

### Single-Cell RNA-seq (Seurat)

A ten-step scRNA-seq workflow, split into six skills that chain through `.rds` objects.
All run in the `dnalinux/scrnaseq_r_workflow` container and are Linux-only. The workflow starts
from the [GEO Sample Download](#data-retrieval--processing) skill above.

- **[Seurat Load + QC](skills/hermes/seurat_load_qc/SKILL.md)** — Load 10x count matrices into Seurat and apply cell-level QC (Actions 1-3)
- **[Seurat Normalize + HVG](skills/hermes/seurat_normalize_hvg/SKILL.md)** — LogNormalize each sample and select highly variable genes with VST (Actions 4-5)
- **[Seurat HVG Report](skills/hermes/seurat_hvg_report/SKILL.md)** — Tabulate and visualize the selected HVGs per condition, with cross-condition comparison
- **[Seurat Integration + RPCA](skills/hermes/seurat_integrate_rpca/SKILL.md)** — Select shared integration features, run per-sample PCA, and perform RPCA anchor integration (Actions 6-7)
- **[Seurat Clustering + t-SNE](skills/hermes/seurat_cluster/SKILL.md)** — Build the latent space and neighbor graph, cluster, and compute t-SNE (Actions 8-9)
- **[Seurat Cell-Type Annotation](skills/hermes/seurat_annotate/SKILL.md)** — Marker-driven cell-type annotation using AddModuleScore (Action 10)

## Relationship to OmicsContainers

[OmicsContainers](https://github.com/DNALinux/OmicsContainers) is a comprehensive, curated collection of Docker containers for bioinformatics tools, maintained as part of the DNALinux project. It provides **containerized implementations** of 70+ bioinformatics tools with consistent, reproducible environments.

**How Tonina relates to OmicsContainers:**

- **OmicsContainers** provides Docker images for a large suite of bioinformatics tools available from Docker Hub (e.g., `dnalinux/spades`, `dnalinux/bwa`, etc.)
- **Tonina** offers a smaller, curated subset of tools with **detailed, practical documentation** and **Skill-based abstraction**
- Many Tonina skills are built on top of OmicsContainers Docker images but add:
  - Step-by-step usage guides with real examples
  - Common parameter configurations and best practices
  - Integration points for multi-step workflows
  - Lightweight native implementations (where appropriate, like SeqSample)

**Finding a tool:**
- If you need a specific bioinformatics tool → Check [OmicsContainers](https://github.com/DNALinux/OmicsContainers) for the containerized version
- If you need practical guidance on how to use a tool → Check Tonina Skills for documentation and workflow examples

## Getting Started with Skills

### Prerequisites

Most Tonina Skills require either:
- **Docker** — for containerized tools (e.g., SPAdes, Fastp)
- **Python 3.7+** — for native Python implementations (e.g., SeqSample)

### Using a Skill

1. Navigate to the skill's directory (pick the platform tree you need):
   ```bash
   cd skills/hermes/<skill-name>/    # or skills/openclaw/<skill-name>/
   ```

2. Read the documentation:
   ```bash
   cat SKILL.md
   ```

3. Follow the usage examples in the skill's `SKILL.md` file

### Example: Quality Check and Subsample

Here's a typical workflow using multiple Tonina Skills:

```bash
# 1. Check quality of raw sequencing data
cd skills/hermes/fastqc
docker run ... dnalinux/fastqc reads.fastq.gz

# 2. Subsample reads for testing (using SeqSample)
cd ../seqsample
python3 main.py -i reads.fastq.gz -u 10000 -o subset.fastq

# 3. Align to reference (using BWA-MEM)
cd ../bwamem
docker run ... dnalinux/bwa-mem2 mem reference.fasta subset.fastq > aligned.sam
```

## Testing Data for Skills

The `TestingData/` directory contains sample data for validation and testing:

- **Reference genomes** — _Deinococcus radiodurans_ genome (FASTA)
- **Sequencing reads** — Short-read Illumina FASTQ files

These are useful for:
- Testing skill implementations
- Learning how to structure input/output
- Validating your bioinformatics pipeline setup

See `TestingData/readme.md` for details.

## Skill Implementation Notes

### Docker-Based Skills

Most Tonina Skills leverage Docker images from [OmicsContainers](https://hub.docker.com/r/dnalinux). When using containerized tools:

- Ensure Docker is installed and running
- Use volume mounts (`-v`) to access files on your host system
- Consult individual skill documentation for container-specific parameters

### Native Python Skills

SeqSample is a native Python implementation with no external dependencies (other than Python 3.7+). This makes it:
- Fast and lightweight
- Easy to integrate into scripts
- Ideal for quick testing and data generation

## How to cite

If you use Tonina, please cite it as:

> Bassi, S., Sutan, J., & González, V. (2026). Tonina: The DNALinux AI Workspace for Bioinformatics (Version v0.9.1) [Computer software]. https://doi.org/10.5281/zenodo.25733735

Citation metadata is also available in [`CITATION.cff`](CITATION.cff).

## License

Tonina is licensed under the [GNU General Public License v3 (GPL-3.0)](LICENSE). See the LICENSE file for details.

The Biopython skills are adapted from [Scientific Agent Skills](https://github.com/K-Dense-AI/scientific-agent-skills), copyright (c) 2025 K-Dense Inc., under the [MIT License](skills/hermes/biopython/LICENSE-K-Dense.txt).

## Contributing

We welcome contributions! To add a new skill or improve existing documentation:

1. Create a new directory under `skills/hermes/` and `skills/openclaw/` with your tool name
2. Add a `SKILL.md` file to each, following the documentation structure of existing skills in that tree
3. Include practical examples and clear use cases
4. Submit a pull request

## Related Resources

- **OmicsContainers** — https://github.com/DNALinux/OmicsContainers
- **DNALinux Docker Hub** — https://hub.docker.com/u/dnalinux
- **DNALinux** — https://dnalinux.com/
- **Toyoko Bio** — https://toyoko.io/
- **BioContainers** — https://github.com/BioContainers/containers

## Support

For issues, questions, or requests:

- **Report a bug or request a feature** — Open an [issue on GitHub](https://github.com/DNALinux/tonina/issues)
- **Contact** — dnalinux@toyoko.io
