"""Build packages from their sources.

    python tools/build.py [name ...]      every service in services.yaml, or the ones named

For each service: its source files under sources/<name>/ are read, turned into
OpenAPI 3 where they are something else, and cut into one document per
operation. The address and sign-in come from services.yaml, else from the
source. Every document is marked: whether a call asks the user first (`hitl`)
and a short label saying what the operation does (`label`). The result is
written as packages/<name>/<version>/manifest.json and service/service.json.
"""

import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

import yaml

sys.path.insert(0, str(Path(__file__).parent))
from convert import as_openapi, kind_of  # noqa: E402
from cut import Unusable, cut  # noqa: E402
from hitl import mark  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ROOT / "sources"
PACKAGES = ROOT / "packages"
ROOMY = 40_000
GRANTS = (("authorizationCode", "authorization_code"), ("clientCredentials", "client_credentials"))


class Plain(yaml.CSafeLoader):
    """YAML as a spec means it: a value that looks like a date stays the text it was written as."""


Plain.yaml_implicit_resolvers = {
    first: [(tag, pattern) for tag, pattern in resolvers if tag != "tag:yaml.org,2002:timestamp"]
    for first, resolvers in yaml.CSafeLoader.yaml_implicit_resolvers.items()
}


def load(path):
    text = path.read_text()
    return json.loads(text) if text.lstrip().startswith(("{", "[")) else yaml.load(text, Loader=Plain)  # noqa: S506


def server_of(spec):
    """The first server when it is a real address; a template or a relative one is none."""
    servers = spec.get("servers")
    first = servers[0] if isinstance(servers, list) and servers else None
    url = first.get("url") if isinstance(first, dict) else None
    return url.rstrip("/") if isinstance(url, str) and url.startswith("http") and "{" not in url else None


def scheme_of(spec):
    """The security scheme to start with: the first requirement's, else the first declared."""
    declared = (spec.get("components") or {}).get("securitySchemes") or {}
    if not declared:
        return {}
    requirements = spec.get("security")
    first = requirements[0] if isinstance(requirements, list) and requirements else None
    name = next(iter(first)) if isinstance(first, dict) and first else next(iter(declared))
    scheme = declared.get(name) or {}
    if "$ref" in scheme:
        scheme = declared.get(scheme["$ref"].split("/")[-1]) or {}
    return scheme


def auth_of(spec):
    """How the API is called, read from its security scheme; nothing declared means public."""
    scheme = scheme_of(spec)
    kind = scheme.get("type")
    if not scheme:
        return {"type": "public"}
    if kind == "http" and scheme.get("scheme", "").lower() == "bearer":
        return {"type": "key", "place": "header", "name": "Authorization", "prefix": "Bearer"}
    if kind == "http" and scheme.get("scheme", "").lower() == "basic":
        return {"type": "basic"}
    if kind == "apiKey" and scheme.get("in") in ("header", "query"):
        return {"type": "key", "place": scheme["in"], "name": scheme.get("name")}
    if kind == "oauth2":
        flows = scheme.get("flows") or {}
        for flow, grant in GRANTS:
            body = flows.get(flow)
            if isinstance(body, dict) and body.get("tokenUrl"):
                made = {"type": "oauth", "grant": grant, "token_url": body["tokenUrl"]}
                if grant == "authorization_code":
                    made["authorize_url"] = body.get("authorizationUrl")
                    made["scopes"] = sorted(body.get("scopes") or {})
                return made
    return None


def pruned(shape, depth):
    """A request shape kept to `depth` levels; what lies deeper is left as an open object or list."""
    if isinstance(shape, dict):
        return {key: pruned(value, depth - 1) for key, value in shape.items()} if depth > 0 else {}
    if isinstance(shape, list):
        if depth <= 0:
            return [] if any(isinstance(item, (dict, list)) for item in shape) else shape
        kept = []
        for item in (pruned(item, depth - 1) for item in shape):
            if item not in kept:  # variants that prune to the same thing are said once
                kept.append(item)
        return kept
    return shape


def fitted(document):
    """The document with its request shape pruned until the whole fits ROOMY characters.

    A few operations take a body that nests variants many levels deep and runs to megabytes
    once every reference is written out; nobody reads that, and a package has a size limit."""
    if len(document["content"]) <= ROOMY:
        return document
    fitted.count += 1
    content = json.loads(document["content"])
    full = content["api"]
    for depth in range(12, 0, -1):
        content["api"] = {key: pruned(value, depth) if key in ("body", "query") else value for key, value in full.items()}
        text = json.dumps(content, separators=(",", ":"), ensure_ascii=False)
        if len(text) <= ROOMY:
            break
    return {**document, "content": text}


fitted.count = 0


def elsewhere(node, host):
    """Whether a path or operation names servers of its own, none of them on the service's host."""
    servers = node.get("servers") if isinstance(node, dict) else None
    urls = [s.get("url", "") for s in servers if isinstance(s, dict)] if isinstance(servers, list) else []
    return bool(urls) and not any(urlsplit(u).hostname == host for u in urls)


