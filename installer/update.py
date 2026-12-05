"""FE3H: the setup's own updates, from the GitHub releases of the fork this project is published in.

    python -m installer.update --check                  print the newest release as JSON and whether it is newer
    python -m installer.update --apply [--dest DIR]     download and unpack it, then open its setup window on DIR

A release carries the setup for each system as an asset: FE3H-Setup-<version>-windows.zip (the release folder of
docs/installer.md) and FE3H-Setup-<version>-x86_64.AppImage. The zip is unpacked beside the running release folder as
FE3H-Setup-<version>/ and the AppImage saved beside the running one; the old one is left in place. The new setup then
opens on the install folder, where it rebuilds what the new release changes (update mode, docs/installer.md).

The download is checked against the SHA-256 digest GitHub lists for the asset when it gives one. Nothing is sent but
the request for the release list and the download itself.

write_launch_file() leaves fe3h-setup.txt in the install folder: the command that opens this setup again, which the
game's "Check for updates" row runs (runtime/ui/menu.cpp tab_menu).
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

REPO = 'PocketLucho/FE3h---PC-recomp-Steam-OS'
LATEST = f'https://api.github.com/repos/{REPO}/releases/latest'
AGENT = 'FE3H-Setup-updater'
LAUNCH_FILE = 'fe3h-setup.txt'
CHUNK = 1 << 20


def version_tuple(text):
    """(major, minor, patch) of '0.3.0', 'v0.3.0' or '0.2.0+47ef991'; None when there is none."""
    m = re.match(r'v?(\d+)\.(\d+)\.(\d+)', (text or '').strip())
    return tuple(int(x) for x in m.groups()) if m else None


def is_newer(latest, current):
    a, b = version_tuple(latest), version_tuple(current)
    return bool(a and (b is None or a > b))


def _context():
    ctx = ssl.create_default_context()
    try:   # a bundled Python on Linux may not find the system's certificates on its own
        import certifi
        ctx.load_verify_locations(certifi.where())
    except Exception:
        pass
    return ctx


def _open(url, timeout):
    req = urllib.request.Request(url, headers={'User-Agent': AGENT, 'Accept': 'application/vnd.github+json'})
    return urllib.request.urlopen(req, timeout=timeout, context=_context())


def pick_asset(assets, system=None):
    """The asset of this system among a release's assets, or None."""
    system = system or ('windows' if os.name == 'nt' else 'linux')
    for a in assets:
        name = a.get('name', '')
        if system == 'windows' and name.lower().endswith('.zip') and 'linux' not in name.lower():
            return a
        if system == 'linux' and name.endswith('.AppImage'):
            return a
    return None


def latest(timeout=15):
    """The newest published release: {'version', 'tag', 'page', 'asset': {'name', 'url', 'size', 'sha256'} or None}.
    None when the repository has no release yet. Raises OSError (no network, GitHub refused) or ValueError."""
    try:
        with _open(LATEST, timeout) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise
    asset = pick_asset(data.get('assets') or [])
    if asset:
        digest = asset.get('digest') or ''
        asset = {'name': asset['name'], 'url': asset['browser_download_url'], 'size': asset.get('size', 0),
                 'sha256': digest[7:].lower() if digest.startswith('sha256:') else None}
    tag = data.get('tag_name', '')
    return {'version': tag.lstrip('v'), 'tag': tag, 'page': data.get('html_url', ''), 'asset': asset}


