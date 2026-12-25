#include <sys/attr.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <string.h>
#include <unistd.h>

// Which volume a folder is on, by its UUID, so a drive that is connected again
// is the same one. Returns 0 unless the volume says that a file keeps its
// number and that no other file ever gets it. Of the capabilities only
// PATH_FROM_ID promises the second. How wide the numbers are, which is all that
// 64BIT_OBJECT_IDS tells, does not.
int drift_history_volume(const unsigned char *path, size_t length, uint64_t *out, size_t count) {
    char root[1024];
    if (length >= sizeof root || count != 2) return 0;
    memcpy(root, path, length);
    root[length] = 0;
    struct attrlist q = { .bitmapcount = ATTR_BIT_MAP_COUNT,
        .volattr = ATTR_VOL_INFO | ATTR_VOL_CAPABILITIES | ATTR_VOL_UUID };
    struct __attribute__((packed, aligned(4))) {
        uint32_t bytes;
        vol_capabilities_attr_t can;
        unsigned char uuid[16];
    } data = {0};
    if (getattrlist(root, &q, &data, sizeof data, 0) || data.bytes != sizeof data) return 0;
    uint32_t known = data.can.valid[VOL_CAPABILITIES_FORMAT] & data.can.capabilities[VOL_CAPABILITIES_FORMAT];
    if (!(known & VOL_CAP_FMT_PERSISTENTOBJECTIDS) || !(known & VOL_CAP_FMT_PATH_FROM_ID)) return 0;
    memcpy(out, data.uuid, 16);
    return out[0] || out[1];
}

// A folder that only this account can open. Never follows a link and never
// changes a folder of another account. Returns an errno.
int drift_private_folder(const unsigned char *path, size_t length) {
    char name[1024];
    if (length >= sizeof name) return ENAMETOOLONG;
    memcpy(name, path, length);
    name[length] = 0;
    if (mkdir(name, 0700) && errno != EEXIST) return errno;
    int fd = open(name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0) return errno;
    struct stat st;
    int rc = fstat(fd, &st) ? errno : 0;
    if (!rc && st.st_uid != geteuid()) rc = EPERM;
    if (!rc && (st.st_mode & 0777) != 0700 && fchmod(fd, 0700)) rc = errno;
    close(fd);
    return rc;
}
