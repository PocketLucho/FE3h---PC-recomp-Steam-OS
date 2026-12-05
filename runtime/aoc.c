// Add-on content (DLC) for FE3H, written for this project: the add-ons the setup extracted (tools/extract_aoc.py) are
// listed to the game and mounted read-only as host folders, in place of the aoc:u service and the add-on RomFS.
//
// Folder: FE3H_AOC, else aoc/ beside the RomFS folder (the install folder's aoc/). Each add-on is <folder>/<index>/,
// index = the low 12 bits of its title id (Cindered Shadows 010055D009F79001 -> 1), holding its RomFS files.
//
// What FE3H calls (its main imports): nn::aoc::CountAddOnContent, nn::aoc::ListAddOnContent,
// nn::fs::QueryMountAddOnContentCacheSize and nn::fs::MountAddOnContent; the files are then read through the usual
// nn::fs calls on "<mount>:/...", which fs_host.c serves from the folder (fs_mount_aoc).
#include <stdio.h>
#include <string.h>

#include "cfg.h"
#include "fs.h"
#include "host.h"
#include "platform/platform.h"

#define AOC_MAX 64   // FE3H has six add-ons, indices 1 to 6

static PlatMutex lock = PLAT_MUTEX_INIT;
static int scanned, count, indices[AOC_MAX];
static char root[PLAT_PATH_MAX];

// The add-on folder and the indices it holds, sorted; once.
static void scan(void) {
    plat_mutex_lock(&lock);
    if (!scanned) {
        scanned = 1;
        const char *e = cfg_get("FE3H_AOC");
        const char *romfs = rt_config()->romfs;
        if (e && *e) snprintf(root, sizeof root, "%s", e);
        else if (romfs && *romfs) {
            snprintf(root, sizeof root, "%s", romfs);
            size_t n = strlen(root);
            while (n > 1 && (root[n - 1] == '/' || root[n - 1] == '\\')) root[--n] = 0;
            char *cut = plat_last_sep(root);
            if (cut) snprintf(cut + 1, sizeof root - (size_t)(cut + 1 - root), "aoc");
            else snprintf(root, sizeof root, "aoc");
        }
        char dir[PLAT_PATH_MAX + 16];
        for (int i = 1; i < 0x1000 && count < AOC_MAX && root[0]; i++) {
            snprintf(dir, sizeof dir, "%s/%d", root, i);
            if (plat_fs_kind(dir) == PLAT_FS_DIR) indices[count++] = i;
        }
        rt_log("aoc: %d add-ons in %s", count, root[0] ? root : "(no folder)");
    }
    plat_mutex_unlock(&lock);
}

// int nn::aoc::CountAddOnContent()
static void ov_aoc_count(Cpu *c) {
    scan();
    ret_x(c, (uint64_t)count);
}

// int nn::aoc::ListAddOnContent(AddOnContentIndex *out, int offset, int count): the indices from offset on, at most
// count of them; returns how many it wrote.
static void ov_aoc_list(Cpu *c) {
    int32_t *out = arg_p(c, 0);
    int offset = (int)arg_x(c, 1), want = (int)arg_x(c, 2);
    if (offset < 0 || want < 0) rt_fatal("aoc: ListAddOnContent range %d+%d", offset, want);
    scan();
    int n = 0;
    for (int i = offset; i < count && n < want; i++) out[n++] = indices[i];
    ret_x(c, (uint64_t)n);
}

// nn::Result nn::fs::QueryMountAddOnContentCacheSize(size_t *out, int index): the host reads the files directly.
static void ov_aoc_cache_size(Cpu *c) {
    uint64_t *out = arg_p(c, 0);
    if (out) *out = 0;
    ret_x(c, out ? 0 : FS_R_INVALID_ARGUMENT);
}

// nn::Result nn::fs::MountAddOnContent(const char *name, int index, void *cache, size_t cache_size)
static void ov_aoc_mount(Cpu *c) {
    const char *name = arg_p(c, 0);
    int index = (int)arg_x(c, 1);
    scan();
    int found = 0;
    for (int i = 0; i < count; i++) found |= indices[i] == index;
    if (!found) {
        rt_log("aoc: MountAddOnContent(\"%s\", %d): not installed", name ? name : "", index);
        ret_x(c, FS_R_TARGET_NOT_FOUND);
        return;
    }
    char dir[PLAT_PATH_MAX + 16];
    snprintf(dir, sizeof dir, "%s/%d", root, index);
    uint32_t r = fs_mount_aoc(name, dir);
    rt_log("aoc: MountAddOnContent(\"%s\", %d) -> %#x", name ? name : "", index, r);
    ret_x(c, r);
}

HOST_OVERRIDE("_ZN2nn3aoc17CountAddOnContentEv", ov_aoc_count);
HOST_OVERRIDE("_ZN2nn3aoc16ListAddOnContentEPiii", ov_aoc_list);
HOST_OVERRIDE("_ZN2nn2fs31QueryMountAddOnContentCacheSizeEPmi", ov_aoc_cache_size);
HOST_OVERRIDE("_ZN2nn2fs17MountAddOnContentEPKciPvm", ov_aoc_mount);
