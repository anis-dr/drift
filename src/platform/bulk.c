#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/attr.h>
#include <sys/stat.h>
#include <sys/vnode.h>
#include <unistd.h>

// FSOPT_PACK_INVAL_ATTRS keeps slots for missing values. The returned masks
// still decide which slots are usable. Directories omit the file group.
#pragma pack(push, 4)
struct common_attrs {
    uint32_t bytes;
    attribute_set_t fields;
    uint32_t error;
    attrreference_t name;
    dev_t device;
    fsobj_type_t type;
    struct timespec modified, changed;
    uint32_t mode, flags;
    uint64_t inode;
};

struct clone_attrs {
    uint64_t stream, flags;
    uint32_t refs;
};

struct file_attrs {
    uint32_t links;
    off_t allocated, length, data_allocated;
    struct clone_attrs clone;
};
#pragma pack(pop)

// BulkRow in traversal/bulk.blood. Name offsets refer to this batch only.
struct bulk_row {
    struct stat raw;
    uint64_t clone[6];
    uint32_t start, length, kind, available;
};
_Static_assert(sizeof(struct stat) == 144, "std.sys.CStat layout");
_Static_assert(sizeof(struct bulk_row) == 208, "BulkRow layout");

static const struct attrlist attributes = {
    .bitmapcount = ATTR_BIT_MAP_COUNT,
    .commonattr = ATTR_BULK_REQUIRED | ATTR_CMN_ERROR | ATTR_CMN_DEVID |
                  ATTR_CMN_OBJTYPE | ATTR_CMN_MODTIME | ATTR_CMN_CHGTIME |
                  ATTR_CMN_ACCESSMASK | ATTR_CMN_FLAGS | ATTR_CMN_FILEID,
    .fileattr = ATTR_FILE_LINKCOUNT | ATTR_FILE_ALLOCSIZE |
                ATTR_FILE_DATALENGTH | ATTR_FILE_DATAALLOCSIZE,
    .forkattr = ATTR_CMNEXT_CLONEID | ATTR_CMNEXT_EXT_FLAGS | ATTR_CMNEXT_CLONE_REFCNT
};

// Only regular files can reuse a bulk stat. Directory attributes describe
// the covered mount point or firmlink, and APFS directory link counts can
// differ from stat. Leave those and all symlinks to the no-follow lookup.
static void regular_file(struct bulk_row *row, const struct common_attrs *c,
                         const struct file_attrs *f) {
    const attrgroup_t required = ATTR_FILE_LINKCOUNT | ATTR_FILE_ALLOCSIZE | ATTR_FILE_DATALENGTH;
    if (c->fields.commonattr != attributes.commonattr || c->error ||
        (c->fields.fileattr & required) != required ||
        !S_ISREG(c->mode) || c->mode > UINT16_MAX || !f->links || f->links > UINT16_MAX ||
        (c->flags & (SF_FIRMLINK | UF_COMPRESSED)) || f->length < 0 ||
        f->allocated < 0 || f->allocated % 512) return;

    row->raw = (struct stat) {
        .st_dev = c->device, .st_ino = c->inode, .st_mode = c->mode,
        .st_nlink = f->links, .st_flags = c->flags,
        .st_mtimespec = c->modified, .st_ctimespec = c->changed,
        .st_size = f->length, .st_blocks = f->allocated / 512
    };
    row->available = 1;
    // stat charges all forks, but only the data fork can earn a clone discount.
    if (c->fields.fileattr != attributes.fileattr ||
        c->fields.forkattr != attributes.forkattr || f->data_allocated < 0) return;
    row->clone[0] = c->inode;
    row->clone[1] = f->length;
    row->clone[2] = f->data_allocated;
    row->clone[3] = f->clone.stream;
    row->clone[4] = f->clone.refs;
    row->clone[5] = (f->clone.flags & EF_MAY_SHARE_BLOCKS) != 0;
    row->available = 2;
}

