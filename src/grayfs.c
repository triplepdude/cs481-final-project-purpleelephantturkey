/*
 * Long Gray Line File System
 * Copyright (C) 2022, 2023 Maria R. Ebling, Ph.D <maria.ebling@westpoint.edu>
 * Copyright (C) 2026 Leonardo R. Sabetta <leonardo.sabetta@westpoint.edu>
 *
 */

#define FUSE_USE_VERSION 31

#include <fuse.h>
#include <libgen.h>
#include <unistd.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <sys/types.h>
#include <utime.h>
#include <errno.h>
#include <fcntl.h>
#include <stddef.h>
#include <pthread.h>
#include <stdint.h>
#include <assert.h>
#include "./grayfs.h"
#include "./gfs-helper.h"
#include "./pathnames.h"
#include "./utils.h"

#define FALSE 0
#define TRUE 1

/*
 * Define the root of our file system.
 */
struct gray_fobj root;
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
/*
 * Command line options
 *
 * Note: We can't set default values for the char* fields here because
 * fuse_opt_parse would attempt to free() them when the user specifies
 * different values on the command line.
 */
static struct options {
    const char *filename;
    const char *contents;
    int show_help;
    int direct_io;
} options;

#define OPTION(t, p)                           \
    { t, offsetof(struct options, p), 1 }

static const struct fuse_opt option_spec[] = {
    OPTION("--name=%s", filename),
    OPTION("--contents=%s", contents),
    OPTION("--direct-io", direct_io),
    OPTION("-h", show_help),
    OPTION("--help", show_help),
    FUSE_OPT_END
};

/*
 * grayfs_init -- Initializes GrayFS
 */
static void *grayfs_init(struct fuse_conn_info *conn, struct fuse_config *cfg)
{
    cfg->kernel_cache = options.direct_io ? 0 : 1;
    cfg->direct_io = options.direct_io;  // Exercise callbacks during correctness tests.
    init_fobj(&root, GrayDir, "/");
    printf("Grayfs Up and Running!\n");
    return NULL;
}

/*
 * grayfs_getattr - Returns file attributes
 *
 * The stat structure is defined in detail in the stat(2) manual page.
 * For the specified pathname, this function should fill in the elements
 * of the stat structure. If a field is meaningless in the filesystem you
 * are building (e.g., st_ino), then it should be set to 0 or given a
 * "reasonable" value. This function is absolutely required for your file
 * system to run. It is called very, very frequently!
 *
 * Returns:
 *           0, if successful
 *     -ENOENT, if file object for path does not exist
 *
 * Note: We use a simplified getattr.
 */
static int grayfs_getattr(const char *path, struct stat *stbuf,
                          struct fuse_file_info *fi)
{
    pthread_mutex_lock(&lock);
    struct gray_fobj *obj = getFileObject(&root, path);
    if (NULL == obj) {
        pthread_mutex_unlock(&lock);
        return -ENOENT;
    }
    gray_stat(obj,stbuf);
    pthread_mutex_unlock(&lock);
    return 0;
}

/*
 * grayfs_access - Checks whether the calling process can access the path.
 */
static int grayfs_access(const char* path, int mask) {
    // TODO: This function is optional.
    //printf("grayfs_access: %s\n", path);
    return 0;
}

/***********************
 *****             *****
 ***** DIRECTORIES *****
 *****             *****
 ***********************/

/* grayfs_mkdir - Create a directory of the given name with the specified mode
 *
 * See the mkdir(2) man page for details
 * This function is required for any reasonable read-write file system
 */
