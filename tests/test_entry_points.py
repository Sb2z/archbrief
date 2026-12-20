from archbrief.overview import build_overview
from conftest import DJANGO_REPO, FASTAPI_REPO, PLAIN_REPO


def _programs(ov):
    return {p["label"]: [c["command"] for c in p["commands"]] for p in ov.programs}


def test_argparse_click_typer_programs(make_repo):
    ov = build_overview(make_repo(PLAIN_REPO))
    progs = _programs(ov)
    assert progs["tool"] == ["init", "run", "run fast"]
    assert progs["tool.click_cli.cli"] == ["purge", "sync-all"]
    assert progs["tool.typer_cli.app"] == ["hello"]
    assert ov.meta.scripts == {"tool": "tool.cli:main"}
    assert "tool" in ov.main_modules  # tool/__main__.py


def test_main_guard_and_script_target(make_repo):
    ov = build_overview(make_repo(DJANGO_REPO))
    assert "manage" in ov.main_modules
    ov = build_overview(make_repo(FASTAPI_REPO))
    assert ov.meta.scripts == {"demo-api": "api.main:run"}


def test_typer_sub_apps_and_imported_groups(make_repo):
    repo = make_repo(
        {
            "pkg/__init__.py": "",
            "pkg/cli.py": """
                import typer

                from pkg import users

                app = typer.Typer()
                app.add_typer(users.app, name="users")


                @app.command()
                def version():
                    pass
            """,
            "pkg/users.py": """
                import typer

                app = typer.Typer()


                @app.command()
                def create_user():
                    pass
            """,
            "pyproject.toml": '[project]\nname = "pkg"\n[project.scripts]\npkg = "pkg.cli:app"\n',
        }
    )
    ov = build_overview(repo)
    assert _programs(ov)["pkg"] == ["users", "users create-user", "version"]
