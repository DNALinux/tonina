# Authored BioFigure workflows

Tonina has two kinds of figure work:

- **Catalog operations** run fixed, reviewed code from pinned tool images.
- **Authored figures** let the assistant write a BioFigure Design Spec and
  plotting code for one request. This is generated code, so it has a separate
  trust boundary and never enters `tool-catalog/tools.yaml`.

## User flow

1. In chat, select data and ask for a figure. The assistant can search the
   pinned BioFigure reference catalog, profile the data, read allowlisted
   references, and create a draft in app storage. It cannot run the draft.
2. The draft contains `request.yaml`, `design-spec.yaml`, exactly one of
   `render.R` or `render.py`, and optional supporting text files. Inputs are
   attached by `file_id`; the assistant sees their `/ftmp/input/...` paths.
3. Validation runs trusted BioFigure preparation and Design Spec checks. It
   does not execute the entrypoint.
4. Submission seals an immutable revision (every draft file, input hash,
   entrypoint, image digest and resource limit) and queues it immediately. No
   user code-approval step is required.
5. A dedicated worker copies the selected inputs, mounts the sealed code and
   inputs read-only, runs trusted preparation/Design Spec checks again, issues
   a single-use BioFigure render authorization bound to the sealed files, and
   runs the entrypoint in an isolated container with a fresh writable `/ftmp`,
   no workspace mount, no network and resource quotas.
6. On success the worker imports allowlisted output files and publishes the
   PNG/PDF, source, diagnostics and provenance under `results/biofigure/`
   automatically. The **Figures** page and `get_figure_workflow` show the
   render, errors and published paths. No visual-acceptance step is required.

## Trust boundary

The generated code cannot modify the workspace or read unselected files: only
input snapshots are present, the container root is read-only, inputs are
read-only, and only allowlisted regular output files are imported. A changed
input or revision cannot reuse an old render snapshot.

Within its resource quota, generated code can still compute wrong results or
draw a misleading figure. Server/upstream preflight checks are advisory, and
JSON/YAML receipts written by the code are untrusted diagnostics. Rendering and
publication happen automatically after submission without human code review or
visual acceptance; `provenance.json` records this and does not claim
independent scientific verification.

## Configuration

The feature is disabled by default. To enable it, a deployment must pin the
BioFigure image digest to the multi-architecture image it has reviewed:

```dotenv
DNALINUX_FIGURES_ENABLED=true
DNALINUX_FIGURES_IMAGE=dnalinux/biofigure
DNALINUX_FIGURES_TAG=3.9.4-src
DNALINUX_FIGURES_DIGEST=sha256:9305506e5d76dcd7c955ec91999f30f8c8d2cb7d41d5576039b2639168e61349
```

Run `manage.py run_figure_worker` as a separate service
(`deploy/systemd/dnalinux-figures.service`) so figure jobs cannot block
catalog runs. State is stored under `DNALINUX_FIGURES_STATE_DIR`; drafts live in
the database, pending renders in app storage, and rendered artifacts are copied
to the workspace automatically. Draft, input, output and run limits are
configurable through the `DNALINUX_FIGURES_*` settings in `.env.example`.

The assistant's tool surface can author, validate and submit; submission
queues the isolated worker, which renders and publishes without a user
approval step.
