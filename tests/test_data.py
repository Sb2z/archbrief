from archbrief.overview import build_overview
from conftest import DJANGO_REPO, FASTAPI_REPO, PLAIN_REPO


def _tables(ov):
    return {(t["name"], t["kind"]) for t in ov.tables}


def test_sqlalchemy_sqlmodel_and_core_tables(make_repo):
    ov = build_overview(make_repo(FASTAPI_REPO))
    assert _tables(ov) == {("users", "sqlalchemy"), ("item", "sqlmodel"), ("events", "sqlalchemy-core")}


def test_django_models_skip_abstract(make_repo):
    ov = build_overview(make_repo(DJANGO_REPO))
    assert _tables(ov) == {("blog_post", "django"), ("custom_tags", "django")}


def test_raw_sql_tables_from_sql_files(make_repo):
    ov = build_overview(make_repo(PLAIN_REPO))
    assert ("audit_log", "sql") in _tables(ov)


def test_env_names_from_code_settings_and_examples(make_repo):
    ov = build_overview(make_repo(FASTAPI_REPO))
    assert set(ov.env_vars) == {"PORT", "DATABASE_URL", "APP_LOG_LEVEL", "SERVICE_TOKEN"}
    ov = build_overview(make_repo(PLAIN_REPO))
    assert {"SECRET_TOKEN", "OTHER_SETTING"} <= set(ov.env_vars)


def test_tasks_and_schedules(make_repo):
    ov = build_overview(make_repo(PLAIN_REPO))
    tasks = {(t["kind"], t["name"]) for t in ov.tasks}
    assert ("apscheduler job", "cleanup") in tasks
    assert ("schedule job", "ping") in tasks
    assert ("GitHub Actions schedule", "nightly.yml") in tasks
    sched = {t["name"]: t["schedule"] for t in ov.tasks}
    assert sched["cleanup"] == "cron hour=3 minute=0"
    assert sched["ping"] == "every 10 minutes"
    assert sched["nightly.yml"] == "cron 0 4 * * *"


def test_celery_tasks_and_beat(make_repo):
    ov = build_overview(make_repo(DJANGO_REPO))
    tasks = {(t["kind"], t["name"], t["schedule"]) for t in ov.tasks}
    assert ("celery task", "publish", "") in tasks
    assert ("celery beat", "nightly-digest (blog.tasks.publish)", "every 3600s") in tasks
