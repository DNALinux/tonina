---
name: drug_clinical
description: Query drug and clinical data from openFDA, ClinicalTrials.gov and Open Targets using the science-api container, for adverse events, labels, trials and target-disease associations
version: 1.0.1
platforms: [macos, linux]
metadata:
  hermes:
    tags: [bioinformatics, drug, clinical-trials, pharmacovigilance, openfda, opentargets, targets, api]
    category: bioinformatics
    requires_toolsets: [terminal]
    envVars:
    - name: FDA_API_KEY
      required: false
      description: openFDA API key. Raises the rate limit above the default 240 requests per minute and 1000 per day per IP address.
---


## In Tonina

Tonina chat exposes the workspace through DNALinux MCP tools, not a host
terminal. Do not ask the user to run these shell commands or provide host paths.
Use `/workspace/...` paths with `list_files`, `read_text_file`, and
`write_text_file`; use `fetch_url_text` and `download_url` for public URLs; and
use `propose_analysis` when a catalog tool covers the analysis. If the commands
above require tools that are not available in this session, explain the
limitation rather than simulating execution.

# Drug and Clinical Data

> **Container runtime:** the commands below use `podman`. On a host without Podman (for example Docker Desktop), run the same commands with `docker` in place of `podman` — all flags used here are identical.

Three sources covering the drug pipeline:

- **openFDA** — regulatory data: adverse event reports, drug labels, device approvals, food and tobacco enforcement
- **ClinicalTrials.gov** — the trial registry: study status, design, eligibility and results
- **Open Targets** — target-disease associations from genetic evidence, and drugs in development for a disease

The container `dnalinux/science-api:1.4.0` carries a client for each. All three call public APIs, so the container needs internet access.

## When to Use

- **Has this drug caused adverse events?** — openFDA, for FAERS reports
- **What does this drug's label say?** — openFDA, for approved indications, warnings and dosing
- **Is this trial running?** — ClinicalTrials.gov, for status, phase and sponsor
- **Who can enroll?** — ClinicalTrials.gov, for eligibility criteria
- **What targets are implicated in this disease?** — Open Targets, for genetic evidence
- **Which drugs are in development for this disease?** — Open Targets, filtered by clinical stage

Do not use this skill for compound properties or bioactivity — the `chemical_database` skill covers those.

## Choosing a Source

| Question | Use |
|---|---|
| Adverse events, labels, approvals, recalls | openFDA |
| Trial status, design, eligibility | ClinicalTrials.gov |
| Target-disease associations, drugs in development | Open Targets |

## Procedure

### 1. openFDA — search

`--category` selects the data type and `--endpoint` the specific endpoint within it:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/openfda_database/scripts/openfda_query.py \
  search --category drug --endpoint event \
  --search 'patient.drug.medicinalproduct:aspirin' --limit 10 \
  --output /ftmp/events.json
```

Categories: `drug`, `device`, `food`, `cosmetic`, `tobacco`, `animalandveterinary`, `other`, `transparency`. Endpoints within `drug` include `event`, `label`, `ndc`, `enforcement` and `sfDA`; within `device`, `510k`, `pma`, `recall` and more.

The response holds `results` alongside a `meta` block with the total match count.

### 2. openFDA — count and download

Count unique values of a field:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/openfda_database/scripts/openfda_query.py \
  count --category drug --endpoint event \
  --search 'patient.drug.medicinalproduct:aspirin' \
  --count_field patient.reaction.reactionmeddrapt.exact \
  --output /ftmp/reactions.json
```

Download every page of a result set:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/openfda_database/scripts/openfda_query.py \
  download --category drug --endpoint event \
  --search 'patient.drug.medicinalproduct:aspirin' --limit 100 --all_results \
  --output /ftmp/all_events.json
```

Use `--max_pages` to cap the download instead of `--all_results`.

### 3. ClinicalTrials.gov — search

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/clinical_trials_database/scripts/clinical_trials_api.py \
  search --condition "asthma" --limit 20 --output /ftmp/trials.json
```

Filter by `--intervention`, `--term`, `--title`, `--location`, `--id` (NCT number), `--status`, `--phase`, `--age-group`, `--study-type`, `--sponsor`, and `--has-results`. Narrow further with `--advanced` for raw query parameters, and select fields with `--fields`. Add `--count-total` for the total match count.

