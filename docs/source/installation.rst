Installation
=============

This guide covers installing Django Gentelella Widgets and configuring your project.

Requirements
--------------

- Python 3.11 or higher
- Django 5.2 or higher (the current LTS). Django 6.2 is in development: the suite runs
  with its ``main`` branch. It needs Python 3.12 and a Django REST Framework that
  supports it (3.18.3 does, 3.16.1 cannot be imported)

These are pulled in automatically as dependencies:

- ``djangorestframework>=3.15.2``
- ``django_filter>=22.1``
- ``django-tree-queries>=0.11.0``
- ``Pillow``
- ``pycryptodome>=3.23.0``

Basic Installation
--------------------

Install from PyPI:

.. code:: bash

    pip install djgentelella

Optional extras
"""""""""""""""""

.. code:: bash

    pip install djgentelella[firmador]     # digital signature over websockets
    pip install djgentelella[celery]       # queue-backed async_notification dispatch
    pip install djgentelella[asr]          # voice dictation transcribed in-process
    pip install djgentelella[asr-remote]   # voice dictation transcribed elsewhere
    pip install djgentelella[designs]      # design documents served as pages (nh3)
    pip install djgentelella[push]         # web push of the notifications (pywebpush)
    pip install djgentelella[dev]          # asset bundling and minification (pylp)

The two ``asr`` extras back the voice dictation widgets, and you need at most
one of them. The widgets themselves ship with the package; only
``VoiceTranscribeView`` needs a speech recognition backend, and it imports it
lazily, so a plain install neither pulls nor loads any of this.

- ``asr`` is the ``local`` backend: Parakeet-v3 running in the Django process
  through ``onnx-asr``, with ``av`` decoding the uploaded audio. It is the heavy
  one — the first request downloads a ~670 MB model from Hugging Face.
- ``asr-remote`` is the ``remote`` backend, which forwards the audio to an
  external ASR API and therefore needs nothing but an HTTP client.

Without the matching extra the endpoint answers ``501`` naming the one to
install, so a missing extra is a clear error and never an import failure.

The ``celery`` extra is genuinely optional: ``async_notification`` autodetects
it. With Celery installed **and** ``CELERY_BROKER_URL`` set, notifications are
dispatched through the queue; otherwise they fall back to ``SyncBackend`` and
are sent in-process. Nothing to configure either way — set
``ASYNC_NOTIFICATION_BACKEND`` only to force one explicitly.

The ``designs`` extra is ``nh3``, which ``djgentelella.designs`` uses to clean
the markup of the ``html`` nodes of a design. See :doc:`designs`.

The ``push`` extra is ``pywebpush``, which sends the notifications as web
push (VAPID). Without it, or without ``GT_PUSH_VAPID_PRIVATE_KEY``, push is
off and everything else works. See :doc:`pwa`.

The ``firmador`` extra covers two separate concerns:

- ``channels`` and ``wsproto`` — the signing websocket and its session
  authentication. Only the digital signature module needs them.
- ``uvicorn`` and ``uvicorn-worker`` — serving the ASGI application. Any async
  Django deployment needs an ASGI server, not just digital signature. Replace
  them with your own if you already deploy under a different one.

Configuration
---------------

1. Add Required Apps
""""""""""""""""""""""

Add the following to your ``INSTALLED_APPS`` in ``settings.py``:

.. code:: python

    INSTALLED_APPS = [
        # Django apps...
        'django.contrib.admin',
        'django.contrib.staticfiles',

        # Required by the Site of menus and settings: docs/sites
        'django.contrib.sites',

        # Required apps
        'djgentelella',
        'rest_framework',

        # Optional apps (add as needed)
        'djgentelella.blog',
        'djgentelella.async_notification',
        'djgentelella.flows',       # flows and the task inbox: docs/flows
        'djgentelella.designs',     # design documents served as pages: docs/designs
        'djgentelella.export_jobs', # exports in the background: docs/datasources
        'djgentelella.datasources', # data sources and their API: docs/datasources

        # Your apps...
    ]

``django.contrib.admin`` is not optional: the change tracking in
``djgentelella.history`` records through ``django.contrib.admin.models.LogEntry``,
which ``djgentelella/models.py`` imports at module level. Without it the project
fails at startup with ``Model class django.contrib.admin.models.LogEntry doesn't
declare an explicit app_label and isn't in an application in INSTALLED_APPS``.

Only ``djgentelella.blog``, ``djgentelella.async_notification``,
``djgentelella.flows`` and ``djgentelella.designs`` are separate Django apps
that ship their own models and migrations; ``djgentelella.datasources`` is an
app without models (it autodiscovers ``<app>/gtdatasources.py``). The rest of
the subpackages (``notification``, ``permission_management``,
``chunked_upload``, ``trash``, ``history``, ``voice``, ``firmador_digital``,
``wizard``, ``search``, ``pwa``, ``translations``, ``theme``, ``feedback``) are
plain Python modules: their models, when they have any,
belong to the ``djgentelella`` app and migrate with it, and their views are wired
through ``djgentelella.urls``. Adding them to ``INSTALLED_APPS`` does nothing.

