"""Validasi openapi.yaml (C-P3-002): spesifikasi OpenAPI 3.1 + setiap contoh respons terhadap skemanya.

Butuh paket (versi yang dipakai saat verifikasi, lihat 01-api-notes §8):
    openapi-spec-validator==0.8.4, jsonschema, pyyaml

Pemakaian (dari root repo, di venv yang berisi paket di atas):
    python docs/03-specs/api/tools/validate_openapi.py
Exit 0 bila 0 error.
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator
from openapi_spec_validator import validate
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

ROOT = Path(__file__).resolve().parents[4]
SPEC = ROOT / "docs/03-specs/api/openapi.yaml"
URI = "urn:sigapi:openapi"
METHODS = {"get", "put", "post", "delete", "patch", "options", "head", "trace"}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    doc = yaml.safe_load(SPEC.read_text(encoding="utf-8"))
    errors: list[str] = []

    try:
        validate(doc)
        print("[spec] openapi-spec-validator: OK (OpenAPI 3.1)")
    except Exception as exc:  # noqa: BLE001 - laporkan apa adanya
        errors.append(f"[spec] {exc}")

    registry = Registry().with_resource(URI, Resource(contents=doc, specification=DRAFT202012))

    def ref_parts(ref: str) -> list[str]:
        assert ref.startswith("#/"), ref
        return [p.replace("~1", "/").replace("~0", "~") for p in ref[2:].split("/")]

    def follow(node):
        while isinstance(node, dict) and "$ref" in node and len(node) <= 3:
            target = doc
            for part in ref_parts(node["$ref"]):
                target = target[part]
            node = target
        return node

    checked = 0
    ops = 0
    for path, item in doc["paths"].items():
        for method, op in item.items():
            if method not in METHODS:
                continue
            ops += 1
            if method != "get":
                errors.append(f"[rule] {method.upper()} {path}: API read-only, hanya GET (NFR-24)")
            if path.startswith("/api/") and not op.get("x-query"):
                errors.append(f"[rule] GET {path}: tanpa x-query (setiap endpoint data ↔ Q-xx)")
            for status, resp in op.get("responses", {}).items():
                resp = follow(resp)
                for media, content in resp.get("content", {}).items():
                    schema = content.get("schema")
                    samples = []
                    if "example" in content:
                        samples.append(("example", content["example"]))
                    for name, ex in content.get("examples", {}).items():
                        samples.append((name, follow(ex)["value"]))
                    if not samples:
                        errors.append(f"[example] GET {path} {status} {media}: tidak ada contoh")
                    wrapped = (
                        {"$ref": URI + "#" + schema["$ref"][1:]} if "$ref" in schema else schema
                    )
                    validator = Draft202012Validator(
                        wrapped,
                        registry=registry,
                        format_checker=Draft202012Validator.FORMAT_CHECKER,
                    )
                    for name, value in samples:
                        checked += 1
                        for err in validator.iter_errors(value):
                            loc = "/".join(map(str, err.absolute_path))
                            errors.append(
                                f"[example] GET {path} {status} {name} @{loc}: {err.message}"
                            )
    print(f"[example] {checked} contoh diperiksa pada {ops} operasi")
    for e in errors:
        print(e)
    print(f"ERRORS: {len(errors)}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
