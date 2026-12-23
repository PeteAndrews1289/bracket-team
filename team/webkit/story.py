"""Reads contract/api.json, the agreement between the backend and the page.

Its `story` is a list of example requests and responses. The backend must give those
responses, and the page is tried against a fake API that plays them back.
"""
WRITES = ("POST", "PUT", "PATCH", "DELETE")


def problems(data, scenes):
    """Return what is wrong with a contract. An empty list means it can be used."""
    try:
        return _problems(data, scenes)
    except (KeyError, TypeError, AttributeError, IndexError) as exc:
        return [f"The structure isn't the required one: {type(exc).__name__}: {exc}"]


def _problems(data, scenes):
    found, declared = [], {}
    for endpoint in data["endpoints"]:
        method, path = endpoint["method"], endpoint["path"]
        if method not in ("GET", *WRITES):
            found.append(f"{method} is not an allowed method.")
        if not path.startswith("/api/") or any(c in path for c in "{}?#"):
            found.append(f"{path} must start with /api/ and have no parameters.")
        if (method, path) in declared:
            found.append(f"{method} {path} is listed twice.")
        declared[method, path] = [r["status"] for r in endpoint["responses"]]

    def check(where, method, path, response):
        response["body"]  # required, and may be null
        if (method, path) not in declared:
            found.append(f"{where}: {method} {path} is not in `endpoints`.")
        elif response["status"] not in declared[method, path]:
            found.append(f"{where}: {method} {path} doesn't list status {response['status']}.")

    story = data["story"]
    names = [scene["scene"] for scene in story]
    if names != list(scenes):
        found.append(f"`story` must have exactly these scenes, in order: {', '.join(scenes)}.")
    for number, scene in enumerate(story):
        where = f"Scene {scene['scene']!r}"
        for path, response in scene["reads"].items():
            check(where, "GET", path, response)
        if number == 0:
            missing = {p for m, p in declared if m == "GET"} - set(scene["reads"])
            if missing:
                found.append(f"{where}: `reads` must include {', '.join(sorted(missing))}.")
            if "request" in scene:
                found.append(f"{where}: the first scene has no request.")
        else:
            request = scene["request"]
            request["body"]
            if request["method"] not in WRITES:
                found.append(f"{where}: the request must be one of {', '.join(WRITES)}.")
            check(where, request["method"], request["path"], scene["response"])
    return found


def timeline(data):
    """The scenes with every read filled in. A read left out hasn't changed."""
    reads, scenes = {}, []
    for scene in data["story"]:
        reads = reads | scene["reads"]
        scenes.append({"scene": scene["scene"], "request": scene.get("request"),
                       "response": scene.get("response"), "reads": reads})
    return scenes
