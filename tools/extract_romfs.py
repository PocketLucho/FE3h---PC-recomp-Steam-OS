"""Extract the RomFS of the game version an update brings: base RomFS merged with the update's BKTR patch.

  .venv/bin/python tools/extract_romfs.py [--config config.local.toml]

Writes build/extracted/v<update version>/romfs/romfs.bin and index.json ({status, romfs_size, romfs_sha256, files:
[{path, offset, size}]}), which tools/build_game.py turns into the runtime's RomFS index (tools/romfs_index.py). The
version folder is the one tools/extract_exefs.py wrote for that update. The merge (tools/bktr_merge.py) reads both
Program NCAs inside their packages, so it needs room only for the merged image (about 11.5 GiB for FE3H 1.2.0).

Adapted from totk-pc-recomp tools/extract.py merge_update_romfs() @ c944f9f94520874f2a669add30dd08d29ee9f7b5 (MIT,
Copyright (c) 2026 Valiantsin Dzerakh). index_romfs() follows MacNativeGames games/totk/scripts/extract_romfs.py
@ b75be8cfa704df3701e86130c8ced268e79d6b11 (MIT, Copyright (c) 2026 MacNativeGames contributors), as vendored by
totk-pc-recomp. Changes: the merge is tools/bktr_merge.py instead of hactool on copied NCAs, no TotK hash list (the
merged image is verified by its six IVFC levels and recorded by its SHA-256), our extract_exefs.program_nca() with the
title id taken from the package, and the output folder named after the update's CNMT version.

Key values stay in memory, never in arguments, files or output.
"""
import argparse
import hashlib
import json
import shutil
import struct
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
from extract_exefs import (common_tickets, container_entries, content_meta, load_keys, nca_inventory,  # noqa: E402
                           nca_ctr_key, program_nca, read_at, require)
import bktr_merge  # noqa: E402


def say(message):
    print(message, flush=True)


def index_romfs(path):
    """[{path, offset, size}] of a RomFS image, sorted by path."""
    with path.open('rb') as f:
        h = struct.unpack('<10Q', read_at(f, 0, 80))
        require(h[0] == 80, 'RomFS header')
        length = path.stat().st_size
        for off, size in ((h[1], h[2]), (h[3], h[4]), (h[5], h[6]), (h[7], h[8])):
            require(off + size <= length, 'RomFS table bounds')
        dirs, entries = read_at(f, h[3], h[4]), read_at(f, h[7], h[8])
    files, seen_dirs, seen_files, paths, todo = [], set(), set(), set(), [(0, '')]

    def name(table, off, n):
        require(off + n <= len(table), 'Name bounds')
        s = table[off:off + n].decode('utf-8')
        require(s not in ('.', '..') and '/' not in s and '\\' not in s and '\0' not in s, 'Unsafe path')
        return s

    while todo:
        off, parent = todo.pop()
        require(off not in seen_dirs and off + 24 <= len(dirs), 'Invalid or cyclic directory')
        seen_dirs.add(off)
        _, sibling, child, file, _, n = struct.unpack_from('<6I', dirs, off)
        part = name(dirs, off + 24, n)
        prefix = parent + part + '/' if part else parent
        if sibling != 0xFFFFFFFF:
            todo.append((sibling, parent))
        if child != 0xFFFFFFFF:
            todo.append((child, prefix))
        while file != 0xFFFFFFFF:
            require(file not in seen_files and file + 32 <= len(entries), 'Invalid or cyclic file')
            seen_files.add(file)
            _, next_file, data, size, _, n = struct.unpack_from('<IIQQII', entries, file)
            filename = prefix + name(entries, file + 32, n)
            require(filename not in paths and h[9] + data + size <= length, 'Duplicate or out-of-bounds file')
            paths.add(filename)
            files.append({'path': filename, 'offset': h[9] + data, 'size': size})
            file = next_file
    return sorted(files, key=lambda item: item['path'])


