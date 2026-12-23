#include <sys/attr.h>
#include <sys/mount.h>
#include <string.h>
#include <stdint.h>
#include <unistd.h>

// On APFS, other volumes share the container. Their usage must not be
// attributed to the selected volume by subtracting available from total.
int drift_volume(const unsigned char *path, size_t length, uint64_t *out, size_t count) {
    char root[1024];
    if (length >= sizeof root || count != 5) return 0;
    memcpy(root, path, length);
    root[length] = 0;
    struct statfs fs;
    if (statfs(root, &fs) || !fs.f_bsize || fs.f_blocks > INT64_MAX / fs.f_bsize ||
        fs.f_bfree > fs.f_blocks || fs.f_bavail > fs.f_blocks) return 0;
    out[0] = fs.f_blocks * fs.f_bsize;
    out[1] = (fs.f_blocks - fs.f_bfree) * fs.f_bsize;
    out[2] = fs.f_bavail * fs.f_bsize;
    struct attrlist q = { .bitmapcount = ATTR_BIT_MAP_COUNT,
        .commonattr = ATTR_CMN_RETURNED_ATTRS, .volattr = ATTR_VOL_INFO | ATTR_VOL_UUID | ATTR_VOL_SPACEUSED };
    struct {
        uint32_t length;
        attribute_set_t fields;
        unsigned char attributes[24];
    } data = {0};
    if (getattrlist(root, &q, &data, sizeof data, 0)) return 1;
    // Darwin returns SPACEUSED before UUID and omits unsupported fields.
    size_t offset = 0;
    if (data.fields.volattr & ATTR_VOL_SPACEUSED) {
        uint64_t used;
        memcpy(&used, data.attributes, sizeof used);
        if (used <= out[0]) out[1] = used;
        offset += sizeof used;
    }
    if (data.fields.volattr & ATTR_VOL_UUID)
        memcpy(&out[3], data.attributes + offset, 16);
    return 1;
}
