#import <Foundation/Foundation.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#include <zlib.h>

static uint64_t be(const uint8_t *p, size_t n) {
    uint64_t v = 0;
    while (n--) v = (v << 8) | *p++;
    return v;
}

// Inspect only bounded local metadata. No extraction, mounting or Installer.
static BOOL package(int fd, off_t size) {
    uint8_t h[28];
    if (pread(fd,h,sizeof h,0) != sizeof h || memcmp(h,"xar!",4) ||
        be(h+4,2) != sizeof h || be(h+6,2) != 1) return NO;
    uint64_t packed = be(h+8,8), plain = be(h+16,8);
    if (!packed || !plain || packed > 1048576 || plain > 4194304 ||
        packed+sizeof h >= (uint64_t)size) return NO;
    NSMutableData *src = [NSMutableData dataWithLength:packed];
    NSMutableData *dst = [NSMutableData dataWithLength:plain];
    uLongf n = plain;
    if (pread(fd,src.mutableBytes,packed,sizeof h) != (ssize_t)packed ||
        uncompress(dst.mutableBytes,&n,src.bytes,packed) != Z_OK || n != plain) return NO;
    NSString *toc = [[[NSString alloc] initWithData:dst encoding:NSUTF8StringEncoding] autorelease];
    return toc && [toc containsString:@"<xar>"] && [toc containsString:@"<toc>"] &&
        [toc containsString:@"</toc>"] && [toc containsString:@"</xar>"] &&
        ([toc containsString:@"<name>Distribution</name>"] ||
        ([toc containsString:@"<name>PackageInfo</name>"] && [toc containsString:@"<name>Payload</name>"]));
}

static id plist(NSData *data) {
    return [NSPropertyListSerialization propertyListWithData:data options:0 format:NULL error:NULL];
}

static BOOL disk_image(int fd, off_t size, const void *mounts, size_t length) {
    uint8_t end[512];
    if (size <= 512 || pread(fd,end,512,size-512) != 512 || memcmp(end,"koly",4) ||
        be(end+4,4) != 4 || be(end+8,4) != 512 || be(end+60,4) != 1 ||
        !be(end+492,8)) return NO;
    uint64_t offset = be(end+216,8), bytes = be(end+224,8);
    if (!offset || !bytes || bytes > 4194304 || offset > (uint64_t)size-512 ||
        bytes > (uint64_t)size-512-offset || !length) return NO;
    NSMutableData *data = [NSMutableData dataWithLength:bytes];
    if (pread(fd,data.mutableBytes,bytes,offset) != (ssize_t)bytes) return NO;
    id meta = plist(data);
    if (![meta isKindOfClass:NSDictionary.class] ||
        ![meta[@"resource-fork"] isKindOfClass:NSDictionary.class]) return NO;
    id blocks = meta[@"resource-fork"][@"blkx"];
    if (![blocks isKindOfClass:NSArray.class] || ![blocks count]) return NO;
    for (id block in blocks) {
        if (![block isKindOfClass:NSDictionary.class] || ![block[@"Data"] isKindOfClass:NSData.class] ||
            [block[@"Data"] length] < 204 || memcmp([block[@"Data"] bytes],"mish",4)) return NO;
    }
    // Avoid probing any unrelated mounted path. An attachment of unknown
    // origin (including another spelling of this file) vetoes the operation.
    id status = plist([NSData dataWithBytes:mounts length:length]);
    return [status isKindOfClass:NSDictionary.class] &&
        [status[@"images"] isKindOfClass:NSArray.class] && ![status[@"images"] count];
}

int drift_installer(const unsigned char *bytes, size_t len, uint64_t dev, uint64_t ino,
                    uint64_t size, int image, const unsigned char *mounts, size_t length) {
    char path[PATH_MAX];
    if (!len || len >= sizeof path || memchr(bytes,0,len)) return 0;
    memcpy(path,bytes,len);
    path[len] = 0;
    int fd = open(path,O_RDONLY|O_NOFOLLOW_ANY|O_NONBLOCK|O_CLOEXEC);
    if (fd < 0) return 0;
    struct stat st;
    int ok = 0;
    @autoreleasepool {
        if (!fstat(fd,&st) && S_ISREG(st.st_mode) && !(st.st_flags & SF_DATALESS) &&
            st.st_nlink == 1 && (uint32_t)st.st_dev == dev && st.st_ino == ino && st.st_size >= 0 && (uint64_t)st.st_size == size)
            ok = image ? disk_image(fd,st.st_size,mounts,length) : package(fd,st.st_size);
    }
    close(fd);
    return ok;
}

// Check the selected URL and each ancestor for an iCloud-managed location.
// The no-follow metadata checks separately exclude placeholders and provider
// markers. Unknown URL metadata cannot establish local eligibility.
int drift_local(const unsigned char *bytes, size_t len) {
    if (!len || len >= PATH_MAX || memchr(bytes,0,len)) return 0;
    @autoreleasepool {
        NSString *path = [[[NSString alloc] initWithBytes:bytes length:len encoding:NSUTF8StringEncoding] autorelease];
        if (![path hasPrefix:@"/"]) return 0;
        while (path.length > 1) {
            NSURL *url = [NSURL fileURLWithPath:path];
            // NSURLIsUbiquitousItemKey is often nil for ordinary local files.
            // Use FileManager’s boolean ubiquity API and require affirmative
            // volume locality and non-alias metadata for every component.
            NSNumber *local = nil, *alias = nil;
            if (![url getResourceValue:&local forKey:NSURLVolumeIsLocalKey error:NULL] ||
                !local.boolValue || [[NSFileManager defaultManager] isUbiquitousItemAtURL:url] ||
                ![url getResourceValue:&alias forKey:NSURLIsAliasFileKey error:NULL] ||
                !alias || alias.boolValue) return 0;
            path = path.stringByDeletingLastPathComponent;
        }
        return 1;
    }
}
