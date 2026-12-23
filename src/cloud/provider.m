#import <Foundation/Foundation.h>
#import <Network/Network.h>
#include <fcntl.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <unistd.h>

extern int drift_catalog_policy(int policy);

// Positive evidence only. Missing keys cannot establish even a negative fact
// (e.g. no conflicts). Keep this wire format in sync with provider.blood.
enum {
    Supported = 1, Identity = 2, Materialized = 4, ICloud = 8, Online = 16,
    SyncEnabled = 32, Uploaded = 64, Idle = 128, ConflictFree = 256, Current = 512,
    Complete = Supported | Identity | Materialized | ICloud | Online | SyncEnabled | Uploaded | Idle | ConflictFree | Current,
    EvictionFailed = 1024, Evicted = 2048
};

// A default route is necessary but doesn't establish iCloud server health.
// Never initiate a connection or wait indefinitely for a network update.
static BOOL network_available(void) {
    nw_path_monitor_t monitor = nw_path_monitor_create();
    if (!monitor) return NO;
    dispatch_queue_t queue = dispatch_queue_create("drift.provider", DISPATCH_QUEUE_SERIAL);
    dispatch_semaphore_t ready = dispatch_semaphore_create(0);
    __block BOOL received = NO, available = NO;
    nw_path_monitor_set_queue(monitor, queue);
    nw_path_monitor_set_update_handler(monitor, ^(nw_path_t path) {
        if (received) return;
        received = YES;
        available = nw_path_get_status(path) == nw_path_status_satisfied;
        dispatch_semaphore_signal(ready);
    });
    nw_path_monitor_start(monitor);
    BOOL ok = dispatch_semaphore_wait(ready, dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC)) == 0 && available;
    nw_path_monitor_cancel(monitor);
    nw_release(monitor);
    dispatch_release(ready);
    dispatch_release(queue);
    return ok;
}

static BOOL same_file(const char *path, uint64_t dev, uint64_t ino, struct stat *st) {
    return !fstatat(AT_FDCWD, path, st, AT_SYMLINK_NOFOLLOW_ANY) &&
           S_ISREG(st->st_mode) && st->st_nlink == 1 && st->st_uid == geteuid() &&
           (uint32_t)st->st_dev == dev && st->st_ino == ino;
}

static uint64_t sync_evidence(NSURL *url) API_AVAILABLE(macos(11.3)) {
    NSMutableArray *keys = [NSMutableArray arrayWithArray:@[
        NSURLIsUbiquitousItemKey, NSURLUbiquitousItemIsExcludedFromSyncKey,
        NSURLUbiquitousItemIsUploadedKey, NSURLUbiquitousItemIsUploadingKey,
        NSURLUbiquitousItemIsDownloadingKey, NSURLUbiquitousItemDownloadingStatusKey,
        NSURLUbiquitousItemHasUnresolvedConflictsKey, NSURLUbiquitousItemUploadingErrorKey,
        NSURLUbiquitousItemDownloadingErrorKey
    ]];
#if __MAC_OS_X_VERSION_MAX_ALLOWED >= 260000
    if (@available(macOS 26.0, *)) [keys addObject:NSURLUbiquitousItemIsSyncPausedKey];
#else
    if (@available(macOS 26.0, *)) return 0; // Cannot check for paused sync.
#endif
    NSDictionary *values = [url resourceValuesForKeys:keys error:NULL];
    if (![values[NSURLIsUbiquitousItemKey] isEqual:@YES]) return 0;
    uint64_t facts = ICloud;
    BOOL enabled = [values[NSURLUbiquitousItemIsExcludedFromSyncKey] isEqual:@NO];
#if __MAC_OS_X_VERSION_MAX_ALLOWED >= 260000
    if (@available(macOS 26.0, *)) enabled &= [values[NSURLUbiquitousItemIsSyncPausedKey] isEqual:@NO];
#endif
    if (enabled) facts |= SyncEnabled;
    if ([values[NSURLUbiquitousItemIsUploadedKey] isEqual:@YES]) facts |= Uploaded;
    if ([values[NSURLUbiquitousItemIsUploadingKey] isEqual:@NO] &&
        [values[NSURLUbiquitousItemIsDownloadingKey] isEqual:@NO] &&
        !values[NSURLUbiquitousItemUploadingErrorKey] && !values[NSURLUbiquitousItemDownloadingErrorKey])
        facts |= Idle;
    if ([values[NSURLUbiquitousItemHasUnresolvedConflictsKey] isEqual:@NO]) facts |= ConflictFree;
    if ([values[NSURLUbiquitousItemDownloadingStatusKey] isEqual:NSURLUbiquitousItemDownloadingStatusCurrent])
        facts |= Current;
    return facts;
}

static uint64_t review(const char *path, uint64_t dev, uint64_t ino, uint64_t changed, uint64_t approval) {
    if (@available(macOS 11.3, *)) {
        // A path is a scope restriction, never proof of the provider.
        NSString *root = [NSHomeDirectory() stringByAppendingString:@"/Library/Mobile Documents/com~apple~CloudDocs/"];
        const char *prefix = root.fileSystemRepresentation;
        if (!prefix || strncmp(path, prefix, strlen(prefix)) ||
            strstr(path, "/../") || strstr(path, "/./") || strstr(path, "//")) return 0;

        struct stat before, after;
        if (!same_file(path, dev, ino, &before) ||
            before.st_ctimespec.tv_sec * 1000000000ULL + before.st_ctimespec.tv_nsec != changed) return Supported;
        if ((before.st_flags & SF_DATALESS) || !strcasecmp(path + strlen(path) - 7, ".icloud"))
            return Supported | Identity;

        // Use a fresh URL for every observation. NSURL caches resource values.
        NSURL *url = [NSURL fileURLWithFileSystemRepresentation:path isDirectory:NO relativeToURL:nil];
        if (!url.fileSystemRepresentation || strcmp(url.fileSystemRepresentation, path)) return 0;
        NSFileManager *manager = [NSFileManager defaultManager];
        if (![manager respondsToSelector:@selector(evictUbiquitousItemAtURL:error:)]) return 0;
        uint64_t facts = Supported | Identity | Materialized;
        if (![manager isUbiquitousItemAtURL:url]) return facts;
        if (!manager.ubiquityIdentityToken || !network_available()) return facts | ICloud;
        facts |= Online | sync_evidence(url);
        if (!same_file(path, dev, ino, &after) || before.st_ctimespec.tv_sec != after.st_ctimespec.tv_sec ||
            before.st_ctimespec.tv_nsec != after.st_ctimespec.tv_nsec) return Supported;
        if (after.st_flags & SF_DATALESS) return Supported | Identity;

        // Blood supplies only the exact observations it authorized. Recheck
        // them here immediately before Foundation's URL-based operation.
        if (approval != Complete || approval != facts) return facts;
        // Apple explicitly forbids wrapping this in a coordinated write.
        return [manager evictUbiquitousItemAtURL:url error:NULL] ? Evicted : EvictionFailed;
    }
    return 0;
}

uint64_t drift_provider(const unsigned char *bytes, size_t len, uint64_t dev, uint64_t ino, uint64_t changed, uint64_t approval) {
    char path[PATH_MAX];
    if (!len || len >= sizeof path || memchr(bytes, 0, len)) return 0;
    memcpy(path, bytes, len);
    path[len] = 0;
    @autoreleasepool {
        int prior = drift_catalog_policy(IOPOL_MATERIALIZE_DATALESS_FILES_OFF);
        if (prior < 0) return 0;
        uint64_t result = review(path, dev, ino, changed, approval);
        drift_catalog_policy(prior);
        return result;
    }
}