int grayfs_mkdir(const char *path, mode_t mode) {
    pthread_mutex_lock(&lock);
    if (NULL != getFileObject(&root,path)) {
        pthread_mutex_unlock(&lock);
        return -EEXIST;
    }
    char *p1 = strdup(path);
    char *p2 = strdup(path);
    struct gray_fobj *obj = malloc(sizeof(*obj));
    if (NULL == obj || NULL == p1 || NULL == p2) {
        free(obj);
        free(p1);
        free(p2);
        pthread_mutex_unlock(&lock);
        return -ENOMEM;
    }
    if (strlen(gray_basename(p1)) >= GRAY_NAME_SIZE) {
        free(obj);
        free(p1);
        free(p2);
        pthread_mutex_unlock(&lock);
        return -ENAMETOOLONG;
    };
    init_fobj(obj,GrayDir,gray_basename(p1));
    obj->mode = S_IFDIR | mode;
    struct gray_fobj *parent = getFileObject(&root,gray_dirname(p2));
    if (NULL == parent) {
        free(obj);
        free(p1);
        free(p2);
        pthread_mutex_unlock(&lock);
        return -ENOENT;
    }
    if (parent->type != GrayDir) {
        free(obj);
        free(p1);
        free(p2);
        pthread_mutex_unlock(&lock);
        return -ENOTDIR;
    }
    gray_insert(parent,obj);
    free(p1);
    free(p2);
    pthread_mutex_unlock(&lock);
    return 0;
}

/* grayfs_rmdir - Remove the directory of the given name
 *
 * See the rmdir(2) man page for details
 * This function is required for any reasonable read-write file system.
 * It should succeed ONLY if the directory is empty except for "." & "..".
 */
static int grayfs_rmdir(const char *path) {
    pthread_mutex_lock(&lock);
    struct gray_fobj *obj = getFileObject(&root,path);
    if (NULL == obj) {
    pthread_mutex_unlock(&lock);
    return -ENOENT;        
    }
    if (NULL != obj->children) {
    pthread_mutex_unlock(&lock);
    return -ENOTEMPTY;
    }
    if (&root == obj) {
    pthread_mutex_unlock(&lock);
    return -EINVAL;
    }
    gray_remove(obj);
    pthread_mutex_unlock(&lock);
    return 0;
}

/*
 * grayfs_readdir - Return one or more directory entries (fuse.Direntry)
 * This is one of the most complex FUSE functions.
 * This function is related to the readdir(2) and getdents(2) system
 * calls, as well as the readdir(3) library function.
 * This function is required for essentially any file system because
 * it is needed to make things like "ls" function.
 *
 * FUSE provides a "filler" function that helps you put things into the
 * buffer. Here's an example call:
 *     filler(buf, component, NULL, 0, 0)
 * You should always provide NULL, 0, 0 as the final three arguments.
 * Don't forget that YOU have to put . and .. into the buffer if the
 * object is a directory.
 */
static int grayfs_readdir(const char *path, void *buf, fuse_fill_dir_t filler,
                          off_t offset, struct fuse_file_info *fi,
                          enum fuse_readdir_flags flags)
{
    pthread_mutex_lock(&lock);
    struct gray_fobj *obj = getFileObject(&root,path);
    if (NULL == obj) {
        pthread_mutex_unlock(&lock);
        return -ENOENT;
    }
    if (obj->type != GrayDir) {
        pthread_mutex_unlock(&lock);
        return -ENOTDIR;
    }
    filler(buf, ".",NULL, 0, 0);
    filler(buf, "..",NULL, 0, 0);
    struct gray_fobj *child = obj->children;
    while (NULL != child) {
        filler(buf,child->name,NULL,0,0);
        child = child->sibling;
    }
    pthread_mutex_unlock(&lock);
    return 0;
}


/*************************
 *****               *****
 ***** REGULAR FILES *****
 *****               *****
 *************************/

/*
 * grayfs_create - Creates a file object named path with the given mode
 * See the creat(2) man page for details.
 */