def sha256(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def program_ncas(base, update, keys_path):
    """(tickets, update version, [(source, record, header)] of the base and the update Program NCA)."""
    keys = load_keys(keys_path)
    tickets, inputs, version = {}, [], None
    for source, is_update in ((base, False), (update, True)):
        with source.open('rb') as f:
            kind, entries = container_entries(f, source.stat().st_size)
            require(not is_update or kind == 'nsp', 'Update must be an NSP')
            for rights, key in common_tickets(f, entries).items():
                require(tickets.get(rights, key) == key, 'Conflicting common tickets')
                tickets[rights] = key
            records = nca_inventory(f, entries, keys)
            title = inputs[0][1]['title_id'] if inputs else None
            record, header = program_nca(records, update=is_update, title_id=title)
            rights = header[0x230:0x240]
            require(rights == bytes(16) or rights in tickets, 'Missing common ticket')
            if is_update:
                _, version = content_meta(f, records, keys, tickets)
            inputs.append((source, record, header))
    return tickets, version, inputs


def merge(base, update, keys_path, extracted, logs, out=None, phase=None):
    """out: the romfs folder to write (default extracted/v<version>/romfs). phase(name): 'merge', 'index'
    (tools/extract.py, for the installer's progress)."""
    tickets, version, inputs = program_ncas(base, update, keys_path)
    output = Path(out) if out else extracted / f'v{version}' / 'romfs'
    phase = phase or (lambda name: None)
    if (output / 'index.json').is_file() and (output / 'romfs.bin').is_file():
        say(f'{output}: already extracted')
        return output
    if output.exists():
        shutil.rmtree(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    keys = load_keys(keys_path)
    (base, base_record, base_hdr), (update, update_record, update_hdr) = inputs
    base_key, update_key = (nca_ctr_key(h, keys, tickets) for h in (base_hdr, update_hdr))
    del keys
    need = base_record['size'] + update_record['size']   # the merged image is at most the base plus the patch
    free = shutil.disk_usage(output.parent).free
    require(free > need, f'Need {need / (1 << 30):.0f} GiB free in {output.parent}, have {free / (1 << 30):.0f}')
    log_path = logs / f'merge_romfs-v{version}.log'
    with tempfile.TemporaryDirectory(prefix='update-merge-', dir=output.parent) as tmp:
        tmp = Path(tmp)
        result = tmp / 'result'
        result.mkdir()
        image = result / 'romfs.bin'
        say('  merging the update into the base RomFS (in place, no NCA copies)')
        phase('merge')
        with base.open('rb') as fb, update.open('rb') as fu, image.open('wb') as out:
            size, digest = bktr_merge.merge(fb, base_record, base_hdr, base_key, fu, update_record, update_hdr,
                                            update_key, out)
        del base_key, update_key
        log_path.write_text(f'merged {size} bytes, sha256 {digest}; all six IVFC levels verified\n', encoding='utf-8')
        say('  indexing the merged image')
        phase('index')
        files = index_romfs(image)
        report = {'status': 'pass', 'version': version, 'romfs_size': size,
                  'romfs_sha256': digest, 'files': files,
                  'integrity': 'BKTR merge by tools/bktr_merge.py; all six IVFC levels verified'}
        (result / 'index.json').write_text(json.dumps(report, indent=2) + '\n')
        result.rename(output)
    return output


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--config', type=Path, default=ROOT / 'config.local.toml')
    args = ap.parse_args()
    config = tomllib.loads(args.config.read_text(encoding='utf-8'))
    base, keys = Path(config['input']['base']), Path(config['input']['keys'])
    updates = [Path(u) for u in config['input'].get('updates', [])]
    require(updates, 'input.updates is empty: the base RomFS alone is read by tools/romfs_reader.py')
    work = ROOT / config.get('work', {}).get('dir', 'build')
    extracted, logs = work / 'extracted', work / 'logs'
    logs.mkdir(parents=True, exist_ok=True)
    for update in updates:
        say(f'Update {update.name}')
        out = merge(base, update, keys, extracted, logs)
        report = json.loads((out / 'index.json').read_text())
        say(f'  RomFS v{report["version"]}: {report["romfs_size"]:,} bytes, {len(report["files"]):,} files')


if __name__ == '__main__':
    try:
        main()
    except ValueError as error:
        sys.exit(f'error: {error}')