// Never return a prefix if the kernel stream cannot be parsed. The caller
// can repeat the scalar listing on its original, untouched descriptor.
int drift_bulk(int fd, unsigned char *buffer, size_t size,
               struct bulk_row *rows, size_t capacity, uint64_t *stamp, size_t words) {
    const char *scalar = getenv("DRIFT_SCALAR");
    if (words != 1 || (scalar && !strcmp(scalar, "1")) || size > UINT32_MAX) return -1;
    struct attrlist query = attributes;
    int count = getattrlistbulk(fd, &query, buffer, size,
                                FSOPT_PACK_INVAL_ATTRS | FSOPT_ATTR_CMN_EXTENDED);
    if (count < 0 || (size_t)count > capacity) return -1;
    size_t offset = 0;
    for (int i = 0; i < count; ++i) {
        struct common_attrs c;
        if (size - offset < sizeof c) return -1;
        memcpy(&c, buffer + offset, sizeof c);
        const attrgroup_t identity = ATTR_BULK_REQUIRED | ATTR_CMN_OBJTYPE;
        if (c.bytes < sizeof c || c.bytes > size - offset ||
            (c.fields.commonattr & identity) != identity ||
            c.name.attr_dataoffset < 0 || c.name.attr_length < 2) return -1;
        size_t start = offsetof(struct common_attrs, name) + c.name.attr_dataoffset;
        size_t length = c.name.attr_length - 1;
        // The name is the only variable attribute. Even a NUL-terminated
        // string inside a fixed slot must never become a lookup component.
        size_t fixed = sizeof c + (c.type == VDIR ? sizeof(struct clone_attrs) : sizeof(struct file_attrs));
        if (start != fixed || start >= c.bytes || length >= c.bytes - start) return -1;
        unsigned char *name = buffer + offset + start;
        if (name[length] || memchr(name, 0, length) || memchr(name, '/', length) ||
            !strcmp((char *)name, ".") || !strcmp((char *)name, "..")) return -1;

        struct bulk_row *row = &rows[i];
        row->start = offset + start;
        row->length = length;
        row->kind = c.type == VREG ? 1 : c.type == VDIR ? 2 : c.type == VLNK ? 3 : 0;
        row->available = 0;
        if (c.type == VREG) {
            struct file_attrs f;
            memcpy(&f, buffer + offset + sizeof c, sizeof f);
            regular_file(row, &c, &f);
        }
        // A complete second enumeration can validate a leaf without
        // allocating strings, sorting or repeating detector work. Include
        // only defined fields, never kernel padding or offsets.
        if (!row->available || row->raw.st_nlink != 1 || (c.flags & SF_DATALESS) ||
            (row->raw.st_blocks && row->available != 2)) *stamp = 0;
        if (*stamp) {
            uint64_t h = *stamp;
            const uint64_t values[] = { c.inode, c.device, c.flags, c.mode,
                c.modified.tv_sec, c.modified.tv_nsec, c.changed.tv_sec, c.changed.tv_nsec,
                row->raw.st_blocks, row->raw.st_size, length };
            for (size_t j = 0; j < sizeof values / sizeof *values; ++j)
                h = (h ^ values[j]) * UINT64_C(1099511628211);
            if (row->raw.st_blocks) for (size_t j = 2; j < 6; ++j)
                h = (h ^ row->clone[j]) * UINT64_C(1099511628211);
            for (size_t j = 0; j < length; ++j)
                h = (h ^ (unsigned char)name[j]) * UINT64_C(1099511628211);
            *stamp = h;
        }
        offset += c.bytes;
    }
    return count;
}

#include <time.h>
#include <unistd.h>

uint64_t drift_ticks(void) { return clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW); }

uint64_t drift_capacity(void) {
    double load = 0;
    long cores = sysconf(_SC_NPROCESSORS_ONLN);
    if (cores < 1 || getloadavg(&load, 1) != 1) return 4;
    if (load >= cores * 2) return 2;
    return load >= cores ? 4 : 8;
}

// The caller supplies an independent no-follow cursor. A mismatching,
// unsupported or partial batch always forces the ordinary enumeration.
uint64_t drift_leaf_stamp(int fd) {
    unsigned char buffer[16384];
    struct bulk_row rows[160];
    uint64_t stamp = 1;
    size_t total = 0;
    while (stamp) {
        int n = drift_bulk(fd, buffer, sizeof buffer, rows, 160, &stamp, 1);
        if (n < 0 || (total += n) > 65536) return 0;
        if (!n) return stamp;
    }
    return 0;
}
