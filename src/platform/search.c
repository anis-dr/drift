#include <CoreFoundation/CoreFoundation.h>

// Match canonical equivalents (including decomposed filenames) without
// changing the original bytes used to identify the selected path.
int drift_search(const unsigned char *haystack, size_t n, const unsigned char *needle, size_t m) {
    CFStringRef text = CFStringCreateWithBytes(NULL, haystack, n, kCFStringEncodingUTF8, false);
    CFStringRef query = CFStringCreateWithBytes(NULL, needle, m, kCFStringEncodingUTF8, false);
    int found = text && query &&
        CFStringFind(text, query, kCFCompareCaseInsensitive | kCFCompareNonliteral).location != kCFNotFound;
    if (text) CFRelease(text);
    if (query) CFRelease(query);
    return found;
}
