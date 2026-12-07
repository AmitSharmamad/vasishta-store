"""Fold a spec that is split across files into one file.

    python tools/bundle.py sources/<name>/<root file> sources/<name>/<root>.bundled.json

Some vendors publish a spec whose `$ref`s point into sibling files. The build
reads one file with local references only, so each outside target is copied in
under `components/x-bundled` and the reference pointed at the copy. Nothing
else is changed. The sibling files stay beside the result, as fetched.
"""

import json
import re
import sys
from pathlib import Path

import yaml


class Plain(yaml.SafeLoader):
    """YAML as a spec means it: a value that looks like a date stays the text it was written as."""


Plain.yaml_implicit_resolvers = {
    first: [(tag, pattern) for tag, pattern in resolvers if tag != "tag:yaml.org,2002:timestamp"]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


class Bundle:
    def __init__(self, root):
        self.root = root.resolve()
        self.files, self.names, self.store, self.missing = {}, {}, {}, []

    def load(self, path):
        if path not in self.files:
            # a stray tab is not YAML, though vendors' files carry them
            self.files[path] = yaml.load(path.read_text().replace("\t", "  "), Loader=Plain)  # noqa: S506
        return self.files[path]

    def target(self, path, fragment):
        node = self.load(path)
        for raw in (part for part in fragment.split("/") if part):
            part = raw.replace("~1", "/").replace("~0", "~")
            node = node[int(part)] if isinstance(node, list) else node[part]
        return node

    def walk(self, node, here):
        if isinstance(node, list):
            return [self.walk(item, here) for item in node]
        if not isinstance(node, dict):
            return node
        rest = {key: self.walk(value, here) for key, value in node.items() if key != "$ref"}
        reference = node.get("$ref")
        if not isinstance(reference, str):
            return rest
        file, _, fragment = reference.partition("#")
        path = (here.parent / file).resolve() if file else here
        if path == self.root:
            return {**rest, "$ref": "#" + fragment}
        key = (path, fragment)
        if key not in self.names:
            last = fragment.strip("/").split("/")[-1] if fragment.strip("/") else ""
            name = re.sub(r"[^A-Za-z0-9_]+", "_", f"{path.stem}_{last}".strip("_"))
            while name in self.store:
                name += "_"
            self.names[key] = name
            self.store[name] = None  # held first, so a reference back to itself finds the name
            try:
                found = self.target(path, fragment)
            except (KeyError, IndexError, FileNotFoundError):
                # the vendor's reference names nothing; it is left open, as the build leaves a local one
                self.missing.append(reference)
                found = {}
            self.store[name] = self.walk(found, path)
        return {**rest, "$ref": "#/components/x-bundled/" + self.names[key]}


def main():
    root, out = Path(sys.argv[1]), Path(sys.argv[2])
    bundle = Bundle(root)
    document = bundle.walk(bundle.load(bundle.root), bundle.root)
    document.setdefault("components", {})["x-bundled"] = bundle.store
    out.write_text(json.dumps(document, indent=1, ensure_ascii=False, default=str) + "\n")
    print(f"{out}: {len(bundle.store)} outside references folded in, {len(bundle.missing)} that name nothing left open")
    for reference in bundle.missing:
        print(f"  names nothing: {reference}")


if __name__ == "__main__":
    main()