``django.contrib.sites`` is required too: a menu item and a database setting
may belong to a ``Site`` (empty means global, for every site), so their models
have a foreign key to it. Set ``SITE_ID = 1`` as well, which Django's own
views (``LoginView``) need for hosts without a Site. A project with a single
application creates no other Site and everything stays global. Without it,
``manage.py check`` (and ``migrate``) stops with ``djgentelella.E001``. See
:doc:`sites`.

2. Required Settings
""""""""""""""""""""""

Add these required settings:

.. code:: python

    JQUERY_URL = None

3. Recommended Settings
"""""""""""""""""""""""""

.. code:: python

    import os
    from pathlib import Path

    BASE_DIR = Path(__file__).resolve().parent.parent

    # Static and media files
    STATIC_URL = '/static/'
    STATIC_ROOT = os.path.join(BASE_DIR, 'static/')
    MEDIA_URL = '/media/'
    MEDIA_ROOT = os.path.join(BASE_DIR, 'media/')

    # TinyMCE upload path
    TINYMCE_UPLOAD_PATH = os.path.join(MEDIA_ROOT, 'tinymce')

4. URL Configuration
""""""""""""""""""""""

Include djgentelella URLs in your ``urls.py``:

.. code:: python

    from django.urls import path, include
    from djgentelella.urls import urlpatterns as djgentelella_urls

    urlpatterns = [
        # Your URLs...
        path('', include(djgentelella_urls)),
    ]

5. Run Migrations
"""""""""""""""""""

.. code:: bash

    python manage.py migrate

6. Load Static Files
""""""""""""""""""""""

Download and set up frontend assets:

.. code:: bash

    pip install requests
    python manage.py loaddevstatic

7. Generate Base JavaScript
"""""""""""""""""""""""""""""

Generate the base JavaScript file for widgets:

.. code:: bash

    python manage.py createbasejs


Optional Features
-------------------

Chunked File Upload
"""""""""""""""""""""

For large file uploads with progress tracking:

1. Add to ``INSTALLED_APPS``:

.. code:: python

    INSTALLED_APPS = [
        # ...
        'djgentelella.chunked_upload',
    ]

2. Run migrations:

.. code:: bash

    python manage.py migrate

3. Configure cleanup (optional):

.. code:: bash

    # Delete expired uploads (run periodically via cron)
    python manage.py delete_expired_uploads

Digital Signature Integration
"""""""""""""""""""""""""""""""

For digital document signing with Firmador Libre:

1. Install additional dependencies:

.. code:: bash

    pip install djgentelella[firmador]

This pulls ``channels`` and ``wsproto`` for the signing websocket,
``django-cors-headers``, and ``uvicorn`` + ``uvicorn-worker`` to serve the ASGI
application. The steps below assume the uvicorn worker; if you already run
another ASGI server, keep it and skip ``asgi_worker.py``.

2. Add to ``INSTALLED_APPS``:

.. code:: python

    INSTALLED_APPS = [
        # ...
        'corsheaders',
        'channels',
    ]

3. Add CORS middleware (must be first):

.. code:: python

    MIDDLEWARE = [
        'corsheaders.middleware.CorsMiddleware',
        'django.middleware.security.SecurityMiddleware',
        # other middleware...
    ]

4. Configure CORS:

.. code:: python

    CORS_ALLOW_ALL_ORIGINS = True
    # Or for production:
    # CORS_ALLOWED_ORIGINS = [
    #     "https://yourdomain.com",
    # ]

5. Add WebSocket and Firmador settings:

.. code:: python

    # WebSocket configuration
    DJANGO_ASETTINGS_MODULE = "yourproject.asettings"
    GUNICORN_BIND = "127.0.0.1:9022"
    GUNICORN_ASGI_APP = "yourproject.asgi:application"
    GUNICORN_WSGI_APP = "yourproject.wsgi:application"
    GUNICORN_WORKERS = 2
    GUNICORN_WORKER_CLASS = "yourproject.asgi_worker.UvicornWorker"

    # Firmador Libre configuration
    FIRMADOR_CORS = "http://127.0.0.1:8000"
    FIRMADOR_WS = "ws://127.0.0.1:9022/async/"
    FIRMADOR_WS_URL = FIRMADOR_WS + "sign_document"
    FIRMADOR_DOMAIN = "http://localhost:9001"
    FIRMADOR_VALIDA_URL = FIRMADOR_DOMAIN + "/valida/"
    FIRMADOR_SIGN_URL = FIRMADOR_DOMAIN + "/firma/firme"
    FIRMADOR_SIGN_COMPLETE = FIRMADOR_DOMAIN + "/firma/completa"
    FIRMADOR_DELETE_FILE_URL = FIRMADOR_DOMAIN + "/firma/delete"
    # Optional: Bearer token for firmador_api (its API_TOKEN). Unset = no header.
    FIRMADOR_TOKEN = os.getenv("FIRMADOR_TOKEN")

6. Create ASGI configuration files:

**asgi.py:**

.. code:: python

    from djgentelella.firmador_digital.config.asgi_config import AsgiConfig
    application = AsgiConfig("yourproject.settings").application

**asgi_worker.py:**

.. code:: python

    from uvicorn_worker import UvicornWorker as BaseUvicornWorker

    class UvicornWorker(BaseUvicornWorker):
        CONFIG_KWARGS = {"lifespan": "off", "loop": "auto", "http": "auto"}

**aurls.py:**

.. code:: python

    urlpatterns = []

**asettings.py:**

.. code:: python

    from .settings import *
    ROOT_URLCONF = "yourproject.aurls"

See the :doc:`widgets/advancedwidgets` section for detailed Digital Signature widget documentation.

Notification System
"""""""""""""""""""""

