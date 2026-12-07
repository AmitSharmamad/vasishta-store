# vasishta-store

The Vasishta Store's packages: services the agent can search and call, each one
a single `.agent` file the install tool takes as it is.

## Layout

```
catalog.json                      every package at its latest version
packages/
  <name>/                         one folder, one package
    icon.svg                      the package's icon, as the Store shows it
    <version>/                    one folder per version, as 1.0.0
      manifest.json
      service/
        service.json
dist/
  <name>-<version>.agent          the built package: the one file to download
services.yaml                     every package's recipe: sources, address, sign-in
sources/
  <name>/                         what a package is built from, kept as fetched or written
tools/                            fetch, build and pack
services.xlsx                     the list of services and where each one stands
```

### A package

`packages/<name>/` is one package. Its name is lowercase letters, digits, `-`
or `_`, and is the name the service is installed under.

Each version has its own folder, named by the version: digits and dots, as
`1.0.0`. A version that has been published never changes; a fix is a new
version beside it.

### A version

`manifest.json` names the package and its service file:

```json
{
  "name": "example",
  "version": "1.0.0",
  "description": "One line a user reads to decide whether to install it.",
  "service": "service/service.json"
}
```

`service/service.json` is the service itself: `config` (where it lives),
`auth` (how it signs in, and the hosts it may reach) and `documents` (one per
operation: what search finds, what a call is built from, and whether the call
asks the user first).

A document reads:

```json
{
  "key": "DELETE /users/{id}",
  "searchable": "DELETE /users/{id} Delete a user …",
  "content": "{\"summary\":…,\"description\":…,\"api\":{\"method\":…,\"path\":…,\"body\":…}}",
  "hitl": true,
  "label": "deletes a user"
}
```

`hitl` is whether a call asks the user first. `label` says in a few words what
the operation does, which is the reason for the mark: `deletes a user` asks,
`lists users` does not. A call that changes, sends, spends or removes
something asks; a call that only looks something up does not, whatever its
method (a POST that searches is a read; a GET that hands back a secret asks).

### The built file

`dist/<name>-<version>.agent` is a zip of the version's `manifest.json` and
`service/service.json`. The packed manifest carries a `files` map giving each
file's `sha256:<hex>`, and the installer refuses a package whose files do not
match it.

### The catalog

`catalog.json` lists every package once, at its latest version, so the latest
is always the one installed:

```json
{
  "packages": [
    {
      "name": "example",
      "version": "1.0.0",
      "description": "…",
      "icon": "packages/example/icon.svg",
      "service": { "auth": "key", "documents": 12, "asks_first": 5 },
      "app": null,
      "file": "dist/example-1.0.0.agent",
      "bytes": 4137,
      "sha256": "sha256:…"
    }
  ]
}
```

`sha256` and `bytes` are of the `.agent` file, so a download is checked
against the catalog before it is installed, and its files against its own
manifest as it is.

## Building

Python 3 with `pyyaml`. Each step reads only this repository.

```
python tools/fetch.py [name ...]    download the sources services.yaml names
python tools/build.py [name ...]    sources -> packages/<name>/<version>/
python tools/pack.py                packages -> dist/*.agent and catalog.json
python tools/pack.py --check        fail if dist/ or catalog.json are out of date
```

### Sources

A package is built from the vendor's own description of its API, kept under
`sources/<name>/`:

- an OpenAPI 3 file the vendor publishes, used as it is;
- a Swagger 2.0 file or a Google Discovery document, converted on the way in;
- where the vendor publishes no such file, `openapi.json` written here from
  the vendor's API reference. `source.json` beside it lists the pages it was
  written from.

`services.yaml` holds one recipe per package: its `description`, its
`sources` (the file, and the `url` it is fetched from when it is fetched),
and, where the source leaves them out or has them wrong, the `url` the
service lives at and its `auth`. `allowed_headers` are headers a call may
set itself (a version header, a second id). `lean: read` is for an API that
reads by POST throughout.

### Marks and labels

`tools/hitl.py` gives every operation its `hitl` and `label` from the
operation's own words and method. Where that is wrong, or the label is
unclear, the recipe's `hitl` table settles it, operation by operation:

```yaml
hitl:
  "POST /transfer/event/sync": [false, "lists transfer events since a given event"]
```

### Limits

A package carries one fixed https address, one stored secret, and REST
operations. A request body that would run past 40,000 characters once written
out is pruned to its upper levels. The installer takes at most 64 MB
unpacked; `tools/pack.py` refuses a version over that.
