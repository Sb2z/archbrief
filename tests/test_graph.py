from archbrief.overview import build_overview
from conftest import CYCLE_REPO, FASTAPI_REPO


def test_cycle_found_only_for_module_level_imports(make_repo):
    ov = build_overview(make_repo(CYCLE_REPO))
    assert ov.cycles == [["cyc.a", "cyc.b"]]


def test_fan_in_counts_importers(make_repo):
    ov = build_overview(make_repo(CYCLE_REPO))
    assert ov.fan_in["cyc.a"] == 2  # b and util
    assert ov.fan_in["cyc.c"] == 2  # util and the deferred import in d
    ov = build_overview(make_repo(FASTAPI_REPO))
    assert ov.imports["api.main"] == {"api.routers.users"}
    assert ov.imports["api.routers.users"] == {"api.db"}
