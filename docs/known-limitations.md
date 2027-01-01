# Known limitations and deferred features

This is the MVP scope. Deferred items are deliberate; they are not stubbed or
simulated in the UI.

## Architecture and scale
- **Single user.** One admin-created user; no registration, roles, sharing, or
  multi-user isolation hardening. Every resource carries an owner for a future
  schema.
- **SQLite only, single ASGI process, single Runtime Service.** No Redis,
  Celery, PostgreSQL, or multiple web processes.
- **Runtime execution is sequential** (one step at a time; effective
  concurrency 1). The planned configurable concurrent-run cap (default 2) is not
  implemented; sequential execution is a stricter, simpler limit.
- **Runs outbox delivery uses per-connection replay + polling** over
  `/ws/runs/{workspace_id}/`. The planned single dispatcher is a scaling
  optimization, not yet implemented.
- **No workflow DAG engine.** Ordered plan steps only; no per-step approval.

## Agent and plans
- **MCP server is stdio and single-identity.** It runs as one configured
  DNALinux user; multi-user requires per-user gateways/profiles or an
  authenticated HTTP MCP transport.
- **Plan approval is UI-only.** `propose_analysis` never runs; `start_analysis`
  reports state only.
- **No parameter-edit UI.** Plans can be re-proposed with different parameters;
  the review dialog does not edit them.
- **Plan cards appear after a turn completes** (conversation-scoped refetch); no
  live `plan.proposed` streaming event during a turn.
- **Automatic replies after a run** cover plans that came from a chat. The
  assistant gets the status, commands, checks, the end of each log and a list of
  the result files with what each one is for. It does not get the files: it can
  read text ones, but it cannot open formats such as `.rds`, `.h5ad` or `.bam`,
  and it does not look at plots. FastQC is the only tool whose results are also
  read from its archive.
- **An automatic reply can still misread a result.** The report holds the facts and
  the assistant is told to copy numbers and not to guess causes, but the wording
  is the model's. The run page has the commands, logs and files to check it.
- **An automatic reply uses the assistant model once per run**, and more if it
  reads files. Turn it off per workspace in Settings → General. A reply cut off by
  a restart is tried once more.
- **The automatic reply is told to only read and report.** That is an
  instruction to the assistant, not a restriction on its tools.
- **All Tonina skills are available by default** (`DNALINUX_ENABLED_SKILLS=*`);
  a deployment may restrict them to a subset. Arbitrary skill scripts are never
  executed: catalog adapters use reviewed implementations, and the Seurat
  adapters execute reviewed R scripts vendored under
  `backend/apps/runs/seurat_scripts/`. Skill guidance is not proof that a
  tool/image is installed or healthy.

## Authored figures
- BioFigure-authored figures are a separate, opt-in workflow, not catalog
  entries. The assistant writes code and submission renders and publishes
  automatically without code-approval or visual-acceptance gates. Automated
  preflight or code-written receipts do not establish scientific correctness.
- The isolated figure worker needs a pinned multi-arch image digest and
  rootless Podman. It runs sequentially and keeps rendering state in app
  storage; published artifacts are copied to the workspace and staging cleanup
  follows the deployment retention policy.

- Direct URL downloads are limited to public http(s) destinations without
  embedded credentials and to `DNALINUX_MAX_DOWNLOAD_BYTES` (default 4 GiB).
  Private/internal URLs are intentionally blocked, and downloaded files are
  untrusted data rather than reviewed tool inputs.

## Tools and execution
- **Thirteen tools integrated (43 versions):** FastQC, fastp, SPAdes, BWA
  (index/mem), samtools (sort/index), Biopython, pyDOCK, Protein Figure, GEO
  download, Seurat (six operations), Single-Cell RNA QC (`.h5`/`.h5ad` or 10x
  matrix files), SRA Toolkit (prefetch + paired/single
  fasterq-dump), and via-align (alignment, superposition, folder search,
  all-vs-all). Other skills are not executable until a reviewed adapter and
  catalog entry exist.
- **GEO download lists NCBI at plan time.** The adapter fetches the GSM
  supplementary directory, accepts only safe `.gz` names, and declares those
  exact files as outputs. If NCBI is unreachable, plan creation fails; there is
  no cached listing. Only processed supplementary files are fetched, not raw
  reads or arbitrary GSM metadata.