def download(asset, folder, progress=None, timeout=30):
    """The asset into folder (through a .part file); checks its SHA-256 when GitHub gave one. Returns the path."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / asset['name']
    part = out.with_name(out.name + '.part')
    h = hashlib.sha256()
    done = 0
    with _open(asset['url'], timeout) as r, part.open('wb') as f:
        total = int(r.headers.get('Content-Length') or asset.get('size') or 0)
        while True:
            b = r.read(CHUNK)
            if not b:
                break
            f.write(b)
            h.update(b)
            done += len(b)
            if progress:
                progress(done, total)
    if asset.get('sha256') and h.hexdigest() != asset['sha256']:
        part.unlink(missing_ok=True)
        raise ValueError(f'{asset["name"]}: the download does not match the checksum GitHub lists')
    os.replace(part, out)
    return out


def unpack(package, version, release_root):
    """The downloaded package made ready to run; returns the command that opens its setup window and its folder."""
    package, release_root = Path(package), Path(release_root)
    if package.suffix == '.AppImage':
        package.chmod(0o755)
        return [str(package)], package.parent
    target = release_root.parent / f'FE3H-Setup-{version}'
    tmp = target.with_name(target.name + '.tmp')
    shutil.rmtree(tmp, ignore_errors=True)
    with zipfile.ZipFile(package) as z:
        for name in z.namelist():   # nothing may land outside the folder
            if name.startswith(('/', '\\')) or '..' in Path(name).parts or ':' in name:
                raise ValueError(f'{package.name}: unsafe path {name!r}')
        z.extractall(tmp)
    inner = [p for p in tmp.iterdir()]
    src = inner[0] if len(inner) == 1 and inner[0].is_dir() else tmp   # a zip with one top folder
    shutil.rmtree(target, ignore_errors=True)
    os.replace(src, target)
    shutil.rmtree(tmp, ignore_errors=True)
    package.unlink(missing_ok=True)
    pythonw = target / 'python' / 'pythonw.exe'
    if not pythonw.is_file():
        raise ValueError(f'{package.name}: no python/pythonw.exe in the release')
    return [str(pythonw), '-m', 'installer.gui'], target


def setup_command(layout):
    """The command that opens this setup's window, and the folder to run it in."""
    appimage = os.environ.get('APPIMAGE')
    if appimage:
        return [appimage], Path(appimage).parent
    py = Path(getattr(layout, 'python', None) or sys.executable)
    if os.name == 'nt' and (py.parent / 'pythonw.exe').is_file():
        py = py.parent / 'pythonw.exe'
    root = getattr(layout, 'root', None) or Path(__file__).resolve().parent.parent
    return [str(py), '-m', 'installer.gui'], Path(root)


def write_launch_file(dest, layout):
    """fe3h-setup.txt in the install folder: 'cwd=' the folder, then one 'arg=' line per argument."""
    cmd, cwd = setup_command(layout)
    lines = ['# Written by the setup: the command that opens it again. The game\'s "Check for updates" row runs it.',
             f'cwd={cwd}'] + [f'arg={a}' for a in cmd]
    (Path(dest) / LAUNCH_FILE).write_text('\n'.join(lines) + '\n', encoding='utf-8')


def launch(cmd, cwd, dest=None):
    """Start the setup window detached, on the install folder dest."""
    args = list(cmd) + (['--dest', str(dest)] if dest else [])
    kw = {'cwd': str(cwd), 'stdin': subprocess.DEVNULL, 'stdout': subprocess.DEVNULL, 'stderr': subprocess.DEVNULL}
    if os.name == 'nt':
        kw['creationflags'] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kw['start_new_session'] = True
    subprocess.Popen(args, **kw)


def main(argv=None):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from installer import layout as layouts
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--dest', type=Path)
    ap.add_argument('--root', type=Path)
    args = ap.parse_args(argv)
    layout = layouts.find(args.root)
    info = latest()
    newer = bool(info and is_newer(info['version'], layout.release))
    print(json.dumps({'current': layout.release, 'latest': info, 'newer': newer}))
    if not args.apply or not newer:
        return 0
    if not info['asset']:
        sys.exit('the newest release has no package for this system')
    pkg = download(info['asset'], Path(layout.root).parent,
                   lambda d, t: print(f'\r{d >> 20} / {t >> 20} MiB', end='', file=sys.stderr))
    cmd, cwd = unpack(pkg, info['version'], layout.root)
    launch(cmd, cwd, args.dest)
    return 0


if __name__ == '__main__':
    sys.exit(main())
