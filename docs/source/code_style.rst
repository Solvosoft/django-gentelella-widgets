Code style
==========

``make lint`` is the gate, and CI runs it. ``pyproject.toml`` holds the rules of
ruff, ``setup.cfg`` those of pycodestyle.

Imports
-------

Imports go at the top of the module. A local one is kept only for one of these
reasons, written in its ``noqa`` (``scripts/check_noqa.py`` checks it)::

    from openpyxl import Workbook  # noqa: PLC0415 -- optional dependency

===================== =======================================================
Reason                When
===================== =======================================================
optional dependency   the package comes with an extra
optional app          the app may not be in ``INSTALLED_APPS``
circular              the imported module imports this one
app registry          it needs the app registry to be ready
startup memory        it costs memory only some processes need
===================== =======================================================

A name imported only so that others can import it is marked
``# noqa: F401 -- re-export``.

Comments
--------

* In English, and about why: a constraint, a bug avoided, a decision that does
  not show in the code. They do not repeat the code.
* No history and no names of stages: that is what git is for.
* No commented-out code.
* A ``noqa`` names its rule and says why.

Docstrings
----------

* Public classes and functions have one, its first line a sentence that says what
  the code does not.
* Parameters are described, in reST, only when their name is not enough.
* Tests, the demo, scripts, commands, ``apps.py`` and ``admin.py``, migrations,
  ``Meta`` classes and methods that only override one of Django
  or DRF need none.

Other checks
------------

They are not part of the gate:

* ``make imports``: the contracts between the subpackages (``.importlinter``).
* ``make audit``: known vulnerabilities of the installed packages. It asks PyPI.
* ``.pre-commit-config.yaml``: the checks of ``make lint`` before each commit, for
  who runs ``pre-commit install``.

``import-linter``, ``pip-audit`` and ``pre-commit`` go in an environment of their
own: ``make imports TOOLS=<environment>/bin/``.
