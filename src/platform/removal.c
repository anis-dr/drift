#include <CoreServices/CoreServices.h>
#include <mach-o/fat.h>
#include <mach-o/loader.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <unistd.h>

// Only query the selected identifier. A registry miss is handled by
// BundleInfo; a hit must resolve exclusively to this installation.
int drift_removal_registered(const UInt8 *key, size_t n, const UInt8 *path, size_t len) {
    CFStringRef id = CFStringCreateWithBytes(NULL, key, n, kCFStringEncodingASCII, false);
    if (!id) return 0;
    CFArrayRef urls = LSCopyApplicationURLsForBundleIdentifier(id, NULL);
    CFRelease(id);
    if (!urls) return 0;
    UInt8 registered[PATH_MAX];
    int ok = CFArrayGetCount(urls) == 1 &&
        CFURLGetFileSystemRepresentation(CFArrayGetValueAtIndex(urls, 0), true,
                                         registered, sizeof registered) &&
        strlen((char *)registered) == len && !memcmp(registered, path, len);
    CFRelease(urls);
    return ok;
}

static int matches(CFDictionaryRef dict, CFStringRef key, const UInt8 *bytes, size_t n) {
    CFStringRef value = CFDictionaryGetValue(dict, key);
    if (!value || CFGetTypeID(value) != CFStringGetTypeID()) return 0;
    CFStringRef expected = CFStringCreateWithBytes(NULL, bytes, n, kCFStringEncodingUTF8, false);
    if (!expected) return 0;
    int ok = CFEqual(value, expected);
    CFRelease(expected);
    return ok;
}

// The inventory accepts incomplete metadata for reporting. Require a
// declared application and exact executable for a move. Never load code.
int drift_removal_metadata(const UInt8 *bytes, size_t n, const UInt8 *id, size_t id_len,
                           const UInt8 *name, size_t name_len) {
    CFDataRef data = CFDataCreate(NULL, bytes, n);
    if (!data) return 0;
    CFPropertyListRef plist = CFPropertyListCreateWithData(NULL, data, kCFPropertyListImmutable, NULL, NULL);
    CFRelease(data);
    if (!plist) return 0;
    CFDictionaryRef dict = (CFDictionaryRef)plist;
    int ok = CFGetTypeID(plist) == CFDictionaryGetTypeID() &&
        matches(dict, CFSTR("CFBundlePackageType"), (const UInt8 *)"APPL", 4) &&
        matches(dict, CFSTR("CFBundleIdentifier"), id, id_len) &&
        matches(dict, CFSTR("CFBundleExecutable"), name, name_len);
    CFStringRef excluded[] = {
        CFSTR("SMPrivilegedExecutables"), CFSTR("SMLoginItemSetEnabled"), CFSTR("LSBackgroundOnly"),
        CFSTR("LSUIElement"), CFSTR("NSExtension"), CFSTR("NSServices"), CFSTR("SUFeedURL"),
        CFSTR("NSSystemExtensionUsageDescription"), CFSTR("NSPrincipalClassForInstaller")
    };
    for (size_t i = 0; ok && i < sizeof excluded / sizeof *excluded; ++i)
        if (CFDictionaryContainsKey(dict, excluded[i])) ok = 0;
    CFRelease(plist);
    return ok;
}

// Header evidence only. Scripts and non-executables cannot stand in for
// a self-contained app. Reject remote and ownership-ignoring filesystems.
static int executable_slice(int fd, off_t offset, off_t size) {
    struct mach_header_64 h;
    return size >= (off_t)sizeof h && pread(fd, &h, sizeof h, offset) == sizeof h &&
        h.magic == MH_MAGIC_64 && h.filetype == MH_EXECUTE && h.ncmds &&
        h.sizeofcmds >= sizeof(struct load_command) && h.sizeofcmds <= size - sizeof h;
}

int drift_removal_binary(int fd) {
    struct statfs fs;
    struct stat st;
    struct fat_header header;
    if (fstatfs(fd, &fs) || !(fs.f_flags & MNT_LOCAL) || (fs.f_flags & MNT_IGNORE_OWNERSHIP) ||
        fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_nlink != 1 || !(st.st_mode & S_IXUSR) ||
        pread(fd, &header, sizeof header, 0) != sizeof header) return 0;
    if (header.magic != FAT_CIGAM) return executable_slice(fd, 0, st.st_size);
    uint32_t count = ntohl(header.nfat_arch);
    if (!count || count > 32) return 0;
    for (uint32_t i = 0; i < count; ++i) {
        struct fat_arch arch;
        if (pread(fd, &arch, sizeof arch, sizeof header + i * sizeof arch) != sizeof arch) return 0;
        off_t offset = ntohl(arch.offset), size = ntohl(arch.size);
        if (offset + size > st.st_size || !executable_slice(fd, offset, size)) return 0;
    }
    return 1;
}