static int grayfs_create(const char *path, mode_t mode, struct fuse_file_info *fi) {
    pthread_mutex_lock(&lock);
    if (NULL != getFileObject(&root,path)) {
        pthread_mutex_unlock(&lock);
        return -EEXIST;
    }
    char *p1 = strdup(path);
    char *p2 = strdup(path);
    struct gray_fobj *obj = malloc(sizeof(*obj));
    if (NULL == obj || NULL == p1 || NULL == p2) {
        free(obj);
        free(p1);
        free(p2);
        pthread_mutex_unlock(&lock);
        return -ENOMEM;
    }
    if (strlen(gray_basename(p1)) >= GRAY_NAME_SIZE) {
        free(obj);
        free(p1);
        free(p2);
        pthread_mutex_unlock(&lock);
        return -ENAMETOOLONG;
    };
    init_fobj(obj,GrayFile,gray_basename(p1));
    obj->mode = S_IFREG | mode;
    struct gray_fobj *parent = getFileObject(&root,gray_dirname(p2));
    if (NULL == parent) {
        free(obj);
        free(p1);
        free(p2);
        pthread_mutex_unlock(&lock);
        return -ENOENT;
    }
    if (parent->type != GrayDir) {
        free(obj);
        free(p1);
        free(p2);
        pthread_mutex_unlock(&lock);
        return -ENOTDIR;
    }
    gray_insert(parent,obj);
    free(p1);
    free(p2);
    pthread_mutex_unlock(&lock);
    return 0;
}

/*
 * grayfs_truncate - Truncates the file object named path to the specified size
 * See the truncate(2) man page for details.
 */
static int grayfs_truncate(const char *path, off_t size,
                           struct fuse_file_info *fi)
{
    pthread_mutex_lock(&lock);
    struct gray_fobj *obj = getFileObject(&root,path);
    if (NULL == obj) {
    pthread_mutex_unlock(&lock);
    return -ENOENT;
    }
    if (obj->type != GrayFile) {
    pthread_mutex_unlock(&lock);
    return -EINVAL;
    }
    if (size < 0) {
    pthread_mutex_unlock(&lock);
    return -EINVAL;
    }
    if (size > GRAY_MAX_FILESIZE) {
    pthread_mutex_unlock(&lock);
    return -EFBIG;
    }
    gray_truncate(obj,size);
    obj->length = size;
    pthread_mutex_unlock(&lock);
    return 0;
}

/*
 * grayfs_open - Opens the file object named path
 * See open(2) man page for details.
 */
static int grayfs_open(const char *path, struct fuse_file_info *fi) {

    pthread_mutex_lock(&lock);
    struct gray_fobj *obj = getFileObject(&root, path);
    if (NULL == obj) {
        pthread_mutex_unlock(&lock);
        return -ENOENT;
    }
    if (obj->type != GrayFile) {
        pthread_mutex_unlock(&lock);
        return -EINVAL;
    }
    pthread_mutex_unlock(&lock);
    return 0;
}

/*
 * grayfs_read: Reads from a file
 * See read(2) man page for details.
 */
static int grayfs_read(const char *path, char *buf, size_t size, off_t offset,
                       struct fuse_file_info *fi)
{
    pthread_mutex_lock(&lock);
    struct gray_fobj *obj = getFileObject(&root, path);
    if (NULL == obj) {
        pthread_mutex_unlock(&lock);
        return -ENOENT;
    }
    if (obj->type != GrayFile) {
        pthread_mutex_unlock(&lock);
        return -EINVAL;
    }
    if (offset < 0) {
        pthread_mutex_unlock(&lock);
        return -EINVAL;
    }
    if (offset >= obj->length) {
        pthread_mutex_unlock(&lock);
        return 0;
    }
    if (size > obj->length-offset) {
        size = obj->length-offset;
    }
    int bytes_read = gray_read(obj,buf,offset,size);
    pthread_mutex_unlock(&lock);
    return bytes_read;
}

/*
 * grayfs_write: Writes to the file named path size bytes from the buf buffer
 * See write(2) man page for details.
 */
static int grayfs_write(const char *path, const char *buf, size_t size,
                        off_t offset, struct fuse_file_info *fi) {
    pthread_mutex_lock(&lock);
    struct gray_fobj *obj = getFileObject(&root, path);
    if (NULL == obj) {
        pthread_mutex_unlock(&lock);
        return -ENOENT;
    }
    if (obj->type != GrayFile) {
        pthread_mutex_unlock(&lock);
        return -EINVAL;
    }
    if (offset < 0) {
        pthread_mutex_unlock(&lock);
        return -EINVAL;
    }
    if (0 == size) {
        pthread_mutex_unlock(&lock);
        return 0;
    }
    if (offset > GRAY_MAX_FILESIZE || size > (GRAY_MAX_FILESIZE - offset)) {
        pthread_mutex_unlock(&lock);
        return -EFBIG;
    } 
    int bytes_written = gray_write(obj,offset,buf,size);
    if (bytes_written > 0 && offset + bytes_written > obj->length) {
        obj->length = offset + bytes_written;
    }
    pthread_mutex_unlock(&lock);
    return bytes_written;
}