def at_home(spec, host):
    """The spec without the operations that live on another host: a service has one address."""
    paths = {}
    for path, item in (spec.get("paths") or {}).items():
        if not isinstance(item, dict) or elsewhere(item, host):
            continue
        paths[path] = {k: v for k, v in item.items() if not elsewhere(v, host)}
    return {**spec, "paths": paths}


def prefix_of(service_url, source_url):
    """What a source's own base path adds to its operations' paths under the service's address."""
    if not source_url:
        return ""
    base, own = urlsplit(service_url).path.rstrip("/"), urlsplit(source_url).path.rstrip("/")
    return own[len(base):] if own.startswith(base) else own


def build(name, recipe):
    specs = []
    for source in recipe["sources"]:
        path = SOURCES / name / source["file"]
        document = load(path)
        if kind_of(document) == "unknown":
            raise Unusable(f"{path.name} is not an OpenAPI, Swagger or Discovery document")
        specs.append(as_openapi(document))
    url = (recipe.get("url") or server_of(specs[0]) or "").rstrip("/")
    if not url:
        raise Unusable("no real server address; set url in services.yaml")
    auth = recipe.get("auth") or auth_of(specs[0])
    if auth is None:
        raise Unusable("the sign-in could not be read from the source; set auth in services.yaml")
    hosts = [urlsplit(url).hostname, *recipe.get("more_hosts", [])]
    auth = {"allowed_hosts": hosts, "allowed_headers": recipe.get("allowed_headers", []), **auth}
    overrides = recipe.get("hitl") or {}
    documents, seen, loose = [], set(), 0
    for source, spec in zip(recipe["sources"], specs):
        prefix = source["prefix"] if "prefix" in source else prefix_of(url, server_of(spec))
        spec = at_home(spec, urlsplit(url).hostname)
        ids = {
            f"{method.upper()} {prefix}{path}": operation.get("operationId", "")
            for path, item in (spec.get("paths") or {}).items()
            if isinstance(item, dict)
            for method, operation in item.items()
            if isinstance(operation, dict)
        }
        cut_documents = cut(spec)
        loose += cut.loose
        for document in cut_documents:
            method, _, path = document["key"].partition(" ")
            key = f"{method} {prefix}{path}"
            if key in seen or any((prefix + path).startswith(left) for left in recipe.get("drop", [])):
                continue
            seen.add(key)
            document = {**document, "key": key, "searchable": document["searchable"].replace(document["key"], key, 1)}
            if prefix:
                content = json.loads(document["content"])
                content["api"]["path"] = prefix + content["api"]["path"]
                document["content"] = json.dumps(content, separators=(",", ":"), ensure_ascii=False)
            document = fitted(document)
            worded = document
            if recipe.get("words") == "description":
                # the source's summaries are route names; its descriptions say what an operation does
                worded = {**document, "content": json.dumps({**json.loads(document["content"]), "summary": ""})}
            hitl, label = mark(worded, ids.get(key, ""), recipe.get("lean", "write"))
            if key in overrides:
                hitl, label = overrides[key]
            documents.append({**document, "hitl": hitl, "label": label})
    if not documents:
        raise Unusable("no operations")
    version = str(recipe.get("api_version") or (specs[0].get("info") or {}).get("version") or "0")
    config = {"tool": "rest", "url": url, "version": version}
    if recipe.get("timeouts"):
        config["timeouts"] = recipe["timeouts"]
    folder = PACKAGES / name / recipe.get("version", "1.0.0")
    (folder / "service").mkdir(parents=True, exist_ok=True)
    manifest = {
        "name": name,
        "version": recipe.get("version", "1.0.0"),
        "description": recipe["description"],
        "service": "service/service.json",
    }
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    service = {"config": config, "auth": auth, "documents": documents}
    (folder / "service" / "service.json").write_text(json.dumps(service, indent=1, ensure_ascii=False) + "\n")
    asks = sum(1 for d in documents if d["hitl"])
    loose_note, fitted.count = (f"  ({fitted.count} bodies pruned to fit)" if fitted.count else ""), 0
    note = f"  ({loose} refs left open)" if loose else ""
    return f"{len(documents):>5} operations, {asks:>5} ask first, {auth['type']:<6} {url}{note}{loose_note}"


def main():
    recipes = yaml.safe_load((ROOT / "services.yaml").read_text())
    wanted = sys.argv[1:] or list(recipes)
    failed = 0
    for name in wanted:
        try:
            print(f"{name:<22} {build(name, recipes[name])}", flush=True)
        except Exception as error:  # noqa: BLE001 -- one bad source never stops the rest
            failed += 1
            print(f"{name:<22} FAILED: {type(error).__name__}: {str(error)[:150]}", flush=True)
    print(f"\n{len(wanted) - failed} built, {failed} failed")


if __name__ == "__main__":
    main()
