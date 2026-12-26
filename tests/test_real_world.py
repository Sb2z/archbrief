"""Patterns met in large public repositories that 0.1.0 mapped wrongly or missed."""

from archbrief.analyze import analyze_module, create_tables
from archbrief.overview import build_overview
from archbrief.render import render_json, render_markdown


def _paths(ov):
    return {r["path"]: r["handler"] for r in ov.routes}


def test_django_nested_lists_local_variables_and_drf_routers(make_repo):
    ov = build_overview(
        make_repo(
            {
                "site_urls/__init__.py": "",
                "site_urls/urls.py": """
                    from django.contrib import admin
                    from django.urls import include, path, re_path
                    from rest_framework.routers import DefaultRouter

                    from shop.api import router as shop_router
                    from shop import views
                    from shop.patterns import get_model_urls

                    api_router = DefaultRouter()
                    api_router.register(r"documents", views.DocumentViewSet)

                    check_urls = [path("pause/", views.pause)]

                    urlpatterns = [
                        path("admin/", admin.site.urls),
                        re_path(
                            r"^api/",
                            include([
                                re_path("^auth/", include(([path("login/", views.login)], "auth"))),
                                re_path("^$", views.Root.as_view()),
                                *api_router.urls,
                                path("", include(api_router.urls)),
                                path("shop/", include(shop_router.urls)),
                            ]),
                        ),
                        path("checks/<uuid:code>/", include(check_urls)),
                        path("racks/", include(get_model_urls("rack"))),
                    ]
                    urlpatterns += [path("late/", login_required(csrf(views.late)))]
                    if DEBUG:
                        urlpatterns.append(path("debug/", views.debug))
                """,
                "shop/__init__.py": "",
                "shop/api.py": """
                    from rest_framework.routers import SimpleRouter

                    router = SimpleRouter()
                    router.register("items", ItemViewSet, basename="item")
                """,
            }
        )
    )
    paths = _paths(ov)
    assert paths == {
        "/admin/": "admin.site.urls",
        "/api/": "Root",
        "/api/auth/login/": "login",
        "/api/documents/": "DocumentViewSet",
        "/api/shop/items/": "ItemViewSet",
        "/checks/<uuid:code>/pause/": "pause",
        "/late/": "late",
        "/debug/": "debug",
    }
    assert ov.unresolved_includes == 1
    assert "1 include() call built at run time: routes not listed." in render_markdown(ov)


def test_prefix_known_only_at_run_time_is_shown_not_dropped(make_repo):
    ov = build_overview(
        make_repo(
            {
                "app.py": """
                    from fastapi import APIRouter, FastAPI

                    from config import settings

                    USERS = "/users"
                    router = APIRouter(prefix=USERS)
                    app = FastAPI()


                    @router.get("/me")
                    def me():
                        pass


                    @app.get(f"{settings.ROOT}/health")
                    def health():
                        pass


                    app.include_router(router, prefix=settings.API_V1_STR)
                """
            }
        )
    )
    assert _paths(ov) == {"${settings.API_V1_STR}/users/me": "me", "${settings.ROOT}/health": "health"}


def test_flask_appbuilder_expose(make_repo):
    ov = build_overview(
        make_repo(
            {
                "api.py": """
                    from flask_appbuilder.api import BaseApi, expose


                    class TagApi(BaseApi):
                        resource_name = "tag"

                        @expose("/<int:pk>", methods=("GET", "PUT"))
                        def one(self, pk):
                            pass


                    class Extensions(BaseApi):
                        route_base = "/extensions"

                        @expose("/list")
                        def all(self):
                            pass
                """
            }
        )
    )
    assert _paths(ov) == {"/api/v1/tag/<int:pk>": "one", "/extensions/list": "all"}


def test_prose_about_create_table_is_not_a_table():
    assert create_tables("Runs CREATE TABLE and ALTER TABLE statements") == []
    assert create_tables("a CREATE TABLE in (memory)") == []
    assert create_tables("CREATE TABLE permission is needed") == []
    assert create_tables('CREATE TABLE "select" (id int)') == ["select"]
    assert create_tables("create table if not exists main.[logs] (id int)") == ["logs"]
    assert create_tables("CREATE VIRTUAL TABLE docs USING fts5(body)") == ["docs"]


def test_python_314_bare_except_is_parsed_by_older_interpreters():
    text = "import os\n\ntry:\n    os.getenv('A_NAME')\nexcept KeyError, ValueError:\n    pass\n"
    info = analyze_module(text, name="m", path="m.py", is_init=False)
    assert info.error is None
    assert info.env_vars == {"A_NAME"}


def test_migrations_leave_the_package_map_and_commands_are_entry_points(make_repo):
    command = 'class Command(BaseCommand):\n    help = "Send the alerts."\n'
    files = {
        "hc/__init__.py": "",
        "hc/models.py": "X = 1\n",
        "hc/migrations/__init__.py": "",
        "hc/management/__init__.py": "",
        "hc/management/commands/__init__.py": "",
        "hc/management/commands/sendalerts.py": command,
        "hc/management/commands/base.py": "class Helper:\n    pass\n",
    }
    for i in range(30):
        files[f"hc/migrations/{i:04}_step.py"] = "class Migration:\n    pass\n"
    ov = build_overview(make_repo(files))
    text = render_markdown(ov)
    assert "Django commands (`manage.py <name>`): `sendalerts`" in text
    assert "`hc/migrations/` (30)" in text
    assert "0007_step" not in text
    assert '"help": "Send the alerts."' in render_json(ov)
