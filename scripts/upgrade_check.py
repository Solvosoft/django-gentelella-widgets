"""Upgrade the demo from a released version to this checkout, with work in progress.

    python scripts/upgrade_check.py [--from v0.8.0]

SQLite, in two git worktrees of a temporary directory: the old one migrates, loads the
demo and leaves flows, tasks, pages and a menu open; this one migrates over the same
database and goes on with them. Run it from the repository with its environment; not
shipped. Uncommitted changes are not in it.
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

BEFORE = """
import json
from django.contrib.contenttypes.models import ContentType
from django.contrib.auth.models import User
from djgentelella.designs.models import Page
from djgentelella.flows.models import FlowInstance, Task
from djgentelella.models import MenuItem, Notification, Trash
from django.contrib.admin.models import LogEntry
from djgentelella.history.utils import add_log
user = User.objects.filter(username='ana').first() or User.objects.first()
add_log(user, user, 2, change_message='before', extra={'k': 'v'})
counts = {model._meta.label: model.objects.count() for model in (
    Page, FlowInstance, Task, MenuItem, Notification, Trash, LogEntry, User)}
print('COUNTS ' + json.dumps(counts))
"""

AFTER = """
import json, os
from django.apps import apps
from django.contrib.auth.models import User
from django.test import Client, override_settings
from djgentelella.designs import engine
from djgentelella.designs.models import Page
from djgentelella.flows.base import flow_for_instance
from djgentelella.flows.models import FlowInstance

def check(what, ok, detail=''):
    print(('OK   ' if ok else 'FAIL ') + what, detail if not ok else '')

for label, count in json.loads(os.environ['COUNTS']).items():
    found = apps.get_model(label).objects.count()
    check('rows of ' + label, found == count, '%s -> %s' % (count, found))

broken = [(page.path, [str(error) for error in errors][:2])
          for page in Page.objects.filter(is_published=True)
          for _resolved, errors in [engine.resolve_page(page)] if errors]
check('every published page resolves', not broken, broken)

boss, _new = User.objects.get_or_create(username='upgrade_boss', defaults={
    'is_superuser': True, 'is_staff': True})
moved, tried = 0, 0
for instance in FlowInstance.objects.filter(status='running'):
    flow = flow_for_instance(instance)
    obj = instance.content_object
    if obj is None:
        continue
    tried += 1
    for transition in flow.available_transitions(obj, boss):
        if transition.form is not None:
            continue
        try:
            flow.run(obj, transition.name, boss)
        except Exception as error:
            check('transition %s of %s' % (transition.name, flow), False, repr(error))
        else:
            moved += 1
        break
check('open flows go on', tried and moved, '%d of %d' % (moved, tried))

with override_settings(ALLOWED_HOSTS=['*']):
    client = Client(raise_request_exception=False)
    client.force_login(boss)
    for url in ['/', '/tasks/', '/gt-lovs/', '/translations/'] + [
            '/designs/' + page.path for page in Page.objects.filter(
                is_published=True, document__meta__parent__isnull=True)]:
        status = client.get(url, follow=True).status_code
        check('GET ' + url, status < 500, status)
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--from', dest='old', default='v0.8.0')
    options = parser.parse_args()
    top = Path(tempfile.mkdtemp(prefix='gt_upgrade_'))
    trees = {'old': options.old, 'new': 'HEAD'}

    def run(tree, *args, **env):
        result = subprocess.run(
            [sys.executable, 'manage.py', *args], cwd=top / tree / 'demo',
            capture_output=True, text=True, env={**os.environ, **env})
        if result.returncode:
            print(result.stdout[-3000:], result.stderr[-3000:])
            raise SystemExit('%s: %s failed' % (tree, ' '.join(args)))
        return result.stdout

    try:
        for name, ref in trees.items():
            subprocess.run(['git', 'worktree', 'add', '--detach', str(top / name), ref],
                           cwd=ROOT, check=True, capture_output=True)
        run('old', 'migrate', '-v', '0')
        run('old', 'createdemo')
        run('old', 'demomenu')
        out = run('old', 'shell', '-c', BEFORE)
        counts = out.rpartition('COUNTS ')[2].strip().splitlines()[0]
        shutil.copy(top / 'old/demo/db.sqlite3', top / 'new/demo/db.sqlite3')
        media = top / 'old/demo/media'
        if media.exists():
            shutil.copytree(media, top / 'new/demo/media', dirs_exist_ok=True)
        run('new', 'check')
        run('new', 'makemigrations', '--check', '--dry-run')
        run('new', 'migrate', '-v', '0')
        run('new', 'migrate', '-v', '0')
        out = run('new', 'shell', '-c', AFTER, COUNTS=counts)
        print(out)
        return 1 if 'FAIL ' in out else 0
    finally:
        for name in trees:
            subprocess.run(['git', 'worktree', 'remove', '--force', str(top / name)],
                           cwd=ROOT, capture_output=True)
        shutil.rmtree(top, ignore_errors=True)


if __name__ == '__main__':
    raise SystemExit(main())
