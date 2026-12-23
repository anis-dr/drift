#include <string.h>
#include <CoreServices/CoreServices.h>
#include <CoreFoundation/CoreFoundation.h>
#include <sys/stat.h>
#include <sys/resource.h>
#include <fcntl.h>
#include <unistd.h>

// Read only application metadata, through the Contents descriptor the walker
// already opened. Never load the bundle or follow an Info.plist symlink.
int drift_bundle_id(int dir, unsigned char *out, size_t capacity) {
    int fd = openat(dir, "Info.plist", O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) return 0;
    struct stat st;
    int result = 0;
    if (!fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_nlink == 1 &&
        st.st_size > 0 && st.st_size <= 1048576) {
        CFMutableDataRef data = CFDataCreateMutable(NULL, st.st_size);
        if (data) {
            CFDataSetLength(data, st.st_size);
            if (read(fd, CFDataGetMutableBytePtr(data), st.st_size) == st.st_size) {
                CFPropertyListRef plist = CFPropertyListCreateWithData(NULL, data, kCFPropertyListImmutable, NULL, NULL);
                if (plist && CFGetTypeID(plist) == CFDictionaryGetTypeID()) {
                    CFStringRef id = CFDictionaryGetValue(plist, CFSTR("CFBundleIdentifier"));
                    if (id && CFGetTypeID(id) == CFStringGetTypeID() &&
                        CFStringGetCString(id, (char *)out, capacity, kCFStringEncodingUTF8))
                        result = (int)strlen((const char *)out);
                }
                if (plist) CFRelease(plist);
            }
            CFRelease(data);
        }
    }
    close(fd);
    return result;
}

// Query registration metadata only. A missing registry or an invalid identifier
// is different from a successful lookup with no registered application.
int drift_registered_app(const unsigned char *name, size_t len) {
    if (!len || len > 255 || name[0] == '.' || name[len - 1] == '.') return -1;
    int dots = 0;
    for (size_t i = 0; i < len; i++) {
        unsigned char c = name[i];
        if (c == '.') {
            if (name[i - 1] == '.') return -1;
            dots++;
        } else if (!(c >= 'a' && c <= 'z') && !(c >= 'A' && c <= 'Z') &&
                   !(c >= '0' && c <= '9') && c != '-') return -1;
    }
    if (dots < 2) return -1;
    CFStringRef id = CFStringCreateWithBytes(NULL, name, len, kCFStringEncodingASCII, false);
    if (!id) return -1;
    CFErrorRef error = NULL;
    CFArrayRef urls = LSCopyApplicationURLsForBundleIdentifier(id, &error);
    int result = -1;
    if (urls) {
        result = CFArrayGetCount(urls) > 0;
        CFRelease(urls);
    } else if (error && CFErrorGetCode(error) == kLSApplicationNotFoundErr) {
        result = 0;
    }
    if (error) CFRelease(error);
    CFRelease(id);
    return result;
}

// The apps inventory needs the ID and version from the same observation.
// A changed, linked, non-local or non-regular plist is never an ID source.
static int app_string(CFDictionaryRef dict, CFStringRef key, unsigned char *out, size_t cap) {
    CFStringRef value = CFDictionaryGetValue(dict, key);
    if (!value || CFGetTypeID(value) != CFStringGetTypeID()) return 0;
    CFIndex used = 0, n = CFStringGetLength(value);
    if (CFStringGetBytes(value, CFRangeMake(0, n), kCFStringEncodingUTF8, 0, false,
                         out, cap, &used) != n || memchr(out, 0, used)) return 0;
    return (int)used;
}

static int read_app_metadata(int dir, uint64_t inode, unsigned char *out, size_t cap) {
    struct stat st;
    if (cap < 512 || fstatat(dir, "Info.plist", &st, AT_SYMLINK_NOFOLLOW) ||
        !S_ISREG(st.st_mode) || st.st_ino != inode || st.st_nlink != 1 ||
        (st.st_flags & SF_DATALESS) || st.st_size <= 0 || st.st_size > 1048576) return 0;
    int fd = openat(dir, "Info.plist", O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) return 0;
    struct stat opened;
    int result = 0;
    if (!fstat(fd, &opened) && S_ISREG(opened.st_mode) && opened.st_dev == st.st_dev &&
        opened.st_ino == inode && opened.st_nlink == 1 && !(opened.st_flags & SF_DATALESS) &&
        opened.st_size == st.st_size) {
        CFMutableDataRef data = CFDataCreateMutable(NULL, st.st_size);
        if (data) {
            CFDataSetLength(data, st.st_size);
            if (read(fd, CFDataGetMutableBytePtr(data), st.st_size) == st.st_size) {
                CFPropertyListRef plist = CFPropertyListCreateWithData(NULL, data, kCFPropertyListImmutable, NULL, NULL);
                if (plist && CFGetTypeID(plist) == CFDictionaryGetTypeID()) {
                    CFDictionaryRef dict = (CFDictionaryRef)plist;
                    CFTypeRef type = CFDictionaryGetValue(dict, CFSTR("CFBundlePackageType"));
                    int id = !type || CFEqual(type, CFSTR("APPL"))
                        ? app_string(dict, CFSTR("CFBundleIdentifier"), out, 255) : 0;
                    int version = app_string(dict, CFSTR("CFBundleShortVersionString"), out + 256, 255);
                    if (!version) version = app_string(dict, CFSTR("CFBundleVersion"), out + 256, 255);
                    if (id) result = id + 256 * version;
                }
                if (plist) CFRelease(plist);
            }
            CFRelease(data);
        }
    }
    close(fd);
    return result;
}

// Prevent hydration if a local plist is evicted between stat and read.
int drift_app_metadata(int dir, uint64_t inode, unsigned char *out, size_t cap) {
    const int type = IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES;
    int previous = getiopolicy_np(type, IOPOL_SCOPE_THREAD);
    if (previous < 0 || setiopolicy_np(type, IOPOL_SCOPE_THREAD,
                                       IOPOL_MATERIALIZE_DATALESS_FILES_OFF)) return 0;
    int result = read_app_metadata(dir, inode, out, cap);
    if (setiopolicy_np(type, IOPOL_SCOPE_THREAD, previous)) return 0;
    return result;
}
