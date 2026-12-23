"""Checks that the backend gives the exact responses in the contract's story."""
import json

import kit
import story
from fastapi.testclient import TestClient

from bracket_pool.web import create_app


def client(web_dir):
    sample = kit.read("sample.json")
    now = kit.parse_time(sample["now"])
    return TestClient(create_app(sample["bracket"], lambda: now, dict, str(web_dir)))


def test_backend_follows_the_contract():
    api, differences = client(kit.WEB), []

    def compare(scene, method, path, response, expected):
        try:
            body = response.json() if response.content else None
        except ValueError:
            body = response.text
        if (response.status_code, body) != (expected["status"], expected["body"]):
            differences.append(f"Scene {scene!r}, {method} {path}\n"
                               f"  contract: {expected['status']} {json.dumps(expected['body'])}\n"
                               f"  backend:  {response.status_code} {json.dumps(body)}")

    for scene in story.timeline(kit.read("contract/api.json")):
        if sent := scene["request"]:
            options = {} if sent["body"] is None else {"json": sent["body"]}
            response = api.request(sent["method"], sent["path"], **options)
            compare(scene["scene"], sent["method"], sent["path"], response, scene["response"])
        for path, expected in scene["reads"].items():
            compare(scene["scene"], "GET", path, api.get(path), expected)
    assert not differences, "\n".join(differences)


def test_backend_serves_the_page(tmp_path):
    (tmp_path / "index.html").write_text("<p>the page</p>", encoding="utf-8")
    (tmp_path / "app.js").write_text("// script", encoding="utf-8")
    api = client(tmp_path)
    assert "the page" in api.get("/").text
    assert "// script" in api.get("/app.js").text