/*
 * grayfs_unlink - Removes the file object named path
 * See unlink(2) man page for details
 */
static int grayfs_unlink(const char *path) {
    pthread_mutex_lock(&lock);
    struct gray_fobj *obj = getFileObject(&root,path);
    if (NULL == obj) {
    pthread_mutex_unlock(&lock);
    return -ENOENT;        
    }
    if (obj->type == GrayDir) {
    pthread_mutex_unlock(&lock);
    return -EISDIR;
    }
    gray_remove(obj);
    pthread_mutex_unlock(&lock);
    return 0;
}

/*
 * grayfs_rename - Renames a file within a single directory.
 * See the rename(2) man page for details.
 *
 * Note:
 * The rename(2) command is quite complex. This implementation supports only
 * the special case where from and to paths have the same parent. If that
 * condition does not hold, just return -ENOTSUP.
 */

static int grayfs_rename(const char *from, const char *to, unsigned int flags) {
    pthread_mutex_lock(&lock);
    char * p1 = strdup(to);
    char * p2 = strdup(to);
    if (NULL == p1 || NULL == p2) {
    free(p1);
    free(p2);
    pthread_mutex_unlock(&lock);
    return -ENOMEM;   
    }
    if (strlen(gray_basename(p1)) >= GRAY_NAME_SIZE) {
        free(p1);
        free(p2);
        pthread_mutex_unlock(&lock);
        return -ENAMETOOLONG;
    }
    struct gray_fobj *from_obj = getFileObject(&root,from);
    if (NULL == from_obj) {
    free(p1);
    free(p2);
    pthread_mutex_unlock(&lock);
    return -ENOENT;
    }
    struct gray_fobj *to_parent = getFileObject(&root, gray_dirname(p2));
    if (NULL == to_parent) {
    free(p1);
    free(p2);
    pthread_mutex_unlock(&lock);
    return -ENOENT;
    }
    if (from_obj->parent != to_parent) {
    free(p2);
    free(p1);
    pthread_mutex_unlock(&lock);
    return -ENOTSUP;
    }
    struct gray_fobj *to_obj = getFileObject(&root, to);
    if (to_obj != NULL && to_obj != from_obj) {
    free(p2);
    free(p1);
    pthread_mutex_unlock(&lock);
    return -EEXIST;  
    }
    strcpy(from_obj->name,gray_basename(p1));
    free(p2);
    free(p1);
    pthread_mutex_unlock(&lock);
    return 0;
}

/*********************************
 *****                       *****
 ***** SPECIAL FILES & LINKS *****
 *****                       *****
 *********************************/


/*
 * grayfs_mknod - Create a special (device) file, FIFO, or socket
 * See the mknod(2) man page for details
 * Ignore the dev number.
 */
static int grayfs_mknod(const char *path, mode_t mode, dev_t rdev) {
    pthread_mutex_lock(&lock);
    if (NULL != getFileObject(&root,path)) {
        pthread_mutex_unlock(&lock);
        return -EEXIST;
    }
    char *p1 = strdup(path);
    char *p2 = strdup(path);
    struct gray_fobj *obj = malloc(sizeof(*obj));
    if (NULL == obj || NULL == p1 || NULL == p2) {
        free(obj);
        free(p1);
        free(p2);
        pthread_mutex_unlock(&lock);
        return -ENOMEM;
    }
    if (strlen(gray_basename(p1)) >= GRAY_NAME_SIZE) {
        free(obj);
        free(p1);
        free(p2);
        pthread_mutex_unlock(&lock);
        return -ENAMETOOLONG;
    };
    init_fobj(obj,GrayDev,gray_basename(p1));
    struct gray_fobj *parent = getFileObject(&root,gray_dirname(p2));
    if (NULL == parent) {
        free(obj);
        free(p1);
        free(p2);
        pthread_mutex_unlock(&lock);
        return -ENOENT;
    }
    if (parent->type != GrayDir) {
        free(obj);
        free(p1);
        free(p2);
        pthread_mutex_unlock(&lock);
        return -ENOTDIR;
    }
    obj->mode = mode;
    gray_insert(parent,obj);
    free(p1);
    free(p2);
    pthread_mutex_unlock(&lock);
    return 0;
}

