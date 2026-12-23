#include <CoreFoundation/CoreFoundation.h>
#include <errno.h>
#include <stdint.h>
#include <string.h>
#include <sys/attr.h>
#include <sys/param.h>
#include <unistd.h>

// One form for every spelling that a Mac volume treats as the same name:
// decomposed, without case, decomposed again. The answer is the length, or -1
// when the text is not a name or does not fit. A case-sensitive volume keeps
// such names apart, and there this only ever keeps more.
int64_t drift_name_fold(const unsigned char *text, size_t n, unsigned char *out, size_t cap) {
    if (n > cap || memchr(text, 0, n)) return -1;
    size_t plain = 0;
    while (plain < n && text[plain] < 128) {
        unsigned char c = text[plain];
        out[plain++] = c >= 'A' && c <= 'Z' ? c + 32 : c;
    }
    if (plain == n) return (int64_t)n;
    CFMutableStringRef name = CFStringCreateMutable(NULL, 0);
    CFStringRef raw = CFStringCreateWithBytes(NULL, text, n, kCFStringEncodingUTF8, false);
    int64_t size = -1;
    if (name && raw) {
        CFStringAppend(name, raw);
        CFStringNormalize(name, kCFStringNormalizationFormD);
        CFStringFold(name, kCFCompareCaseInsensitive, NULL);
        CFStringNormalize(name, kCFStringNormalizationFormD);
        CFIndex used = 0, all = CFStringGetLength(name);
        if (CFStringGetBytes(name, CFRangeMake(0, all), kCFStringEncodingUTF8, 0, false, out, cap, &used) == all) size = used;
    }
    if (raw) CFRelease(raw);
    if (name) CFRelease(name);
    return size;
}

// The path as the volume stores it, after following every link. Nothing is
// opened, so a file that nobody may read still has a name. 0 means that there
// is nothing at this path, and -1 that macOS did not say.
int64_t drift_name_stored(const unsigned char *path, size_t n, unsigned char *out, size_t cap) {
    char name[MAXPATHLEN];
    if (n == 0 || n >= sizeof name || memchr(path, 0, n)) return -1;
    memcpy(name, path, n);
    name[n] = 0;
    struct attrlist wanted = {.bitmapcount = ATTR_BIT_MAP_COUNT, .commonattr = ATTR_CMN_FULLPATH};
    struct __attribute__((packed, aligned(4))) {
        uint32_t size;
        attrreference_t name;
        char text[MAXPATHLEN + 8];
    } found;
    if (getattrlist(name, &wanted, &found, sizeof found, 0) != 0) return errno == ENOENT || errno == ENOTDIR ? 0 : -1;
    const char *start = (const char *)&found.name + found.name.attr_dataoffset;
    size_t size = found.name.attr_length;
    if (size < 2 || found.size > sizeof found || start < found.text || size > (size_t)((const char *)&found + sizeof found - start)) return -1;
    size = strnlen(start, size);
    if (start[0] != '/' || size > cap) return -1;
    memcpy(out, start, size);
    return (int64_t)size;
}
