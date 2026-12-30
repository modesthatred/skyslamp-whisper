"""Version hygiene: one version everywhere, documented in CHANGELOG.

A published change must bump APP_VERSION (SemVer), add a CHANGELOG section and
keep the installer default and release workflow default in sync.
"""
import os
import re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


def _app_version():
    m = re.search(r"^APP_VERSION\s*=\s*'([^']+)'", _read('src', 'utils.py'), re.M)
    assert m, 'APP_VERSION not found in src/utils.py'
    return m.group(1)


def test_version_is_semver():
    assert re.fullmatch(r'\d+\.\d+\.\d+', _app_version())


def test_changelog_documents_current_version():
    v = _app_version()
    assert re.search(rf'^## \[{re.escape(v)}\]', _read('CHANGELOG.md'), re.M), \
        f'CHANGELOG.md has no section for {v}'


def test_installer_default_version_matches():
    iss = _read('installer', 'SkyslampWhisper.iss')
    m = re.search(r'#define AppVersion "([^"]+)"', iss)
    assert m and m.group(1) == _app_version()


def test_release_workflow_default_tag_matches():
    yml = _read('.github', 'workflows', 'release.yml')
    m = re.search(r'default:\s*"v([^"]+)"', yml)
    assert m and m.group(1) == _app_version()


def test_installer_script_contract():
    iss = _read('installer', 'SkyslampWhisper.iss')
    assert 'OutputBaseFilename=SkyslampWhisper-{#AppVersion}-win-x64-setup' in iss
    # Standard machine-wide install: Program Files + UAC (+ modify rights for the app folder).
    assert 'PrivilegesRequired=admin' in iss
    assert 'DefaultDirName={autopf}\\SkyslampWhisper' in iss
    assert 'Permissions: users-modify' in iss
    assert 'icacls.exe' in iss
    assert 'onlyifdoesntexist uninsneveruninstall' in iss
    assert 'SkyslampWhisper.exe' in iss
    assert 'DestDir: "{app}"' in iss


def test_linux_packaging_present():
    for rel in ('scripts/build_linux.sh', 'packaging/linux/install.sh',
                'packaging/linux/uninstall.sh'):
        assert os.path.isfile(os.path.join(ROOT, *rel.split('/'))), rel
    build = _read('scripts', 'build_linux.sh')
    assert '--bundle-model' in build and 'linux-x64-' in build
    install = _read('packaging', 'linux', 'install.sh')
    assert 'opt/SkyslampWhisper' in install and 'skyslamp-whisper.desktop' in install


def test_linux_jobs_present_in_workflows():
    rel = _read('.github', 'workflows', 'release.yml')
    ci = _read('.github', 'workflows', 'ci.yml')
    for text in (rel, ci):
        assert 'build_linux.sh' in text and 'ubuntu-' in text
