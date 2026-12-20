from archbrief.cli import main
from archbrief.scan import module_name, scan
from conftest import PLAIN_REPO


def test_scan_skips_venvs_vendor_and_gitignored(make_repo):
    files = scan(make_repo(PLAIN_REPO))
    assert "venv/lib/site.py" not in files.python
    assert "node_modules/pkg/x.py" not in files.python
    assert "generated/stub.py" not in files.python
    assert "tool/scratch.tmp.py" not in files.python
    assert "tool/cli.py" in files.python
    assert files.sql == ["schema.sql"]
    assert files.workflows == [".github/workflows/nightly.yml"]
    assert files.env_examples == [".env.example"]


def test_scan_skips_unnamed_virtualenv(make_repo):
    repo = make_repo({"myenv/pyvenv.cfg": "home = /usr\n", "myenv/lib/x.py": "", "app.py": ""})
    assert scan(repo).python == ["app.py"]


def test_module_names_src_and_flat(make_repo):
    repo = make_repo(
        {"src/pkg/__init__.py": "", "src/pkg/sub/__init__.py": "", "src/pkg/sub/m.py": "", "s.py": ""}
    )
    assert module_name(repo, "src/pkg/sub/m.py") == ("pkg.sub.m", False)
    assert module_name(repo, "src/pkg/__init__.py") == ("pkg", True)
    assert module_name(repo, "s.py") == ("s", False)


def test_cli_writes_checks_and_prints_json(make_repo, capsys):
    repo = make_repo(PLAIN_REPO)
    out = repo / "AGENTS_OVERVIEW.md"
    assert main([str(repo), "-o", str(out)]) == 0
    assert out.read_text(encoding="utf-8").startswith("# Architecture overview: tool")
    assert main([str(repo), "-o", str(out), "--check"]) == 0
    (repo / "tool" / "extra.py").write_text('"""New module."""\n', encoding="utf-8")
    assert main([str(repo), "-o", str(out), "--check"]) == 1
    capsys.readouterr()
    assert main([str(repo), "--json"]) == 0
    assert '"name": "tool"' in capsys.readouterr().out


def test_cli_rejects_missing_dir(tmp_path):
    assert main([str(tmp_path / "missing")]) == 2


def test_never_imports_analysed_code(make_repo):
    repo = make_repo({"boom.py": "raise SystemExit('executed!')\n", "bad.py": "def broken(:\n"})
    assert main([str(repo), "-o", str(repo / "o.md")]) == 0
    assert "1 files could not be parsed: `bad.py`" in (repo / "o.md").read_text(encoding="utf-8")


def test_fallback_toml_reader_matches_tomllib():
    from archbrief.project import _fallback_toml, read_toml_text

    text = (
        '[project]\nname = "x"\ndependencies = [\n  "a>=1",  # pinned\n  "b",\n]\n'
        '[project.scripts]\nx = "x.cli:main"\n[tool.pytest.ini_options]\naddopts = "-q"\n'
    )
    fast, slow = _fallback_toml(text), read_toml_text(text)
    assert fast["project"] == slow["project"]
    assert "pytest" in fast["tool"]
