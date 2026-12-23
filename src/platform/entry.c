#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/xattr.h>
#include <string.h>
#include <unistd.h>
#include <stdint.h>

extern int drift_clone_info(int, const unsigned char *, size_t, uint64_t *, size_t);

// A single entry only. Keep the parent and the object open across the last
// lookup. Never enumerate here, follow a link, or retry a failed unlink.
static int entry(const unsigned char *path, size_t len, uint64_t *out,
                 const uint64_t *expected, const char *temporary, const char *keeper, const uint64_t *saved, uint64_t *allocated) {
    char file[PATH_MAX], actual[PATH_MAX], attrs[8192];
    if (!len || len >= sizeof file || path[0] != '/' || memchr(path,0,len)) return 0;
    memcpy(file,path,len);
    file[len] = 0;
    char *name = strrchr(file, '/');
    if (name == file || !name[1]) return 0;
    *name++ = 0;
    int parent = open(file,O_DIRECTORY|O_NOFOLLOW_ANY|O_CLOEXEC);
    if (parent < 0) return 0;
    int fd = openat(parent,name,O_EVTONLY|O_NOFOLLOW|O_CLOEXEC|O_NONBLOCK);
    struct stat base, item, last;
    struct statfs fs;
    int ok = 0, survivor = -1;
    if (fd < 0 || fstat(parent,&base) || fstat(fd,&item) ||
        base.st_dev != item.st_dev || item.st_uid != geteuid() || !geteuid() ||
        (item.st_flags & (SF_DATALESS|UF_IMMUTABLE|SF_IMMUTABLE|UF_APPEND|SF_APPEND)) ||
        fstatfs(fd,&fs) || !(fs.f_flags & MNT_LOCAL) || (fs.f_flags & (MNT_RDONLY|MNT_IGNORE_OWNERSHIP)) ||
        strcmp(fs.f_fstypename,"apfs") || fcntl(fd,F_GETPATH,actual) ||
        strlen(actual) != len || memcmp(actual,path,len)) goto done;
    int dir = S_ISDIR(item.st_mode);
    if (!dir) {
        if (!S_ISREG(item.st_mode) || item.st_nlink != 1 || item.st_size < 0) goto done;
        uint64_t info[6];
        if (item.st_blocks && (drift_clone_info(parent,(const unsigned char *)name,strlen(name),info,6) ||
            info[0] != item.st_ino || info[1] != (uint64_t)item.st_size ||
            info[4] != 1 || info[5])) goto done;
    }
    ssize_t n = flistxattr(fd,attrs,sizeof attrs,0);
    if (n < 0) goto done;
    for (char *a = attrs; a < attrs+n; a += strlen(a)+1) {
        if (strcasestr(a,"fileprovider") || strcasestr(a,"icloud") ||
            strcasestr(a,"ubiquity") || !strcmp(a,"com.apple.ResourceFork")) goto done;
    }
    uint64_t facts[] = {(uint32_t)item.st_dev, base.st_ino, item.st_ino,
        item.st_ctimespec.tv_sec*1000000000ULL+item.st_ctimespec.tv_nsec,
        item.st_mtimespec.tv_sec*1000000000ULL+item.st_mtimespec.tv_nsec,
        dir ? 0 : (uint64_t)item.st_size, dir};
    if (out) {
        // The same descriptor supplies identity and allocation. Directory
        // metadata is outside the regular-file accounting used by scans.
        if (allocated) *allocated = dir ? 0 :
            (item.st_blocks < 0 || item.st_blocks > INT64_MAX / 512 ? UINT64_MAX : (uint64_t)item.st_blocks * 512);
        memcpy(out,facts,sizeof facts);
        ok = 1;
        goto done;
    }
    // Removing reviewed children updates the directory times. rmdir itself
    // rejects new children. Compare all file facts, even for zero bytes.
    if (expected[6] != (uint64_t)dir || memcmp(facts,expected,(dir ? 3 : 7)*sizeof *facts) ||
        fstatat(parent,name,&last,AT_SYMLINK_NOFOLLOW) ||
        last.st_dev != item.st_dev || last.st_ino != item.st_ino ||
        last.st_ctimespec.tv_sec != item.st_ctimespec.tv_sec ||
        last.st_ctimespec.tv_nsec != item.st_ctimespec.tv_nsec) goto done;
    // Claim this name without overwriting anything. Never unlink the
    // original name after a check. Verify the claimed inode against the
    // still-open descriptor, even if another writer raced the rename.
    if (keeper) {
        survivor = open(keeper,O_EVTONLY|O_NOFOLLOW_ANY|O_CLOEXEC|O_NONBLOCK);
        if (survivor < 0 || fstat(survivor,&last) || (uint32_t)last.st_dev != saved[0] ||
            last.st_ino != saved[2] || (last.st_dev == item.st_dev && last.st_ino == item.st_ino)) goto done;
    }
    if (renameatx_np(parent,name,parent,temporary,RENAME_EXCL)) goto done;
    uint64_t current[7];
    if ((!keeper || (entry((const unsigned char *)keeper,strlen(keeper),current,NULL,NULL,NULL,NULL,NULL) &&
                     !memcmp(current,saved,sizeof current))) &&
        !fstatat(parent,temporary,&last,AT_SYMLINK_NOFOLLOW) &&
        last.st_dev == item.st_dev && last.st_ino == item.st_ino &&
        (dir || (last.st_nlink == 1 && last.st_size == item.st_size &&
                 last.st_mtimespec.tv_sec == item.st_mtimespec.tv_sec &&
                 last.st_mtimespec.tv_nsec == item.st_mtimespec.tv_nsec)) &&
        !unlinkat(parent,temporary,dir ? AT_REMOVEDIR : 0)) ok = 1;
    else if (renameatx_np(parent,temporary,parent,name,RENAME_EXCL)) ok = -1;
done:
    if (survivor >= 0) close(survivor);
    if (fd >= 0) close(fd);
    close(parent);
    return ok;
}

int drift_inspect_entry(const unsigned char *path,size_t len,uint64_t *out,size_t count) {
    return count == 8 && entry(path,len,out,NULL,NULL,NULL,NULL,out + 7);
}
uint64_t drift_nonce(void) {
    uint64_t n;
    arc4random_buf(&n,sizeof n);
    return n;
}

int drift_remove_entry(const unsigned char *path,size_t len,const uint64_t *expected,size_t count,
                       const unsigned char *tmp,size_t tlen,const unsigned char *keep,size_t klen,
                       const uint64_t *saved,size_t n) {
    char temporary[64], keeper[PATH_MAX];
    if (count != 7 || n != 7 || tlen < 14 || tlen >= sizeof temporary ||
        memcmp(tmp,"Drift-review-",13) || memchr(tmp,'/',tlen) || memchr(tmp,0,tlen) ||
        klen >= sizeof keeper || (klen && memchr(keep,0,klen))) return 0;
    memcpy(temporary,tmp,tlen);
    temporary[tlen] = 0;
    if (klen) { memcpy(keeper,keep,klen); keeper[klen] = 0; }
    return entry(path,len,NULL,expected,temporary,klen ? keeper : NULL,saved,NULL);
}
