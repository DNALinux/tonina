# Catalogs

A catalog is a named list of skills (guidance for the assistant) and tools
(analyses Tonina can run). Users choose theirs in **Settings → Catalogs**; the
choice applies to all their workspaces from the next message on.

- Several catalogs can be on at once. **Core** (file formats, literature search,
  figures) is always on. Users who never chose have only **Single cell**;
  `default` in `tool-catalog/catalogs.yaml` sets which one.
- With every catalog off, only Core is left: the assistant can search the literature
  and make figures, but has no catalog tools to run.
- Built-in catalogs are defined in `tool-catalog/catalogs.yaml`. Users can copy
  one, or create their own.
- **Export** writes a small JSON file with names only, never code or images.
  **Import** skips, and lists, anything the server does not have.

## What a selection limits

The skill index and auto-loaded skill in the chat prompt, `list_skills`,
`get_skill`, `list_tools`, and new analysis plans. When a request needs something
that is off, the assistant names the catalog to turn on. Existing plans, runs and
results are not affected.

Telegram and other Hermes channels read the skills folder directly and keep every
skill. The two skill calls are limited only when `workspace_id` is sent, as web
chat does. `DNALINUX_ENABLED_SKILLS` still applies to the whole server.

## Adding a skill or tool

Add its name to at least one catalog in `tool-catalog/catalogs.yaml`.
`tests/test_catalogs.py` fails if one is missing or a name does not exist.

## Disk space

Docker images are shared by all users and download on first use, or in advance from a
catalog's "Download Docker images" button. Admins can remove unused images: `dnalinux/*` images
from the tool catalog that no active user's catalogs need and no queued or running
analysis uses. While any active user has Everything, only images of older tool
versions are unused.

Images download and run by the digest in `tool-catalog/tools.yaml`, not by tag, so a tag
that moves on Docker Hub changes nothing here. A rebuilt image is used only after its
digest is updated. `manage.py check_image_digests` lists the tags that have moved.
Removing an image drops only the names Tonina gave it; other tags of yours stay.
