"""Build the source archive and the wheel, then check both outside the checkout.

Run it from a fresh checkout, in an environment with the build backend that pyproject.toml
declares. It uses no package index, publishes nothing and leaves the checkout as it is.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import venv
import zipfile

import uv_build

ROOT = Path(__file__).resolve().parents[1]
LINKS = [sys.executable, '-B', '-m', 'unittest', 'tests.test_demo.Compatibility.test_pypi_description_links']
# With a PYTHONPATH the archive or the installation could import the checkout.
ENV = {name: value for name, value in os.environ.items() if name != 'PYTHONPATH'}


def run(step, *command, cwd):
    print(step, flush=True)
    result = subprocess.run(command, cwd=cwd, env=ENV, stdout=subprocess.PIPE, text=True)
    if result.returncode:
        raise SystemExit(f'{result.stdout}Failed: {step}')
    return result.stdout


with tempfile.TemporaryDirectory() as folder:
    out = Path(folder).resolve()
    run('README links in the checkout', *LINKS, cwd=ROOT)
    os.chdir(ROOT)
    archive = out / uv_build.build_sdist(str(out))
    wheel = out / uv_build.build_wheel(str(out))
    with tarfile.open(archive) as files:
        files.extractall(out, filter='data')
    run('README links in the source archive', *LINKS, cwd=out / archive.name.removesuffix('.tar.gz'))

    with zipfile.ZipFile(wheel) as files:
        packages = {name.split('/')[0] for name in files.namelist() if '.dist-info/' not in name}
    if packages != {'recovery_bench'}:
        raise SystemExit(f'Unexpected files in the wheel: {sorted(packages)}')
    venv.create(out / 'smoke', with_pip=True)
    run('Install the wheel without an index', out / 'smoke/bin/python', '-m', 'pip', 'install',
        '--no-deps', '--no-index', wheel, cwd=out)
    rows = json.loads(run('Demo from the installed wheel', out / 'smoke/bin/arb', 'demo', '--json', cwd=out))
    if len(rows) != 4 or any(row['verification_errors'] for row in rows):
        raise SystemExit(f'Expected four verified demo rows, got {len(rows)}')
print(f'{archive.name} and {wheel.name} are ready')
