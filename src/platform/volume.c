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

// Point-in-time host statistics. No process list, logging or background work.
#include <mach/mach.h>
#include <stdlib.h>
#include <sys/sysctl.h>
#include <time.h>

int drift_system_reading(uint64_t *out, size_t count) {
    if (count != 7) return 0;
    long cores = sysconf(_SC_NPROCESSORS_ONLN);
    long page = sysconf(_SC_PAGESIZE);
    double load;
    size_t length = sizeof(uint64_t);
    if (cores <= 0 || page <= 0 || getloadavg(&load, 1) != 1 || load < 0 ||
        sysctlbyname("hw.memsize", out, &length, NULL, 0) || length != sizeof(uint64_t)) return 0;
    vm_statistics64_data_t vm = {0};
    mach_msg_type_number_t size = HOST_VM_INFO64_COUNT;
    mach_port_t host = mach_host_self();
    kern_return_t result = host_statistics64(host, HOST_VM_INFO64, (host_info64_t)&vm, &size);
    mach_port_deallocate(mach_task_self(), host);
    if (result != KERN_SUCCESS || size < HOST_VM_INFO64_COUNT) return 0;
    out[1] = (uint64_t)vm.wire_count * page;
    out[2] = (uint64_t)vm.compressor_page_count * page;
    out[3] = cores;
    out[4] = (uint64_t)(load * 100.0 + 0.5);
    out[5] = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) / 1000000000;
    // Memory that apps hold, without what macOS can drop at once.
    uint64_t apps = vm.internal_page_count > vm.purgeable_count ? vm.internal_page_count - vm.purgeable_count : 0;
    out[6] = apps * page;
    return 1;
}