For user notifications:

1. Add to ``INSTALLED_APPS``:

.. code:: python

    INSTALLED_APPS = [
        # ...
        'djgentelella.notification',
    ]

2. Run migrations:

.. code:: bash

    python manage.py migrate

History/Audit Trail
"""""""""""""""""""""

For tracking model changes:

1. Add to ``INSTALLED_APPS``:

.. code:: python

    INSTALLED_APPS = [
        # ...
        'djgentelella.history',
    ]

2. Run migrations:

.. code:: bash

    python manage.py migrate


Default JavaScript Imports
----------------------------

You can configure default JavaScript imports in settings:

.. code:: python

    DEFAULT_JS_IMPORTS = {
        'use_readonlywidgets': True,
    }


Verification
--------------

To verify your installation, run the development server:

.. code:: bash

    python manage.py runserver

Then visit ``http://localhost:8000/`` and check that:

1. Static files are loading (Bootstrap styles applied)
2. JavaScript widgets are functional
3. No console errors in browser developer tools



Deploying with Moderate Resources
-----------------------------------

What a worker costs was measured with ``make memprofile`` (tools in
``scripts/memprofile/`` of the repository, Python 3.13, Django 5.2), right
after ``django.setup()`` and the URLconf:

=====================================  ========  ===========================
Project                                RSS       Unshared (USS) per worker
=====================================  ========  ===========================
Django and its contrib apps, alone     44 MB     32 MB
+ djgentelella and DRF                 62 MB     48 MB
+ blog, async_notification,            66 MB     52 MB
  datasources, designs, flows
=====================================  ========  ===========================

djgentelella's own modules are about 2 MB of that, 6 MB with every optional
app. Serving requests does not make it grow: the caches it keeps are bounded.
Most of the rest is decided by the environment and the server:

* **Keep optional packages out of production.** Django REST framework imports
  ``markdown``, ``pygments``, ``yaml`` and ``requests`` when they are
  installed, and ``docutils`` comes in through ``django.contrib.admindocs``
  (imported by DRF's schemas). Nothing in djgentelella needs them, yet
  together they cost about 7 MB per worker. A development environment with
  Sphinx installs most of them, so build the production one from the
  requirements alone. ``requests`` is needed by the ``[firmador]`` and
  ``[asr-remote]`` extras.
* **Fewer processes, more threads.** Each worker process pays the figures
  above; threads share them. Requests that mostly wait on the database or the
  network are served about as well by ``gunicorn --workers 2 --threads 4`` as
  by eight processes, with a fraction of the memory; CPU-bound pages still
  need processes.
* **Load the code before forking.** With ``gunicorn --preload`` the workers
  share the imported code with the master until they write to it. Calling
  ``gc.freeze()`` at the end of the WSGI module keeps the garbage collector
  from touching, and so copying, those shared objects:

  .. code:: python

      # wsgi.py
      import gc

      from django.core.wsgi import get_wsgi_application

      application = get_wsgi_application()
      gc.freeze()

* ``DEBUG = False``: with ``DEBUG`` every SQL query of a request is kept.
* A shared cache backend (Redis, Memcached, the database) for
  ``GentelellaSettings`` and the feature flags, instead of one local-memory
  cache per worker.

The menus cost three queries per page whatever their size (see
:doc:`menus`), and forms that list ``Permission`` rows load their content
types with them.

Databases
-----------------

The suite passes on SQLite and PostgreSQL; on MySQL 8.4 a few tests assume what
the other two have. MySQL and MariaDB have no
conditional unique indexes, so Django leaves them out (``models.W036``): there
the *global* rows (those without a Site) of menu keys, settings, design pages
and flow definitions, and the open events of the alerts, are not unique in the
database. Publishing a page or a flow and importing a menu take a lock, so two
at once do not double anything; a row written by your own code is yours to
check. The query time limit (``GT_DATASOURCE_QUERY_TIMEOUT``) works on
PostgreSQL and SQLite.
