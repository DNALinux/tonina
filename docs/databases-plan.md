# Plan: add and remove biological databases from Settings

**Status:** proposed on 2026-12-31, not started. Three decisions are open (see
[Open decisions](#open-decisions)).

## Goal

A new **Settings → Databases** tab where users add and remove biological
databases. A few small ones come installed. For the others, the user clicks
**Install** and Tonina downloads them in the background.

BLAST is the first tool to use them, then Bakta. No tool in the catalog reads a
shared database today: `biopython_blast` sends the query to NCBI's web service.

## Approach

One installer inside Tonina, driven by a list of databases. The same installer
runs when building the AMI, to include the small set, and later when a user
clicks Install.

| Approach | Good for | Problems |
| --- | --- | --- |
| In the AMI | Small databases that work right after launch | Users pay for the disk even if unused, the data ages with the AMI, and first reads are slower |
| **Installer, on demand** | Almost everything | Users wait for the download, and it depends on the publisher's site |
| One container per database | Small datasets we create ourselves | Every update must be rebuilt and hosted, users download it again, and we become a redistributor (KEGG's copyright, for example) |
| Public EBS snapshots | Very large databases, perhaps later | A stored copy to pay for in each Region, and the user's instance needs AWS permissions to attach disks |

The existing containers still help: the Bakta, CheckM2 and eggNOG images include
their own download commands, which the installer can run.

## Databases

NCBI sizes are from its metadata files on 2026-12-31, in decimal GB. Bakta sizes
are from its image README and Zenodo record. Cost uses $0.08 per GB-month, from AWS's
pricing example.

| When | Database | Type | On disk | Download | Cost per month |
| --- | --- | --- | --- | --- | --- |
| Default | Swiss-Prot (`swissprot`) | protein | 0.37 GB | 0.23 GB | |
| Default | PDB proteins (`pdbaa`) | protein | 0.27 GB | 0.13 GB | |
| Default | 16S (`16S_ribosomal_RNA`) | nucleotide | 0.02 GB | 0.07 GB | |
| Default | 18S (`18S_fungal_sequences`) | nucleotide | < 0.01 GB | 0.07 GB | |
| Default | ITS (`ITS_RefSeq_Fungi`, `ITS_eukaryote_sequences`) | nucleotide | 0.04 GB | 0.15 GB | |
| Default | Taxonomy (`taxdb`), shared by all BLAST databases | | 0.30 GB | 0.07 GB | |
| | **All defaults** | | **1.0 GB** | | **$0.08** |
| On click | RefSeq representative prokaryotes (`ref_prok_rep_genomes`) | nucleotide | 27 GB | 26 GB | $2 |
| On click, part 2 | Bakta light | Bakta | 3.9 GB | 1.3 GB | $0.31 |
| On click, part 2 | Bakta full | Bakta | 84 GB | 32 GB | $7 |
| On click, with a warning | `core_nt` | nucleotide | 312 GB | 267 GB | $25 |
| On click, with a warning | `nr` | protein | 782 GB | 408 GB | $63 |
| On click, with a warning | `nt` | nucleotide | 1,310 GB | 1,123 GB | $105 |

### Findings that shape the design

- **The defaults fit in 1 GB only if taxonomy is shared.** The Swiss-Prot and
  16S archives each contain the same 296 MB of taxonomy files (`taxdb.btd`,
  `taxdb.bti`, `taxonomy4blast.sqlite3`), and the 18S and ITS archive sizes
  suggest the same. A copy per database would take about 2.5 GB. The installer
  should skip those files and keep one taxonomy folder.
- **Sizes grow**, so the list shows approximate ones and the exact size is read
  from NCBI's `<name>-<nucl|prot>-metadata.json` when the user clicks.
- **The three largest need memory as well as disk.** For full speed, NCBI's
  metadata (`bytes-to-cache`) gives 282 GB for `core_nt`, 466 GB for `nr` and
  1,280 GB for `nt`. With less memory each search reads from disk, and may pass
  the default one-hour limit per step. The warning must mention speed and cost.
  For a few sequences, NCBI's web BLAST is the better choice.
- **NCBI's S3 copy is old:** it dates from 2026-10-22, while Swiss-Prot on
  NCBI's own site is from 2026-12-17. NCBI's `update_blastdb.pl` can choose S3 by
  itself on EC2. Download from `https://ftp.ncbi.nlm.nih.gov/blast/db/` directly:
  it supports resuming (HTTP ranges) and has an `.md5` file for each archive.

## Part 1: databases and BLAST

1. **List.** `tool-catalog/databases.yaml`: name, type, source, licence,
   approximate size, default or not, and the warning if any.
2. **Storage.** One folder per release, such as `swissprot/2026-12-17/`, under
   `~/DNALinuxDatabases`, with a setting to use another disk. It is outside the
   workspaces, so `deploy/backup.sh` skips it. What is installed is read from
   these folders, so databases included in an AMI are found even with a new
   SQLite file.
3. **Downloads.** A new `dnalinux-databases` service, following the figure worker.
   - It is separate from the Runtime Service, which runs one step at a time: a
     long download there would block every analysis.
   - Progress is saved in the database. The Docker image downloader keeps its
     state in memory (`apps/catalogs/images.py`) and loses it on restart.
   - It resumes partial files, verifies each checksum, and unpacks and deletes one
     archive at a time.
   - It checks free space first and keeps 10 GB free. Tonina has no such check yet.
   - Files go to a temporary folder on the same disk, renamed once complete, so
     an incomplete database never appears as installed.
   - If NCBI publishes a new release during a download, the parts would not match:
     compare the release date before and after, and start again if it changed.
4. **BLAST tool.** `blastn`, `blastp` and `blastx` from
   `dnalinux/blast2:2.17.0-bin` (amd64 and arm64), pinned by digest, plus a short
   skill that also says when to use web BLAST instead.
   - `run_container` in `services/podman.py` mounts only the workspace. Add
     read-only mounts for the chosen database and the taxonomy, and set `BLASTDB`.
   - No network. A protein database is rejected for `blastn`, and a nucleotide one
     for `blastp` and `blastx`.
   - Check first that BLAST finds the shared taxonomy folder through `BLASTDB`,
     both for species names and for `-taxids`.
5. **Plans and runs.** `plan_builder.py` fixes the release when a plan is proposed
   and checks it again on approval, with a clear message if it was removed.
   `RunStep` gets a field for it, and the run's provenance records it.
6. **Settings tab.** Size, source, licence, release date, progress, cancel, retry
   and free disk space. Installing asks for confirmation with the size and
   approximate monthly cost. Removing is refused while a queued or running
   analysis uses the database.
7. **Assistant.** The BLAST tool's details list the databases and which are
   installed. If a request needs another one, the assistant names it with its size
   and points to Settings → Databases. It never starts a download itself.
8. **Defaults.** `manage.py databases install --defaults`, run when building the
   AMI and on a first `deploy/install.sh`. A default can be removed like any other
   and does not come back on its own.
9. **Tests and docs**, then a check on a real server: install the defaults, run
   each BLAST program, and interrupt a RefSeq download to confirm it resumes.

### Files to change

- New: `tool-catalog/databases.yaml`, `backend/apps/databases/`,
  `frontend/src/components/DatabasesPanel.tsx`, `skills/hermes/blast/SKILL.md`,
  `deploy/systemd/dnalinux-databases.service`, `docs/databases.md`.
- Tool: `tool-catalog/tools.yaml`, `tool-catalog/catalogs.yaml` (every tool and
  skill must be in a catalog; `test_catalogs.py` checks it),
  `apps/runs/adapters.py`, `apps/runs/references.py`.
- Running it: `services/podman.py`, `apps/runs/plan_builder.py`,
  `apps/runs/models.py` with a migration, `apps/runtime_service/services.py`.
- The rest: `apps/agent/mcp_server.py`, `config/settings.py`, `config/urls.py`,
  `frontend/src/pages/SettingsPage.tsx`, `frontend/src/lib/api.ts`,
  `deploy/install.sh`, `.env.example`.

Deploying it needs the migration, `manage.py load_tool_catalog`, the new service,
a frontend build, and a restart of the Hermes gateway so that it loads the new
adapters.

## Part 2: Bakta

Add a Bakta tool, then Bakta light and full. These run the image's own
`bakta_db download`, which picks the version that matches the tool: Bakta stops
if the database's major version is not the one it needs. CheckM2 and eggNOG have
the same requirement.

## Not included

- An **Update** button. For now, updating means Remove, then Install. NCBI offers
  only the current release, so a removed older one cannot be downloaded again.
- CheckM2, eggNOG and KofamScan databases, and EBS snapshots.

## AWS Marketplace

If the AMI is published there, its rules require disclosing external downloads
and forbid asking users for AWS credentials. Public downloads fit that, and
showing each database's source and licence helps with the disclosure.

## Open decisions

1. **Who can install and remove?** Suggested: admins only, because one click can
   fill the disk. Today any user can download Docker images, and only admins can
   remove them.
2. **Which catalogs include BLAST?** Suggested: DNA sequencing and Protein. New
   users start with only Single cell, so they would have to turn one of those on
   before the default databases are useful. Adding BLAST to Single cell too would
   avoid that.
3. **When to deploy?** Suggested: after Part 1 is reviewed, before starting Part 2.
