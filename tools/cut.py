"""An OpenAPI 3 document cut into one service document per operation.

Each document is what the installer stores for an operation: `key` (METHOD path),
`searchable` (the words search matches on) and `content` (the summary, the
description and the request shape, as compact JSON). The shapes here are the
ones a spec install produces, so a package and a spec install index alike.
"""

import json
import string

METHODS = ("get", "put", "post", "delete", "patch", "head", "options")
TYPES = frozenset({"string", "number", "integer", "boolean", "null"})
MAX_DEPTH = 400
OPEN = object()


class Unusable(Exception):
    """The document cannot be cut; the message says why."""


def locate(root, reference):
    """The node a local $ref names, by its path into the document."""
    if not reference.startswith("#/"):
        raise Unusable(f"only local $refs are supported, got {reference}")
    node = root
    for raw in reference[2:].split("/"):
        part = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        elif isinstance(node, dict) and part in node:
            node = node[part]
        else:
            raise Unusable(f"unresolvable $ref {reference}")
    return node


class Inliner:
    """Resolves each $ref once and shares the result; a ref re-entered while open is a cycle."""

    def __init__(self, root):
        self.root = root
        self.cache = {}
        self.loose = 0

    def resolve(self, reference):
        if reference in self.cache:
            hit = self.cache[reference]
            return {"type": "object", "$comment": f"cyclic $ref {reference} cut here"} if hit is OPEN else hit
        self.cache[reference] = OPEN
        try:
            found = locate(self.root, reference)
        except Unusable:
            # A ref that leaves the file, or names nothing in it, is left open: the field is still
            # listed, typed `any`. The count is kept so a build can say how many there were.
            self.loose += 1
            found = {}
        self.cache[reference] = self.walk(found, 0)
        return self.cache[reference]

    def walk(self, node, depth):
        if depth > MAX_DEPTH:
            raise Unusable("nesting beyond reason")
        if isinstance(node, dict):
            reference = node.get("$ref")
            if isinstance(reference, str):
                return self.resolve(reference)
            return {key: self.walk(value, depth + 1) for key, value in node.items()}
        return [self.walk(item, depth + 1) for item in node] if isinstance(node, list) else node


def required_key(name, required):
    return name if required else f"{name}?"


def fold(schema):
    """Every allOf branch flattened into one object of properties and required names."""
    found = schema.get("allOf")
    branches = [b for b in found if isinstance(b, dict)] if isinstance(found, list) else []
    if not branches:
        return schema
    properties, required = {}, []
    for branch in branches:
        folded = fold(branch)
        if isinstance(folded.get("properties"), dict):
            properties.update(folded["properties"])
        if isinstance(folded.get("required"), list):
            required.extend(folded["required"])
    rest = {k: v for k, v in schema.items() if k != "allOf"}
    return {**rest, "type": "object", "properties": properties, "required": required}


class Shapes:
    """Schemas as the shape a call needs, each shared schema worked out once."""

    def __init__(self):
        self.seen = {}

    def of(self, schema):
        if not isinstance(schema, dict):
            return "any"
        mark = id(schema)
        if mark in self.seen:
            return self.seen[mark][1]
        shape = self.fresh(schema)
        self.seen[mark] = (schema, shape)  # the schema is kept so its id stays its own
        return shape

    def fresh(self, schema):
        schema = fold(schema)
        variants = schema.get("oneOf") or schema.get("anyOf")
        if isinstance(variants, list):
            return [self.of(v) for v in variants]
        members = schema.get("enum")
        if isinstance(members, list):
            return list(members)
        kind = schema.get("type")
        if kind == "array":
            return [self.of(schema.get("items") or {})]
        properties = schema.get("properties")
        if isinstance(properties, dict) and properties:
            required = schema.get("required") or []
            names = required if isinstance(required, list) else []
            return {required_key(n, n in names): self.of(inner) for n, inner in properties.items()}
        extra = schema.get("additionalProperties")
        if isinstance(extra, dict):
            return {"[key]": self.of(extra)}
        if kind == "object" or extra is True:
            return {}
        return kind if isinstance(kind, str) and kind in TYPES else "any"


def placeholders(path):
    try:
        return [name for _, name, _, _ in string.Formatter().parse(path) if name is not None]
    except ValueError as error:
        raise Unusable(f"malformed path {path}: {error}") from error


def body_schema(operation):
    content = operation.get("requestBody")
    media = content.get("content") if isinstance(content, dict) else None
    if not isinstance(media, dict) or not media:
        return None
    chosen = media.get("application/json") or next(iter(media.values()))
    return chosen.get("schema") if isinstance(chosen, dict) else None


def contract(key, operation, params, shapes):
    """Method, path, and the request shape as JSON types; prose, responses and examples dropped."""
    method, _, path = key.partition(" ")
    named = {p["name"]: p for p in params if isinstance(p, dict) and isinstance(p.get("name"), str)}
    api = {"method": method, "path": path}
    path_params = {
        name: shapes.of(named[name].get("schema")) if name in named else "string" for name in placeholders(path)
    }
    if path_params:
        api["path_params"] = path_params
    query = {
        required_key(name, p.get("required")): shapes.of(p.get("schema"))
        for name, p in named.items()
        if p.get("in") == "query"
    }
    if query:
        api["query"] = query
    schema = body_schema(operation)
    body = shapes.of(schema) if schema is not None else None
    if body is not None and body != "any":
        api["body"] = body
    return api


def words(operation, params, api):
    """What search matches on: the summary, the description, the names a call would use."""
    names = [str(p["name"]) for p in params if isinstance(p, dict) and "name" in p]
    body = api.get("body")
    fields = [name.rstrip("?") for name in body] if isinstance(body, dict) else []
    summary = str(operation.get("summary") or "")
    description = str(operation.get("description") or "")
    return " ".join(part for part in [summary, description, *names, *fields] if part)


def document(key, operation, params, shapes):
    api = contract(key, operation, params, shapes)
    content = {
        "summary": str(operation.get("summary") or ""),
        "description": str(operation.get("description") or ""),
        "api": api,
    }
    return {
        "key": key,
        "searchable": f"{key} {words(operation, params, api)}".strip(),
        "content": json.dumps(content, separators=(",", ":"), ensure_ascii=False, default=str),
    }


def cut(spec):
    """One document per operation, in the spec's order, with every $ref inlined.

    `cut.loose` is afterwards how many $refs could not be followed."""
    inliner = Inliner(spec)
    paths = inliner.walk(spec.get("paths"), 0)
    cut.loose = inliner.loose
    if not isinstance(paths, dict) or not paths:
        raise Unusable("the spec has no paths; nothing to call")
    shapes = Shapes()
    documents = []
    for path, item in paths.items():
        if not isinstance(item, dict) or not str(path).startswith("/"):
            continue
        item_params = item.get("parameters") or []
        for method in METHODS:
            operation = item.get(method)
            if isinstance(operation, dict):
                params = [*item_params, *(operation.get("parameters") or [])]
                documents.append(document(f"{method.upper()} {path}", operation, params, shapes))
    return documents