/*
 * grayfs_link - Create a link (also known as a hard link) to an existing file.
 *
 * Hard links are NOT supported by grayfs.
 * Implementation of hard links is non-trivial and not required for this project.
 */
static int grayfs_link(const char *from, const char *to) {
    // NOT REQUIRED
    printf("grayfs_link: from:%s to:%s\n", from, to);
    return -ENOTSUP;
}

/*
 * grayfs_symlink - Create a symbolic link (also known as a symlink)
 * See the symlink(2) man page for details.
 */
static int grayfs_symlink(const char *from, const char *to) {
    pthread_mutex_lock(&lock);
    if (NULL != getFileObject(&root,to)) {
        pthread_mutex_unlock(&lock);
        return -EEXIST;
    }
    char *p1 = strdup(to);
    char *p2 = strdup(to);
    struct gray_fobj *obj = malloc(sizeof(*obj));
    if (NULL == obj || NULL == p1 || NULL == p2) {
        free(obj);
        free(p1);
        free(p2);
        pthread_mutex_unlock(&lock);
        return -ENOMEM;
    }
    if (strlen(gray_basename(p1)) >= GRAY_NAME_SIZE || strlen(from) >= GRAY_MAX_FILESIZE) {
        free(obj);
        free(p1);
        free(p2);
        pthread_mutex_unlock(&lock);
        return -ENAMETOOLONG;
    };
    init_fobj(obj,GrayLink,gray_basename(p1));
    struct gray_fobj *parent = getFileObject(&root,gray_dirname(p2));
    if (NULL == parent) {
        free(obj);
        free(p1);
        free(p2);
        pthread_mutex_unlock(&lock);
        return -ENOENT;
    }
    if (parent->type != GrayDir) {
        free(obj);
        free(p1);
        free(p2);
        pthread_mutex_unlock(&lock);
        return -ENOTDIR;
    }
    strcpy(obj->content,from);
    obj->length = strlen(from);
    gray_insert(parent,obj);
    free(p1);
    free(p2);
    pthread_mutex_unlock(&lock);
    return 0;
}

/*
 * grayfs_readlink - Return the target of a symbolic link
 * See the readlink(2) man page for details, but note to 
 * return 0 upon success (not the number of characters read as
 * mentioned in the man page). The FUSE buffer MUST be NUL-terminated;
 * size includes the terminator. This differs from ordinary file reads.
 */
static int grayfs_readlink(const char *path, char *buf, size_t size) {
    pthread_mutex_lock(&lock);
    struct gray_fobj *obj = getFileObject(&root,path);
    if (NULL == obj) {
        pthread_mutex_unlock(&lock);
        return -ENOENT;
    }
    if (obj->type != GrayLink || size == 0) {
        pthread_mutex_unlock(&lock);
        return -EINVAL;
    }
    strncpy(buf,obj->content,size-1);
    buf[size-1] = '\0';
    pthread_mutex_unlock(&lock);
    return 0;
}

/*********************************
 *****                       *****
 ***** ACCESS and ATTRIBUTES *****
 *****                       *****
 *********************************/

/*
 * grayfs_chmod - Change the mode (aka permissions) of the file object
 * See chmod(2) man page for details.
 */
static int grayfs_chmod(const char *path, mode_t mode,
                        struct fuse_file_info *fi)
{
    pthread_mutex_lock(&lock);
    struct gray_fobj *obj = getFileObject(&root,path);
    if (NULL == obj){
        pthread_mutex_unlock(&lock);
        return -ENOENT;
    }   
    obj->mode = (obj->mode & S_IFMT) | (mode & 07777);
    pthread_mutex_unlock(&lock);
    return 0;
}

