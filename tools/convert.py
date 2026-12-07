"""Vendor files that are not OpenAPI 3, turned into it: Swagger 2.0 and Google Discovery.

Only what a service needs is carried over: the server, the sign-in, and each
operation's words, parameters and request body. Responses are dropped.
"""

import re

SIMPLE = ("type", "format", "enum", "items", "default", "minimum", "maximum", "pattern", "description")
FLOWS = {"accessCode": "authorizationCode", "application": "clientCredentials"}


def kind_of(document):
    if not isinstance(document, dict):
        return "unknown"
    if document.get("kind") == "discovery#restDescription":
        return "discovery"
    if "openapi" in document:
        return "openapi"
    if "swagger" in document:
        return "swagger"
    return "unknown"


# Swagger 2.0 ---------------------------------------------------------------


def swagger_params(params):
    """A Swagger parameter list as OpenAPI 3 parameters plus the request body it implies."""
    kept, body, form, required = [], None, {}, []
    for p in params or []:
        if not isinstance(p, dict):
            continue
        if "$ref" in p:
            kept.append(p)
        elif p.get("in") == "body":
            body = p.get("schema") or {}
        elif p.get("in") == "formData":
            form[p.get("name")] = {k: p[k] for k in SIMPLE if k in p}
            if p.get("required"):
                required.append(p.get("name"))
        else:
            fresh = {k: p[k] for k in ("name", "in", "required", "description") if k in p}
            fresh["schema"] = {k: p[k] for k in SIMPLE if k in p and k != "description"}
            kept.append(fresh)
    if body is None and form:
        body = {"type": "object", "properties": form, "required": required}
    return kept, body


def swagger_scheme(scheme):
    kind = scheme.get("type")
    if kind == "basic":
        return {"type": "http", "scheme": "basic"}
    if kind == "oauth2":
        flow = FLOWS.get(scheme.get("flow"))
        if flow is None:
            return {"type": "oauth2", "flows": {}}
        body = {k: scheme[k] for k in ("authorizationUrl", "tokenUrl", "scopes") if k in scheme}
        return {"type": "oauth2", "flows": {flow: body}}
    return scheme


def from_swagger(document):
    """The same API as OpenAPI 3.1. `#/definitions/...` refs stay as they are: they are local."""
    host = document.get("host")
    scheme = "https" if "https" in (document.get("schemes") or ["https"]) else "http"
    servers = [{"url": f"{scheme}://{host}{(document.get('basePath') or '').rstrip('/')}"}] if host else []
    resolved = {name: p for name, p in (document.get("parameters") or {}).items()}
    paths = {}
    for path, item in (document.get("paths") or {}).items():
        if not isinstance(item, dict):
            continue
        shared = [resolved.get(p["$ref"].split("/")[-1], p) if isinstance(p, dict) and "$ref" in p else p for p in item.get("parameters") or []]
        fresh_item = {}
        shared_kept, shared_body = swagger_params(shared)
        if shared_kept:
            fresh_item["parameters"] = shared_kept
        for method, operation in item.items():
            if method == "parameters" or not isinstance(operation, dict):
                continue
            own = [resolved.get(p["$ref"].split("/")[-1], p) if isinstance(p, dict) and "$ref" in p else p for p in operation.get("parameters") or []]
            kept, body = swagger_params(own)
            fresh = {k: v for k, v in operation.items() if k not in ("parameters", "responses", "consumes", "produces")}
            fresh["parameters"] = kept
            body = body if body is not None else shared_body
            if body is not None:
                fresh["requestBody"] = {"content": {"application/json": {"schema": body}}}
            fresh_item[method] = fresh
        paths[path] = fresh_item
    schemes = {name: swagger_scheme(s) for name, s in (document.get("securityDefinitions") or {}).items() if isinstance(s, dict)}
    return {
        "openapi": "3.1.0",
        "info": document.get("info") or {},
        "servers": servers,
        "security": document.get("security") or [],
        "paths": paths,
        "definitions": document.get("definitions") or {},
        "components": {"securitySchemes": schemes},
    }


# Google Discovery ----------------------------------------------------------


def discovery_schema(node):
    """A Discovery schema as JSON Schema: bare `$ref` names become local refs, `any` becomes open."""
    if isinstance(node, list):
        return [discovery_schema(item) for item in node]
    if not isinstance(node, dict):
        return node
    fresh = {}
    for key, value in node.items():
        if key == "$ref" and isinstance(value, str):
            fresh["$ref"] = f"#/components/schemas/{value}"
        elif key == "type" and value == "any":
            continue
        elif key in ("id", "annotations", "enumDescriptions", "enumDeprecated"):
            continue
        else:
            fresh[key] = discovery_schema(value)
    return fresh


def first_sentence(text):
    text = " ".join(str(text or "").split())
    return re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0][:160]


def discovery_methods(node):
    for method in (node.get("methods") or {}).values():
        yield method
    for resource in (node.get("resources") or {}).values():
        yield from discovery_methods(resource)


def from_discovery(document):
    """The same API as OpenAPI 3.1: one operation per method, schemas under components."""
    base = "/" + str(document.get("servicePath") or "").strip("/")
    paths = {}
    for method in discovery_methods(document):
        raw = method.get("flatPath") or method.get("path") or ""
        path = (base.rstrip("/") + "/" + re.sub(r"\{\+([^}]+)\}", r"{\1}", raw).lstrip("/")).replace("//", "/")
        params = []
        for name, p in (method.get("parameters") or {}).items():
            schema = {k: p[k] for k in ("type", "format", "enum", "default", "pattern", "minimum", "maximum") if k in p}
            if p.get("repeated"):
                schema = {"type": "array", "items": schema}
            params.append({"name": name, "in": p.get("location", "query"), "required": bool(p.get("required")), "description": p.get("description", ""), "schema": schema})
        operation = {
            "operationId": method.get("id", ""),
            "summary": first_sentence(method.get("description")),
            "description": " ".join(str(method.get("description") or "").split()),
            "parameters": params,
        }
        request = method.get("request")
        if isinstance(request, dict) and request.get("$ref"):
            operation["requestBody"] = {"content": {"application/json": {"schema": {"$ref": f"#/components/schemas/{request['$ref']}"}}}}
        paths.setdefault(path, {})[str(method.get("httpMethod", "GET")).lower()] = operation
    scopes = ((document.get("auth") or {}).get("oauth2") or {}).get("scopes") or {}
    return {
        "openapi": "3.1.0",
        "info": {"title": document.get("title", ""), "version": str(document.get("version", "0")), "x-revision": document.get("revision")},
        "servers": [{"url": str(document.get("rootUrl") or "").rstrip("/")}],
        "paths": paths,
        "components": {
            "schemas": {name: discovery_schema(s) for name, s in (document.get("schemas") or {}).items()},
            "securitySchemes": {
                "google": {
                    "type": "oauth2",
                    "flows": {
                        "authorizationCode": {
                            "authorizationUrl": "https://accounts.google.com/o/oauth2/v2/auth",
                            "tokenUrl": "https://oauth2.googleapis.com/token",
                            "scopes": {name: (body or {}).get("description", "") for name, body in scopes.items()},
                        }
                    },
                }
            },
        },
    }


def as_openapi(document):
    """Any supported vendor file as an OpenAPI 3 document."""
    kind = kind_of(document)
    if kind == "openapi":
        return document
    if kind == "swagger":
        return from_swagger(document)
    if kind == "discovery":
        return from_discovery(document)
    message = "not an OpenAPI, Swagger or Discovery document"
    raise ValueError(message)
