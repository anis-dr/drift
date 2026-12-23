#include <sys/types.h>
#include <sys/attr.h>
#include <string.h>
#include <unistd.h>

// Darwin packs returned attributes on four-byte boundaries. Unsupported
// volumes and denied requests must remain unknown, never "exclusive".
int drift_clone_refs(int fd, const unsigned char *name, size_t len) {
    char path[1024];
    if (!len || len >= sizeof path) return -1;
    memcpy(path, name, len);
    path[len] = 0;
    struct attrlist query = {
        .bitmapcount = ATTR_BIT_MAP_COUNT, .commonattr = ATTR_CMN_RETURNED_ATTRS,
        .forkattr = ATTR_CMNEXT_CLONE_REFCNT
    };
    struct { uint32_t bytes; attribute_set_t fields; uint32_t refs; } result = {0};
    if (getattrlistat(fd, path, &query, &result, sizeof result,
                      FSOPT_NOFOLLOW | FSOPT_ATTR_CMN_EXTENDED) ||
        !(result.fields.forkattr & ATTR_CMNEXT_CLONE_REFCNT) ||
        result.bytes < sizeof result) return -1;
    return result.refs > 1;
}
