#include <libproc.h>
#include <stdint.h>
#include <sys/resource.h>

// Keep Darwin's versioned structure layout on the C side of the ABI.
int drift_usage(int pid, uint64_t *out, size_t count) {
    struct rusage_info_v2 stats = {0};
    if (count != 2 || pid <= 0 ||
        proc_pid_rusage(pid, RUSAGE_INFO_V2, (rusage_info_t *)&stats) != 0)
        return 0;
    out[0] = stats.ri_proc_start_abstime;
    out[1] = stats.ri_diskio_byteswritten;
    return 1;
}

int drift_name(int pid, unsigned char *out, size_t capacity) {
    if (pid <= 0 || capacity < 2 || capacity > UINT32_MAX) return 0;
    int bytes = proc_name(pid, out, (uint32_t)capacity);
    return bytes > 0 && (size_t)bytes < capacity ? bytes : 0;
}

int drift_executable(int pid, unsigned char *out, size_t capacity) {
    if (pid <= 0 || capacity > UINT32_MAX) return 0;
    int bytes = proc_pidpath(pid, out, (uint32_t)capacity);
    return bytes > 0 && (size_t)bytes < capacity ? bytes : 0;
}
