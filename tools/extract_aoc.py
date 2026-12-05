"""Extract the player's add-on content (DLC) packages into the folders runtime/aoc.c mounts.

    python tools/extract_aoc.py --keys prod.keys --out <install>/aoc DLC.nsp [DLC.nsp | FOLDER ...]

Each NSP holds one add-on: a PublicData NCA whose RomFS section carries the files, and a Meta NCA naming the add-on's
title id and version. The add-on's index is the low 12 bits of its title id (010055D009F79001 -> 1); the game asks
for add-on content by that index (nn::aoc::ListAddOnContent, nn::fs::MountAddOnContent).

Every IVFC hash level of the RomFS section is checked against the level above it and the master hash, the same check
tools/bktr_merge.py makes for the game's RomFS, before any file is written. The files go to <out>/<index>/ under their
RomFS paths, through a <index>.tmp folder renamed when complete, and <out>/aoc.json records what each folder holds
(title id, version, package name, size and mtime, file count and bytes) so the installer can tell a folder is current.

Reads the packages in place; key values stay in memory. Standard library plus cryptography (tools/extract_exefs.py).
"""
import argparse
import json
import shutil
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bktr_merge import Section, check_level, ivfc_levels  # noqa: E402
from extract_exefs import (common_tickets, container_entries, content_meta, load_keys, nca_ctr_key,  # noqa: E402
                           nca_inventory, require)

BASE_TITLE = 0x010055D009F78000   # Fire Emblem: Three Houses; its add-ons are BASE_TITLE + 0x1000 + index
AOC_BASE = BASE_TITLE + 0x1000
NONE = 0xFFFFFFFF
CHUNK = 8 << 20
MANIFEST = 'aoc.json'


def packages(paths):
    """The .nsp files among paths, folders expanded (not recursively), sorted by name."""
    found = []
    for p in map(Path, paths):
        if p.is_dir():
            found += sorted(q for q in p.iterdir() if q.suffix.lower() == '.nsp' and q.is_file())
        else:
            found.append(p)
    return found


def romfs_section(hdr):
    """Index of the RomFS section of an add-on's data NCA (hierarchical-integrity RomFS, AES-CTR)."""
    found = [i for i in range(4) if struct.unpack_from('<II', hdr, 0x240 + 16 * i)[0]
             and hdr[0x400 + 512 * i + 2] == 0 and hdr[0x400 + 512 * i + 3] == 3 and hdr[0x400 + 512 * i + 4] == 3]
    require(len(found) == 1, f'Expected one RomFS section in the add-on data NCA, found {len(found)}')
    return found[0]


