<!-- ops-sync:begin — synced from portolan-sdi/portolan-ops. Edit there, not here. -->
# Portolan agent norms

All agents MUST read this document before starting work, with no exceptions, ever. (Claude Code does not read `AGENTS.md` but imports this file via a one-line `CLAUDE.md`.) Most of this content is synced downstream from `portolan-ops`. Put repo-specific instructions in `AGENTS.md`, never in `CLAUDE.md`, which the sync overwrites.

## Ground rules

Before you start work, read [norms/repos.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/repos.md). Also read each norm the task touches: [norms/ci.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/ci.md) for a workflow or CI change, [norms/prose.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/prose.md) for prose you publish, and [norms/docs.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/docs.md) for docs. The [policies](https://github.com/portolan-sdi/portolan-ops/blob/main/policies/) cover contribution, conduct, AI use, and security. Read the policy a task touches. Report a vulnerability as [SECURITY.md](https://github.com/portolan-sdi/portolan-ops/blob/main/policies/SECURITY.md) says.

The [portolan-spec](https://github.com/portolan-sdi/portolan-spec) repo is the absolute ground truth for the Portolan spec. All other tools are downstream of it.

Before documenting any command, flag, or API, verify that it exists.

Use conventional commits always.

All tickets and PRs MUST follow the [templates](https://github.com/portolan-sdi/portolan-ops/blob/main/templates/).

GitHub applies issue forms only in the web UI. With `gh issue create`, write each form field as a `### <field label>` heading, in the form's order. Include each field the selected form requires. When the form has a Priority field, give one of `P0` to `P3` from the [priority rubric](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/repos.md#priority). Pass the form's type label with `--label`, and pass the body with `--body-file`.

## Org-wide facts

The canonical homepage is <https://www.portolan-sdi.org/>.

Community discussion happens in the [Portolan Google Group](https://groups.google.com/g/portolan) and the [Portolan channel](https://cloudnativegeo.slack.com/archives/C0A1JBH9529) in Cloud-Native Geo Slack. Planning happens in [org-level GitHub projects](https://github.com/orgs/portolan-sdi/projects/1).

Files between `ops-sync` markers are synced from [portolan-ops](https://github.com/portolan-sdi/portolan-ops). They are overwritten on every sync run. To change one, edit it in portolan-ops.

One canonical home per fact. If a value like a color, URL, or policy line exists in portolan-ops, link to it rather than copying it.
<!-- ops-sync:end -->

# ESA WorldCover 10 m: git-backed Portolan mirror

The tools and the tracked metadata of a Portolan catalog of ESA WorldCover
(`s3://esa-worldcover`, `eu-central-1`), published to Source Cooperative at
`s3://portolan-mirrors/esa-worldcover` and served at
<https://data.source.coop/portolan-mirrors/esa-worldcover/catalog.json>.
Tracking issue: [portolan-data#104](https://github.com/portolan-sdi/portolan-data/issues/104).
Contact: nissim@radiant.earth.

The tiles (about 248 GB over both releases) are copied byte for byte to
`<collection>/data/` in the bucket, because ESA's bucket sends no CORS headers
and every byte the catalog points at must be readable from a browser. Items
point at the copies; ESA's HTTPS and S3 URLs stay as the asset's `alternate`
entries. `tools/publish_data.py` is the only writer of the copies: it checks
each tile against the state's size and sha256 and the bucket's ETag against
the MD5, and records the MD5 in the state (`md5` per tile). It runs before
`tools/publish.py`, then `tools/publish_state.py` publishes the MD5s. ESA's
manuals and support files are still linked in place.

### Edit the generator, not its output

`tools/build_catalog.py` writes every STAC object, every `README.md` and
`AGENTS.md` under `catalog/` (the root ones from `root_readme()` and
`root_agents()`), and the styles; `tools/make_thumbnail.py` renders the
thumbnails. Nothing under `catalog/` is hand-written: edit the generator.
Per-release facts (citation, accuracy, limitations, doc files) live in
`tools/releases.json`, quoted from ESA's manuals. Item JSON, the macrotile
and block subcatalogs, `items.parquet` and `overview.tif` are git-ignored:
they are built and published, never committed.

### State

`work/state/<collection>.json` holds each release's tile listing and the
sha256 of every tile and doc; it is published at `sync/` in the bucket.
`tools/build_catalog.py --from-published` rebuilds the whole tree from it, so a
fresh clone needs no hashing; it replaces `work/state/` with the published
state. A state's `pending` field lists what a sync still has to rebuild.
Never hand-edit a state file.

### Publishing

CI publishes: `.github/workflows/sync.yml` (weekly, after a change upstream)
and `.github/workflows/publish.yml` (on every push to main, while that
commit is still the tip), both with the org's OIDC role. To publish by hand from
the VM:

```bash
env -u AWS_PROFILE .venv/bin/python tools/publish_data.py --via-proxy --confirm \
  && env -u AWS_PROFILE .venv/bin/python tools/publish.py --via-proxy --confirm \
  && env -u AWS_PROFILE .venv/bin/python tools/publish_state.py --via-proxy --confirm
```

`tools/publish.py` runs `tools/preflight.py` first, uploads only changed files
and never deletes. `tools/publish_state.py` uploads only the states
`releases.json` lists, and refuses one with a pending rebuild. This
repository does not use `portolan push`.

### Validation

`python3 tests/run_all.py` after a build. `tests/test_doc_queries.py` runs the
documented queries (published URLs, or `DOCS_BASE=catalog` before a publish).
Do not run `portolan check` with the data scope: it would read every tile.