- **Seurat needs `samples.tsv` and `markers.tsv`.** 10x inputs can come from GEO
  or an upload, but they must be described in `samples.tsv`; annotation needs
  `markers.tsv`. The agent can create these small UTF-8 text files itself with
  the `write_text_file` MCP tool (up to 1 MiB) instead of asking the user to
  upload them. Seurat outputs live under `data/` because the reviewed scripts
  use `/data`. Heavy steps request 12 GB, which may need raising on a larger
  host.
- **SRA Toolkit needs network access and layout selection.** The catalog has
  separate paired and single fasterq-dump operations because run layout cannot
  be inferred from the accession. FASTQ output is uncompressed and can consume
  substantial workspace space.
- **via-align exposes file-based operations only.** Inputs are staged under
  `results/via_align/staging/` because folder search and all-vs-all take a
  folder; each run has one query for search, only the first model is read by
  via-align, pairwise results have no search score, and superposition of
  inputs with multiple protein chains requires explicit `query_chain` and
  `target_chain` selection so a single PDB is written.
  Reusable database commands (`createdb`, database `search`, indexes) are not
  in the catalog yet because directory outputs are not chainable through file
  slots. A miss on a fast folder search is not proof of unrelated structures.
- **S3 storage is one bucket with per-workspace prefixes.** It is mounted at
  `s3/` with `rclone mount` (FUSE) and requires `rclone`, `fuse3`, and
  `user_allow_other` on `/etc/fuse.conf`. FUSE is slower than local disk and
  exposes object-store semantics (no atomic multi-object operations, no
  directory renames; rename may copy+delete). Recursive workspace file search
  skips `s3/`. Deleting a workspace unmounts `s3/` but does not delete bucket
  objects. UI credentials are stored in a mode-0600 host state file, not the
  database; workspace backups exclude `s3/` and do not include that state file.
- **No automatic retry/resume.** Interrupted runs are reported honestly and may
  be re-proposed. A live container that outlives the runtime is adopted and
  finalized when it exits; it is never rerun.
- **Workspace deletion** requires Podman's `unshare` fallback for files written
  by root-image containers under `--userns=keep-id`.
- **No output checksums** (optional in the plan), no resumable uploads, no
  directory-structure upload, no upload cancellation.
- **SPAdes** is validated on a synthetic 20 kb genome; real datasets may need
  more memory/time than the default limits. The catalog exposes parameters;
  resource limits are workspace/run defaults.
- **Biopython** runs a small built-in statistics script, not arbitrary user
  Python.
- **No virus/content scanning** of uploaded files.

## Deployment and operations
- **Installer validated with `--dry-run` and shell syntax, not a clean-host
  end-to-end run.** Review `deploy/install.sh` before executing.
- **TLS is operator-supplied.** nginx ships an HTTP config with a commented TLS
  block; set `DNALINUX_HTTPS=true` after adding certificates.
- **Backups are manual** via `deploy/backup.sh`; no automated off-host backup or
  Litestream. The maintenance timer prunes outbox entries/log tails; it does not
  back up.
- **No login rate limiting/brute-force throttling.**
- **Workspace root/permissions** are relaxed to `0777` during execution for
  root-image tools; use a dedicated service user. Multi-user hardening deferred.
- **E2E uses a fake Hermes server** (Playwright); real Hermes/Podman flows were
  verified manually, not in CI.
- **No CI pipeline** in the repository.

## Frontend
- Frontend bundle is ~767 KB; code-splitting is a polish item.
- Mobile layout is functional but not a primary design target.
- No multi-select in the explorer and no resumable upload progress.
- Frontend primitives are hand-rolled Tailwind components; not the full
  Shadcn/UI set.

## Deferred by plan
AWS Batch/detached execution, integrated terminal, messaging
platforms/notifications, file-format detection/biological previews/editing,
sample metadata registry/paired-read auto-detection, reference-data registry,
NCBI Datasets retrieval, hardware-detection page, automated DB backup, multi-user
roles/sharing, visualization integrations, Hermes cron/memory providers, and
per-workspace model switching (the global assistant-model setting in Settings
changes the single Hermes gateway model for all workspaces).
