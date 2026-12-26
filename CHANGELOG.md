# Changelog

## 0.2.0

Found by running archbrief on eleven large public repositories (see the README).

Fixed:

- Django: routes in nested `include([...])` lists, or in a list held in a variable, lost their prefix
  (`/login/` instead of `/api/auth/login/`).
- A router prefix that is not a literal was silently dropped. It is now shown: `${settings.API_V1_STR}/items/`.
- Sentences such as "CREATE TABLE and ..." in docstrings were listed as database tables.
- Files using `except A, B:` (Python 3.14) could not be parsed when archbrief ran on an older Python.
- Decorated Django views were named after the decorator.

Added:

- Django REST framework routers, Flask-AppBuilder `@expose` routes, Django `manage.py` commands.
- The number of Django `include()` calls that only exist at run time, so that a gap is visible.

Changed:

- Django and Alembic migrations are summed up in one line instead of filling the package map.

## 0.1.0

First version.
