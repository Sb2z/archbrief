import json

from archbrief.overview import build_overview
from archbrief.render import render_json, render_markdown
from conftest import CYCLE_REPO, DJANGO_REPO, FASTAPI_REPO, FLASK_REPO, PLAIN_REPO

ALL = [FLASK_REPO, FASTAPI_REPO, DJANGO_REPO, PLAIN_REPO, CYCLE_REPO]


def test_markdown_sections_and_snippet(make_repo):
    text = render_markdown(build_overview(make_repo(FASTAPI_REPO)))
    for heading in (
        "# Architecture overview: demo-api",
        "## How to use this file (for AI agents)",
        "## Summary",
        "## Entry points",
        "## Web routes (3)",
        "## Database tables (3)",
        "## Environment variables read (names only, 4)",
        "## Package map",
        "## Internal dependencies",
        "## Tests and checks",
        "## Suggested snippet for CLAUDE.md / AGENTS.md",
    ):
        assert heading in text, heading
    assert "| POST | `/api/users/{user_id}/avatar` | `upload_avatar` |" in text
    assert "`python -m pytest -q`" in text
    assert "`ruff check .`" in text


def test_no_secret_value_and_no_long_dashes(make_repo):
    for files in ALL:
        ov = build_overview(make_repo(files))
        for text in (render_markdown(ov), render_json(ov)):
            assert "sk-live" not in text
            assert "change-me" not in text  # .env.example values are never read into the output
            assert "\u2014" not in text and "\u2013" not in text


def test_deterministic(make_repo):
    repo = make_repo(PLAIN_REPO)
    assert render_markdown(build_overview(repo)) == render_markdown(build_overview(repo))
    assert render_json(build_overview(repo)) == render_json(build_overview(repo))


def test_line_budget_is_respected(make_repo):
    files = {"big/__init__.py": ""}
    for i in range(150):
        files[f"big/m{i:03}.py"] = (
            f'"""Module number {i}."""\nfrom flask import Flask\napp = Flask(__name__)\n\n\n'
            f'@app.get("/r{i}")\ndef r{i}():\n    pass\n'
        )
    ov = build_overview(make_repo(files))
    for limit in (60, 120, 400):
        text = render_markdown(ov, max_lines=limit)
        assert len(text.splitlines()) <= limit
        assert text.rstrip().endswith("```")  # the snippet survives truncation
    assert "(+" in render_markdown(ov, max_lines=120)


def test_json_is_valid_and_complete(make_repo):
    data = json.loads(render_json(build_overview(make_repo(CYCLE_REPO))))
    assert data["cycles"] == [["cyc.a", "cyc.b"]]
    assert {"project", "entry_points", "routes", "tables", "tasks", "env_vars", "packages"} <= set(data)
