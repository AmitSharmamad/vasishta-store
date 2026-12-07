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
      "service": { "auth": "key", "documents": 12 },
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
