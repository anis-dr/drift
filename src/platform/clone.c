#include <sys/types.h>
#include <sys/attr.h>
#include <sys/stat.h>
#include <string.h>
#include <unistd.h>

// Both the data-fork measurements and its identity come from one no-follow
// lookup. getattrlistat packs fields on four-byte boundaries, in bitmap order.
int drift_clone_info(int fd, const unsigned char *name, size_t len,
                     uint64_t *out, size_t count) {
    char path[1024];
    if (!len || len >= sizeof path || count < 6) return -1;
    memcpy(path, name, len);
    path[len] = 0;
    struct attrlist query = {
        .bitmapcount = ATTR_BIT_MAP_COUNT,
        .commonattr = ATTR_CMN_RETURNED_ATTRS | ATTR_CMN_FILEID,
        .fileattr = ATTR_FILE_DATALENGTH | ATTR_FILE_DATAALLOCSIZE,
        .forkattr = ATTR_CMNEXT_CLONEID | ATTR_CMNEXT_EXT_FLAGS | ATTR_CMNEXT_CLONE_REFCNT
    };
    struct __attribute__((packed, aligned(4))) {
        uint32_t bytes;
        attribute_set_t fields;
        uint64_t inode, length, allocated, stream, flags;
        uint32_t refs;
    } result = {0};
    if (getattrlistat(fd, path, &query, &result, sizeof result,
                      FSOPT_NOFOLLOW | FSOPT_ATTR_CMN_EXTENDED) ||
        result.bytes != sizeof result ||
        (result.fields.commonattr & query.commonattr) != query.commonattr ||
        (result.fields.fileattr & query.fileattr) != query.fileattr ||
        (result.fields.forkattr & query.forkattr) != query.forkattr) return -1;
    out[0] = result.inode;
    out[1] = result.length;
    out[2] = result.allocated;
    out[3] = result.stream;
    out[4] = result.refs;
    out[5] = (result.flags & EF_MAY_SHARE_BLOCKS) != 0;
    return 0;
}
