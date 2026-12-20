"""Small fake repositories written into ``tmp_path``: each test builds only what it needs."""

from __future__ import annotations

import textwrap
from collections.abc import Callable
from pathlib import Path

import pytest


def write_repo(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")
    return root


@pytest.fixture
def make_repo(tmp_path: Path) -> Callable[[dict[str, str]], Path]:
    def _make(files: dict[str, str]) -> Path:
        return write_repo(tmp_path / "repo", files)

    return _make


FLASK_REPO = {
    "shop/__init__.py": '''
        """Demo shop served with Flask."""
        from flask import Flask

        from shop.views import bp

        app = Flask(__name__)
        app.register_blueprint(bp, url_prefix="/shop")


        @app.route("/")
        def home():
            return "ok"
    ''',
    "shop/views.py": '''
        """Catalogue pages."""
        import os

        from flask import Blueprint

        bp = Blueprint("catalogue", __name__, url_prefix="/ignored")
        PAGE_SIZE = int(os.environ.get("SHOP_PAGE_SIZE", "20"))


        @bp.route("/items", methods=["GET", "POST"])
        def items():
            return []


        @bp.get("/items/<int:item_id>")
        def item(item_id):
            return {}


        def legacy():
            return ""


        bp.add_url_rule("/legacy", view_func=legacy)
    ''',
}

FASTAPI_REPO = {
    "pyproject.toml": """
        [project]
        name = "demo-api"
        description = "A demo API."
        requires-python = ">=3.10"
        dependencies = ["fastapi", "sqlalchemy"]

        [project.scripts]
        demo-api = "api.main:run"

        [tool.pytest.ini_options]
        testpaths = ["tests"]

        [tool.ruff]
        line-length = 100
    """,
    "src/api/__init__.py": '"""Demo API package."""\n',
    "src/api/main.py": '''
        """Application factory and server entry point."""
        import os

        from fastapi import FastAPI

        from api.routers import users

        app = FastAPI()
        app.include_router(users.router, prefix="/api")
        API_KEY = "sk-live-4f9a8b7c6d5e4f3a2b1c0d9e8f7a6b5c"


        def run():
            port = int(os.getenv("PORT", "8000"))
            return port
    ''',
    "src/api/routers/__init__.py": "",
    "src/api/routers/users.py": '''
        """User endpoints."""
        from fastapi import APIRouter

        from api import db

        router = APIRouter(prefix="/users")


        @router.get("/")
        async def list_users():
            return []


        @router.post("/{user_id}/avatar")
        async def upload_avatar(user_id: int):
            return {}


        @router.websocket("/ws")
        async def live(ws):
            pass
    ''',
    "src/api/db.py": '''
        """Database models."""
        import os

        from sqlalchemy import Column, Integer, MetaData, Table
        from sqlalchemy.orm import declarative_base
        from sqlmodel import Field, SQLModel

        Base = declarative_base()
        metadata = MetaData()
        DATABASE_URL = os.environ["DATABASE_URL"]


        class User(Base):
            __tablename__ = "users"
            id = Column(Integer, primary_key=True)


        class Item(SQLModel, table=True):
            id: int = Field(primary_key=True)


        events = Table("events", metadata, Column("id", Integer))
    ''',
    "src/api/settings.py": """
        from pydantic import Field
        from pydantic_settings import BaseSettings, SettingsConfigDict


        class Settings(BaseSettings):
            model_config = SettingsConfigDict(env_prefix="APP_")
            log_level: str = "info"
            token: str = Field(default="", alias="SERVICE_TOKEN")
    """,
    "tests/test_users.py": """
        from fastapi import FastAPI

        fake = FastAPI()


        @fake.get("/only-in-tests")
        def nope():
            pass


        def test_ok():
            assert True
    """,
}

DJANGO_REPO = {
    "manage.py": """
        import os
        import sys


        def main():
            os.environ.setdefault("DJANGO_SETTINGS_MODULE", "mysite.settings")


        if __name__ == "__main__":
            main()
    """,
    "mysite/__init__.py": "",
    "mysite/settings.py": """
        import os

        SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
        CELERY_BEAT_SCHEDULE = {
            "nightly-digest": {"task": "blog.tasks.publish", "schedule": 3600},
        }
    """,
    "mysite/urls.py": """
        from django.urls import include, path

        urlpatterns = [
            path("blog/", include("blog.urls")),
        ]
    """,
    "blog/__init__.py": '"""The blog app."""\n',
    "blog/models.py": """
        from django.db import models


        class TimeStamped(models.Model):
            created = models.DateTimeField(auto_now_add=True)

            class Meta:
                abstract = True


        class Post(TimeStamped):
            title = models.CharField(max_length=200)


        class Tag(models.Model):
            name = models.CharField(max_length=50)

            class Meta:
                db_table = "custom_tags"
    """,
    "blog/urls.py": """
        from django.urls import path

        from . import views

        urlpatterns = [
            path("", views.index, name="index"),
            path("<int:pk>/", views.PostDetail.as_view(), name="detail"),
        ]
    """,
    "blog/views.py": """
        def index(request):
            return None


        class PostDetail:
            pass
    """,
    "blog/tasks.py": """
        from celery import shared_task


        @shared_task
        def publish():
            return None
    """,
}

PLAIN_REPO = {
    "pyproject.toml": """
        [project]
        name = "tool"
        version = "1.0"

        [project.scripts]
        tool = "tool.cli:main"
    """,
    "tool/__init__.py": '"""Tool: does useful things."""\n',
    "tool/__main__.py": """
        from tool.cli import main

        if __name__ == "__main__":
            main()
    """,
    "tool/cli.py": '''
        """Command line of the tool."""
        import argparse


        def main(argv=None):
            parser = argparse.ArgumentParser(description="Useful tool.")
            sub = parser.add_subparsers(dest="cmd")
            sub.add_parser("init", help="create the config")
            run = sub.add_parser("run", help="run once")
            run_sub = run.add_subparsers()
            run_sub.add_parser("fast")
            return parser.parse_args(argv)
    ''',
    "tool/click_cli.py": '''
        import click


        @click.group()
        def cli():
            """Click entry."""


        @cli.command()
        def sync_all():
            """Synchronise everything."""


        @cli.command("purge", help="Delete old data")
        def purge_cmd():
            pass
    ''',
    "tool/typer_cli.py": '''
        import typer

        app = typer.Typer()


        @app.command()
        def hello(name: str):
            """Say hello."""
    ''',
    "tool/jobs.py": """
        import schedule
        from apscheduler.schedulers.background import BackgroundScheduler

        scheduler = BackgroundScheduler()


        def cleanup():
            pass


        def ping():
            pass


        scheduler.add_job(cleanup, "cron", hour=3, minute=0)
        schedule.every(10).minutes.do(ping)
    """,
    "schema.sql": "CREATE TABLE IF NOT EXISTS audit_log (id integer);\n",
    ".env.example": "SECRET_TOKEN=change-me\nexport OTHER_SETTING=1\n",
    ".github/workflows/nightly.yml": "on:\n  schedule:\n    - cron: '0 4 * * *'\n",
    ".gitignore": "generated/\n*.tmp.py\n",
    "generated/stub.py": "x = 1\n",
    "tool/scratch.tmp.py": "x = 1\n",
    "venv/lib/site.py": "import os\n",
    "node_modules/pkg/x.py": "import os\n",
    "tests/test_tool.py": "def test_ok():\n    assert True\n",
}

CYCLE_REPO = {
    "cyc/__init__.py": "",
    "cyc/a.py": "from cyc import b\n\nVALUE = 1\n",
    "cyc/b.py": "from cyc.a import VALUE\n",
    "cyc/c.py": """
        from typing import TYPE_CHECKING

        if TYPE_CHECKING:
            from cyc import d
    """,
    "cyc/d.py": """
        def late():
            from cyc import c

            return c
    """,
    "cyc/util.py": "from cyc import a, b, c\n",
}