The response holds `studies` and a `nextPageToken` for pagination.

### 4. ClinicalTrials.gov — a single study

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/clinical_trials_database/scripts/clinical_trials_api.py \
  get-study NCT04886804 --output /ftmp/study.json
```

The record nests under `protocolSection`. For eligibility criteria alone, use `get-eligibility`.

### 5. Open Targets — disease to targets and drugs

**`--output` is a global option and must come before the subcommand.** Putting it after fails with *"the following arguments are required: --output"*.

Search for a disease to get its EFO or MONDO identifier:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/opentargets_database/scripts/query_opentargets.py \
  --output /ftmp/disease.json search-disease "asthma"
```

Then the associated targets, scored by genetic evidence:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/opentargets_database/scripts/query_opentargets.py \
  --output /ftmp/targets.json get-associated-targets MONDO_0005005
```

And drugs in development for that disease:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/opentargets_database/scripts/query_opentargets.py \
  --output /ftmp/drugs.json get-disease-drugs MONDO_0006823 --min-stage PHASE_2
```

`--min-stage` accepts `PHASE_0`, `PHASE_1`, `PHASE_2`, `PHASE_3` and `APPROVAL`.

Other subcommands: `get-gwas-studies`, `get-qtl-credible-sets`, `get-l2g`, `get-target-druggability`, `get-associated-diseases`, `get-study-credible-sets`, `get-credible-sets-near-target`, `custom-query`.

## Pitfalls

**Open Targets puts `--output` before the subcommand.** `query_opentargets.py --output FILE get-associated-targets ID` is correct; the other order fails. The other two tools take `--output` after their subcommand, so the placement is not consistent across the skill.

**openFDA needs both a category and an endpoint.** `--category drug` alone is not enough; add `--endpoint event` or `--endpoint label`.

**openFDA search syntax is field-based.** `patient.drug.medicinalproduct:aspirin` rather than a bare word. A plain term matches nothing or matches the wrong thing.

**openFDA rate limits without a key.** 240 requests per minute and 1000 per day per IP address. Set `FDA_API_KEY` for higher limits; the `--api-key` flag overrides the environment variable.

**`--limit` is per request, not the total.** `download` with `--all_results` is what fetches everything; `--limit` caps a single page (maximum 1000).

**ClinicalTrials.gov pagination uses a token.** Follow `nextPageToken` rather than incrementing an offset — there is no offset.

**Trials are registered, not completed.** A study in the registry is not a positive result. Check `--status` and whether results are posted before drawing conclusions about efficacy.

**Open Targets disease IDs are EFO or MONDO.** `search-disease` gives you the identifier to use with the other subcommands; pass that identifier rather than a disease name.

**`--min-stage` filters upward.** `PHASE_2` includes phase 2 and later, so the result is a superset of phase 2 alone.

## Verification

An openFDA search returns a `meta` block carrying the total number of matching records:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/openfda_database/scripts/openfda_query.py \
  search --category drug --endpoint event \
  --search 'patient.drug.medicinalproduct:aspirin' --limit 3 \
  --output /ftmp/events.json \
  && jq '.meta.results.total' /ftmp/events.json
```

A ClinicalTrials.gov search returns a `studies` array:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/clinical_trials_database/scripts/clinical_trials_api.py \
  search --condition "asthma" --limit 3 --output /ftmp/trials.json \
  && jq '.studies | length' /ftmp/trials.json
```

An Open Targets query returns a `disease` block carrying the resolved identifier:

```bash
podman run --rm -v $(pwd):/ftmp -w /ftmp dnalinux/science-api:1.4.0 \
  python /skills/opentargets_database/scripts/query_opentargets.py \
  --output /ftmp/targets.json get-associated-targets MONDO_0005005 \
  && jq '.disease.id' /ftmp/targets.json
```

## Citation

- **openFDA** — https://open.fda.gov/apis/ and https://open.fda.gov/license
- **ClinicalTrials.gov** — https://clinicaltrials.gov/
- **Open Targets** — https://platform-docs.opentargets.org/licence

The upstream license and terms-of-use table travels with the image at `/opt/science-skills/SKILL_LICENSES.md`.
