from archbrief.overview import build_overview
from conftest import DJANGO_REPO, FASTAPI_REPO, FLASK_REPO


def _routes(ov):
    return {(tuple(r["methods"]), r["path"], r["handler"]) for r in ov.routes}


def test_flask_blueprint_prefix_and_rules(make_repo):
    ov = build_overview(make_repo(FLASK_REPO))
    assert _routes(ov) == {
        (("GET",), "/", "home"),
        (("GET", "POST"), "/shop/items", "items"),
        (("GET",), "/shop/items/<int:item_id>", "item"),
        (("GET",), "/shop/legacy", "legacy"),
    }
    assert "Flask" in ov.frameworks
    assert ov.env_vars == {"SHOP_PAGE_SIZE": ["shop.views"]}


def test_fastapi_router_prefixes_across_modules(make_repo):
    ov = build_overview(make_repo(FASTAPI_REPO))
    assert _routes(ov) == {
        (("GET",), "/api/users/", "list_users"),
        (("POST",), "/api/users/{user_id}/avatar", "upload_avatar"),
        (("WS",), "/api/users/ws", "live"),
    }
    # routes declared in tests are not part of the map
    assert all("only-in-tests" not in r["path"] for r in ov.routes)
    assert ov.meta.name == "demo-api"
    assert ov.layout == "src layout"


def test_django_urls_follow_include(make_repo):
    ov = build_overview(make_repo(DJANGO_REPO))
    assert _routes(ov) == {
        (("ANY",), "/blog/", "index"),
        (("ANY",), "/blog/<int:pk>/", "PostDetail"),
    }


def test_starlette_routes_and_mounts(make_repo):
    repo = make_repo(
        {
            "app.py": """
                from starlette.applications import Starlette
                from starlette.routing import Mount, Route, WebSocketRoute


                async def home(request):
                    pass


                async def health(request):
                    pass


                async def feed(ws):
                    pass


                app = Starlette(routes=[
                    Route("/", home),
                    Mount("/api", routes=[Route("/health", health, methods=["GET", "HEAD"])]),
                    WebSocketRoute("/feed", feed),
                ])
            """
        }
    )
    ov = build_overview(repo)
    assert _routes(ov) == {
        (("GET",), "/", "home"),
        (("GET", "HEAD"), "/api/health", "health"),
        (("WS",), "/feed", "feed"),
    }