/*
 * grayfs_chown - Change the owner and group of the file object
 * See chown(2) man page for details.
 */
static int grayfs_chown(const char *path, uid_t uid, gid_t gid,
                        struct fuse_file_info *fi)
{
    pthread_mutex_lock(&lock);
    struct gray_fobj *obj = getFileObject(&root,path);
    if (NULL == obj){
    pthread_mutex_unlock(&lock);
    return -ENOENT;
    }
    if (uid != (uid_t)-1) {
        obj->user_id = uid;
    }
    if (gid != (gid_t)-1) {
        obj->group_id = gid;
    }
    pthread_mutex_unlock(&lock);
    return 0;
}

/*
 * grayfs_utimens - Update the last access and modification times of the file
 * See the utime(2) man page for details.
 */
static int grayfs_utimens(const char *path, const struct timespec tv[2],
                   struct fuse_file_info *fi) {
    pthread_mutex_lock(&lock);
    struct gray_fobj *obj = getFileObject(&root,path);
    if (NULL == obj){
    pthread_mutex_unlock(&lock);
    return -ENOENT;
    }
    if (tv[0].tv_nsec == UTIME_NOW) {
        obj->atime = time(NULL);
    }
    else if (tv[0].tv_nsec != UTIME_OMIT) {
        obj->atime = tv[0].tv_sec;
    }
    if (tv[1].tv_nsec == UTIME_NOW) {
        obj->mtime = time(NULL);
    }
    else if (tv[1].tv_nsec != UTIME_OMIT) {
        obj->mtime = tv[1].tv_sec;
    }
    if (tv[0].tv_nsec != UTIME_OMIT || tv[1].tv_nsec != UTIME_OMIT) {
        updateTimes(obj, 0,0,1);
    }
    pthread_mutex_unlock(&lock);
    return 0;
}

/*
 * This structure is used by the FUSE library much like the system call
 * table in the system call handler in Pintos to figure out which
 * functions know how to handle which file system requests.
 */
static const struct fuse_operations grayfs_oper = {
    .init       = grayfs_init,
    .getattr    = grayfs_getattr,
    .access     = grayfs_access,
    .mkdir      = grayfs_mkdir,
    .rmdir      = grayfs_rmdir,
    .readdir    = grayfs_readdir,
    .create     = grayfs_create,
    .truncate   = grayfs_truncate,
    .open       = grayfs_open,
    .read       = grayfs_read,
    .write      = grayfs_write,
    .unlink     = grayfs_unlink,
    .rename     = grayfs_rename,
    .mknod      = grayfs_mknod,
    .link       = grayfs_link,
    .symlink    = grayfs_symlink,
    .readlink   = grayfs_readlink,
    .chown      = grayfs_chown,
    .chmod      = grayfs_chmod,
    .utimens    = grayfs_utimens,
};

static void showUsageMessage(const char *programName)
{
    printf("Usage: %s [options] <mountpoint>\n\n", programName);
    printf("  --direct-io bypasses the file data cache for correctness tests\n");
    printf("FUSE supported options:");
    printf("  -d runs in debug mode\n");
    printf("  -s runs with a single thread (highly recommended for CS481)\n");
    printf("  -f runs in the foreground (highly recommended for CS481)\n");
    printf("\n");
}

int main(int argc, char *argv[])
{
    int ret;
    struct fuse_args args = FUSE_ARGS_INIT(argc, argv);

    printf("GrayFS Booting...\n");

    /* Parse options */
    if (fuse_opt_parse(&args, &options, option_spec, NULL) == -1)
        return 1;

    /* Show help messages. */
    if (options.show_help) {
        showUsageMessage(argv[0]);
        assert(fuse_opt_add_arg(&args, "--help") == 0);
        args.argv[0][0] = '\0';
    }

    ret = fuse_main(args.argc, args.argv, &grayfs_oper, NULL);
    fuse_opt_free_args(&args);

    return ret;
}
