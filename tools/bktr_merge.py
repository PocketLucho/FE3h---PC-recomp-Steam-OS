"""Apply an update's BKTR patch to the base RomFS, reading both Program NCAs in place inside their NSP / XCI.

hactool needs each NCA as a file of its own, so tools/extract_romfs.py used to copy both Program NCAs out of their
packages first: about 12 GB of temporary copies next to the 11.5 GB merged image, more free space than many disks
have. This reads the two NCAs where they are and writes only the merged image, and it needs no hactool, so the same
code runs on Windows and Linux.

Written for this project from the behaviour of SciresM/hactool (ISC) nca.c nca_section_fread() /
nca_bktr_section_physical_fread() and bktr.c, at 1d64a83450e025622f3468c28fc4164dad2c5ef6:
- the update's BKTR section maps the patched section's virtual space onto either the base RomFS section or the
  update's own data (the relocation table, "indirect storage");
- the update's own data is AES-CTR with a per-range counter value (the subsection table, "AES-CTR-EX storage");
- both tables sit at the end of the update section, under its plain section counter.
Integrity: every block of the merged RomFS is checked against the IVFC hash level above it, read through the same
mapping, and its master hash against the superblock's; the caller also checks the image's SHA-256.
"""
import hashlib
import struct

from extract_exefs import decrypt, modes, read_at, record_offset, require

CHUNK = 8 << 20
BUCKET = 0x4000
MAGIC_BKTR = b'BKTR'


class Section:
    """An NCA section of a record inside an open package file. read(offset, size): its plaintext."""

    def __init__(self, f, record, hdr, index, key):
        start, end = struct.unpack_from('<II', hdr, 0x240 + 16 * index)
        require(start and end > start, f'NCA section {index} is empty')
        self.f, self.key = f, key
        self.base = record_offset(record)          # the NCA's first byte in the package file
        self.start, self.size = start * 512, (end - start) * 512
        self.fs = hdr[0x400 + 512 * index:0x600 + 512 * index]
        require(hashlib.sha256(self.fs).digest() == hdr[0x280 + 32 * index:0x2A0 + 32 * index],
                'FS header hash mismatch')
        self.ctr_high = self.fs[0x140:0x148][::-1][:4]   # hactool: ctx->ctr[0..3], the section counter's upper half
        self.ctr_low = struct.unpack_from('<I', self.fs, 0x140)[0]

    def read_ctr(self, offset, size, ctr_val):
        """AES-CTR plaintext of [offset, offset + size) of the section with counter value ctr_val in the IV's second
        quarter, as hactool nca_update_bktr_ctr() builds it (the plain section counter has ctr_low there)."""
        require(0 <= offset and offset + size <= self.size, 'Section read out of bounds')
        absolute = self.start + offset
        aligned = absolute & ~15
        iv = self.ctr_high + ctr_val.to_bytes(4, 'big') + (aligned >> 4).to_bytes(8, 'big')
        data = read_at(self.f, self.base + aligned, size + absolute - aligned)
        require(len(data) == size + absolute - aligned, 'Truncated NCA section')
        return decrypt(self.key, modes.CTR(iv), data)[absolute - aligned:]

    def read(self, offset, size):
        return self.read_ctr(offset, size, self.ctr_low)


def romfs_section(hdr):
    """Index of the NCA's RomFS section (hierarchical-integrity RomFS, AES-CTR)."""
    found = [i for i in range(4) if struct.unpack_from('<II', hdr, 0x240 + 16 * i)[0]
             and hdr[0x400 + 512 * i + 2] == 0 and hdr[0x400 + 512 * i + 4] == 3]
    require(len(found) == 1, f'Expected one RomFS section in the base Program NCA, found {len(found)}')
    return found[0]


def bktr_section(hdr):
    found = [i for i in range(4) if struct.unpack_from('<II', hdr, 0x240 + 16 * i)[0]
             and hdr[0x400 + 512 * i + 4] == 4]
    require(len(found) == 1, 'Expected one BKTR section in the update Program NCA')
    return found[0]


