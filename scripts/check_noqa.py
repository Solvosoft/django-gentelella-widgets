"""Check that every ``noqa: PLC0415`` says why the import is local.

Ruff accepts the suppression without a reason, so this is the part of the rule it
cannot enforce. Usage: ``python scripts/check_noqa.py [path ...]``.
"""

import io
import re
import sys
import tokenize
from pathlib import Path

REASONS = {
    'optional dependency': 'the package comes with an extra',
    'optional app': 'the app may not be in INSTALLED_APPS',
    'circular': 'the imported module imports this one',
    'app registry': 'it needs the app registry to be ready',
    'startup memory': 'it costs memory only some processes need',
}
NOQA = re.compile(r'#\s*noqa:\s*[A-Z0-9, ]*\bPLC0415\b(?P<rest>.*)')
REASON = re.compile(r'\s*--\s*(?P<reason>%s)\s*(?:[,;:].*)?$' % '|'.join(REASONS))


def check_source(source, name):
    """Return the ``path:line: message`` problems of one module's source."""
    problems = []
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type != tokenize.COMMENT:
            continue
        match = NOQA.search(token.string)
        if match and not REASON.match(match['rest']):
            problems.append('%s:%d: PLC0415 needs a reason: # noqa: PLC0415 -- <%s>' % (
                name, token.start[0], ' | '.join(REASONS)))
    return problems


def main(paths):
    """Check the Python files under ``paths``; return the exit status."""
    problems = []
    for root in map(Path, paths):
        files = [root] if root.is_file() else sorted(root.rglob('*.py'))
        for path in files:
            problems += check_source(path.read_text(encoding='utf-8'), path)
    print('\n'.join(problems) or 'noqa reasons: ok')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:] or ['djgentelella', 'demo']))