class AddOn:
    """One add-on package, open. title_id, version, index; files(): {path: (offset, size)} in the RomFS image."""

    def __init__(self, path, keys):
        self.path = Path(path)
        self.f = self.path.open('rb')
        _, entries = container_entries(self.f, self.path.stat().st_size)
        tickets = common_tickets(self.f, entries)
        records = nca_inventory(self.f, entries, keys)
        title, self.version = content_meta(self.f, records, keys, tickets)
        self.title_id = int(title, 16)
        self.index = self.title_id - AOC_BASE
        require(0 < self.index < 0x1000, f'{self.path.name} is not a Fire Emblem: Three Houses add-on ({title})')
        data = [(r, h) for r, h in records if r['content_type'] in (4, 5) and int(r['title_id'], 16) == self.title_id]
        require(len(data) == 1, f'{self.path.name}: expected one data NCA, found {len(data)}')
        record, hdr = data[0]
        self.section = Section(self.f, record, hdr, romfs_section(hdr), nca_ctr_key(hdr, keys, tickets))
        self.levels, self.master = ivfc_levels(self.section.fs)
        self.image_offset, self.image_size, _ = self.levels[5]

    def close(self):
        self.f.close()

    def verify(self, progress=None):
        """Every IVFC level against the one above it, the first against the master hash. progress(done, total)."""
        hashes = self.master
        for i in range(5):
            offset, size, block = self.levels[i]
            data = self.section.read(offset, size)
            check_level(data, hashes, block, i + 1)
            hashes = data
        offset, size, block = self.levels[5]
        require(CHUNK % block == 0, 'IVFC block size does not divide the read size')
        done = 0
        while done < size:
            n = min(CHUNK, size - done)
            check_level(self.section.read(offset + done, n), hashes, block, 6, done // block)
            done += n
            if progress:
                progress(done, size)

    def read(self, offset, size):
        """size bytes of the RomFS image (IVFC level 6) at offset."""
        require(0 <= offset and offset + size <= self.image_size, 'RomFS read out of bounds')
        return self.section.read(self.image_offset + offset, size)

    def files(self):
        """{path: (offset in the image, size)}. The walk is tools/romfs_reader.py RomFS.files()."""
        header = struct.unpack('<10Q', self.read(0, 80))
        require(header[0] == 80, 'RomFS header')
        dirs, entries, data = self.read(header[3], header[4]), self.read(header[7], header[8]), header[9]
        files, seen, todo = {}, set(), [(0, '')]
        while todo:
            off, parent = todo.pop()
            require(off not in seen and off + 24 <= len(dirs), 'Invalid or cyclic RomFS directory')
            seen.add(off)
            _, sibling, child, file, _, n = struct.unpack_from('<6I', dirs, off)
            part = dirs[off + 24:off + 24 + n].decode('utf-8')
            prefix = parent + part + '/' if part else parent
            if sibling != NONE:
                todo.append((sibling, parent))
            if child != NONE:
                todo.append((child, prefix))
            while file != NONE:
                require(file + 32 <= len(entries), 'Invalid RomFS file entry')
                _, nxt, at, size, _, n = struct.unpack_from('<IIQQII', entries, file)
                path = prefix + entries[file + 32:file + 32 + n].decode('utf-8')
                require(path not in files and data + at + size <= self.image_size, 'Bad RomFS file entry')
                require('..' not in path.split('/') and not path.startswith('/'), f'Unsafe RomFS path {path!r}')
                files[path] = (data + at, size)
                file = nxt
        return dict(sorted(files.items()))


def manifest(out):
    try:
        return json.loads((Path(out) / MANIFEST).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def package_id(path):
    st = Path(path).stat()
    return {'package': Path(path).name, 'size': st.st_size, 'mtime_ns': st.st_mtime_ns}


def current(out, paths):
    """True when <out> holds every package of paths as recorded and nothing else."""
    rec = manifest(out)
    have = {(e['package'], e['size'], e['mtime_ns']) for e in rec.values()}
    want = set()
    for p in packages(paths):
        i = package_id(p)
        want.add((i['package'], i['size'], i['mtime_ns']))
    return have == want and all((Path(out) / k).is_dir() for k in rec)


def extract(paths, keys_path, out, say=print, progress=None):
    """Extract every add-on package of paths into out/<index>/ and write out/aoc.json; folders of add-ons not among
    paths are removed. progress(phase, done, total, unit). Returns the manifest."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    keys = load_keys(Path(keys_path))
    old = manifest(out)
    rec = {}
    for path in packages(paths):
        a = AddOn(path, keys)
        try:
            key = str(a.index)
            ident = package_id(path)
            prev = old.get(key)
            if prev and all(prev.get(k) == v for k, v in ident.items()) and (out / key).is_dir():
                rec[key] = prev
                say(f'aoc {a.index}: {path.name} current')
                continue
            require(key not in rec, f'Two packages hold add-on {a.index}: {rec.get(key, {}).get("package")} and '
                                    f'{path.name}')
            say(f'aoc {a.index}: {path.name}, title {a.title_id:016X} v{a.version}, verifying')
            a.verify(lambda d, t: progress and progress('verify', d, t, 'bytes'))
            files = a.files()
            tmp = out / f'{key}.tmp'
            shutil.rmtree(tmp, ignore_errors=True)
            total = sum(s for _, s in files.values())
            done = 0
            for rel, (offset, size) in files.items():
                dst = tmp / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                with dst.open('wb') as w:
                    pos = 0
                    while pos < size:
                        n = min(CHUNK, size - pos)
                        w.write(a.read(offset + pos, n))
                        pos += n
                done += size
                if progress:
                    progress('files', done, total, 'bytes')
            if not files:
                tmp.mkdir(parents=True, exist_ok=True)
            shutil.rmtree(out / key, ignore_errors=True)
            tmp.rename(out / key)
            rec[key] = {'title_id': f'{a.title_id:016X}', 'version': a.version, **ident, 'files': len(files),
                        'bytes': total}
            say(f'aoc {a.index}: {len(files)} files, {total} bytes')
        finally:
            a.close()
    for stale in out.iterdir():
        if stale.is_dir() and stale.name not in rec:
            shutil.rmtree(stale, ignore_errors=True)
    (out / MANIFEST).write_text(json.dumps(rec, indent=1, sort_keys=True) + '\n', encoding='utf-8')
    return rec


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('packages', nargs='+', type=Path, help='add-on NSP files or folders of them')
    ap.add_argument('--keys', type=Path, required=True, help='prod.keys')
    ap.add_argument('--out', type=Path, required=True, help='the install folder\'s aoc/')
    args = ap.parse_args()
    try:
        rec = extract(args.packages, args.keys, args.out)
    except ValueError as e:
        sys.exit(f'extract_aoc: {e}')
    print(f'{len(rec)} add-ons in {args.out}')


if __name__ == '__main__':
    main()