def parse_table(data, entry_size, unpack):
    """Entries of a bucket tree as hactool lays it out: a 0x4000-byte header (u32, u32 bucket count, u64 total size,
    u64 bucket start offsets) and that many 0x4000-byte buckets (u32, u32 entry count, u64 end, entries)."""
    require(len(data) >= BUCKET, 'Truncated BKTR table')
    _, buckets, total = struct.unpack_from('<IIQ', data, 0)
    require(0 < buckets <= (BUCKET - 16) // 8 and len(data) >= BUCKET * (1 + buckets), 'Invalid BKTR table')
    entries = []
    for b in range(buckets):
        at = BUCKET * (1 + b)
        _, count, _ = struct.unpack_from('<IIQ', data, at)
        require(0 < count <= (BUCKET - 16) // entry_size, 'Invalid BKTR bucket')
        entries += [unpack(data, at + 16 + i * entry_size) for i in range(count)]
    return total, entries


class Patched:
    """The update section's virtual space: base RomFS section where the relocation table says so, else update data."""

    def __init__(self, base, update):
        self.base, self.update = base, update
        fs = update.fs
        reloc_off, reloc_size, reloc_magic, _, _ = struct.unpack_from('<QQ4sII', fs, 0x100)
        sub_off, sub_size, sub_magic, _, _ = struct.unpack_from('<QQ4sII', fs, 0x120)
        require(reloc_magic == MAGIC_BKTR and sub_magic == MAGIC_BKTR, 'Update section has no BKTR tables')
        # hactool accepts trailing padding after the subsection table (tools/hactool/portable.patch)
        require(reloc_off + reloc_size == sub_off and sub_off + sub_size <= update.size
                and (update.size - sub_off - sub_size) % 0x200 == 0, 'Invalid BKTR layout')
        self.total, relocs = parse_table(update.read(reloc_off, reloc_size), 20,
                                         lambda d, o: struct.unpack_from('<QQI', d, o))
        sub_total, subs = parse_table(update.read(sub_off, sub_size), 16,
                                      lambda d, o: (struct.unpack_from('<Q', d, o)[0], struct.unpack_from('<I', d, o + 12)[0]))
        require(sub_total == sub_off, 'BKTR subsection table does not cover the patch data')
        require(relocs[0][0] == 0 and all(a[0] < b[0] for a, b in zip(relocs, relocs[1:])), 'Unsorted BKTR relocations')
        require(subs[0][0] == 0 and all(a[0] < b[0] for a, b in zip(subs, subs[1:])), 'Unsorted BKTR subsections')
        self.relocs = relocs + [(self.total, 0, 0)]
        # past the last patch range: the tables themselves, under the plain section counter (hactool's fake entries)
        self.subs = subs + [(reloc_off, update.ctr_low), (update.size, 0)]
        self.reloc_starts = [r[0] for r in self.relocs]
        self.sub_starts = [s[0] for s in self.subs]

    @staticmethod
    def find(starts, offset):
        lo, hi = 0, len(starts) - 1
        while lo < hi:                      # last start <= offset
            mid = (lo + hi + 1) // 2
            if starts[mid] <= offset:
                lo = mid
            else:
                hi = mid - 1
        return lo

    def read_patch(self, offset, size):
        out = []
        while size:
            i = self.find(self.sub_starts, offset)
            require(i + 1 < len(self.subs), 'Patch read past the BKTR section')
            n = min(size, self.subs[i + 1][0] - offset)
            out.append(self.update.read_ctr(offset, n, self.subs[i][1]))
            offset += n
            size -= n
        return b''.join(out)

    def read(self, offset, size):
        require(0 <= offset and offset + size <= self.total, 'Patched read out of bounds')
        out = []
        while size:
            i = self.find(self.reloc_starts, offset)
            virt, phys, is_patch = self.relocs[i]
            n = min(size, self.relocs[i + 1][0] - offset)
            at = phys + offset - virt
            out.append(self.read_patch(at, n) if is_patch else self.base.read(at, n))
            offset += n
            size -= n
        return b''.join(out)


def ivfc_levels(fs):
    """[(offset, size, block size)] of the six IVFC levels in the patched space, and the master hash."""
    magic, _, master_size, count = struct.unpack_from('<4sIII', fs, 0x8)
    require(magic == b'IVFC' and count == 7 and master_size == 32, 'Unsupported IVFC header in the update section')
    levels = []
    for i in range(6):
        offset, size, block = struct.unpack_from('<QQI', fs, 0x18 + 24 * i)
        require(block < 32, 'Invalid IVFC block size')
        levels.append((offset, size, 1 << block))
    return levels, fs[0xC8:0xE8]


def check_level(data, hashes, block, name, first=0):
    """Each block of data against its SHA-256 in hashes; the last block is hashed zero-padded, as written."""
    for i, pos in enumerate(range(0, len(data), block), first):
        piece = data[pos:pos + block]
        if len(piece) < block:
            piece += bytes(block - len(piece))
        require(hashlib.sha256(piece).digest() == hashes[i * 32:(i + 1) * 32], f'IVFC level {name} block {i} failed')


def merge(f_base, base_record, base_hdr, base_key, f_update, update_record, update_hdr, update_key, out_file,
          progress=None):
    """Writes the merged RomFS (the patched section's last IVFC level) to out_file, an open binary file. progress(n):
    bytes written so far. Returns (size, SHA-256 hex)."""
    base = Section(f_base, base_record, base_hdr, romfs_section(base_hdr), base_key)
    update = Section(f_update, update_record, update_hdr, bktr_section(update_hdr), update_key)
    patched = Patched(base, update)
    levels, master = ivfc_levels(update.fs)
    # the five hash levels are small (tens of MB): read and check them top down
    hashes = master
    for i in range(5):
        offset, size, block = levels[i]
        data = patched.read(offset, size)
        check_level(data, hashes, block, i + 1)
        hashes = data
    offset, size, block = levels[5]
    require(CHUNK % block == 0, 'IVFC block size does not divide the read size')
    digest, done = hashlib.sha256(), 0
    while done < size:
        n = min(CHUNK, size - done)
        data = patched.read(offset + done, n)
        check_level(data, hashes, block, 6, done // block)
        out_file.write(data)
        digest.update(data)
        done += n
        if progress:
            progress(done)
    return size, digest.hexdigest()
