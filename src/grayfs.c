/*
 * Long Gray Line File System
 * Copyright (C) 2022, 2023 Maria R. Ebling, Ph.D <maria.ebling@westpoint.edu>
 * Copyright (C) 2026 _______fill in your name and email address here_________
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
 * Note: We use a simplified getattr. See comments in TODO.
 */
static int grayfs_getattr(const char *path, struct stat *stbuf,
                          struct fuse_file_info *fi)
{
    // TODO
    // Find the gray_fobj associated with path using gray_child helper function
    // Fill in stbuf with its stat information using gray_stat helper function
    printf("getattr: %s\n", path);
    return -ENOTSUP;
}

/*
 * grayfs_access - Checks whether the calling process can access the path.
 */
static int grayfs_access(const char* path, int mask) {
    // TODO: This function is optional.
    printf("grayfs_access: %s\n", path);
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
    // TODO
    printf("grayfs_mkdir: Creating %s\n", path);
    return -ENOTSUP;
}

/* grayfs_rmdir - Remove the directory of the given name
 *
 * See the rmdir(2) man page for details
 * This function is required for any reasonable read-write file system.
 * It should succeed ONLY if the directory is empty except for "." & "..".
 */
static int grayfs_rmdir(const char *path) {
    // TODO
    printf("grayfs_rmdir *%s*\n", path);
    return -ENOTSUP;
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
    // TODO
    // Ignore the 'flags' parameter
    // Always send a zero to the filler function's offset
    printf("grayfs_readdir: *%s*\n", path);
    return -ENOTSUP;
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
    // TODO
    printf("grayfs_create: %s\n", path);
    return -ENOTSUP;
}

/*
 * grayfs_truncate - Truncates the file object named path to the specified size
 * See the truncate(2) man page for details.
 */
static int grayfs_truncate(const char *path, off_t size,
                           struct fuse_file_info *fi)
{
    // TODO: Validate type and size. Call gray_truncate with the old length,
    // then set the object length to the requested size.
    printf("grayfs_truncate: path:%s size:%jd\n", path, (intmax_t)size);
    return -ENOTSUP;
}

/*
 * grayfs_open - Opens the file object named path
 * See open(2) man page for details.
 */
static int grayfs_open(const char *path, struct fuse_file_info *fi) {
    // TODO
    /*
     * Note: A real file system would check that the open flags in
     * the system call request are permitted based on the mode of
     * the file. Our simple file system will omit this check, though
     * implementing this optional feature does not replace any
     * required callback behavior.
     */
    printf("grayfs_open: path:%s\n", path);
    return -ENOTSUP;
}

/*
 * grayfs_read: Reads from a file
 * See read(2) man page for details.
 */
static int grayfs_read(const char *path, char *buf, size_t size, off_t offset,
                       struct fuse_file_info *fi)
{
    // TODO: Validate type and offset, then clamp size to the bytes before EOF
    // before calling gray_read. Return zero at or beyond EOF.
    // Copy only the returned byte count; do not append a terminator.
    printf("grayfs_read: path:%s size:%zu, offset: %jd\n", path, size, (intmax_t)offset);
    return -ENOTSUP;
}

/*
 * grayfs_write: Writes to the file named path size bytes from the buf buffer
 * See write(2) man page for details.
 */
static int grayfs_write(const char *path, const char *buf, size_t size,
                        off_t offset, struct fuse_file_info *fi) {
    // TODO: Validate type, offset, and size before calling gray_write.
    // Pass the old object length; afterward update length for a nonempty write.
    // buf contains exactly size bytes; it is not a C string.
    printf("grayfs_write: path:%s size:%zu offset: %jd\n", path, size, (intmax_t)offset);
    return -ENOTSUP;
}

/*
 * grayfs_unlink - Removes the file object named path
 * See unlink(2) man page for details
 */
static int grayfs_unlink(const char *path) {
    // TODO
    printf("grayfs_unlink: path:%s\n", path);
    return -ENOTSUP;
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
    // TODO
    printf("grayfs_rename: from:%s to:%s flags:%d\n", from, to, flags);
    return -ENOTSUP;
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
    // TODO
    printf("grayfs_mknod: path:%s mode:%d, dev: %d\n", path, (int)mode, (int)rdev);
    return -ENOTSUP;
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
    // TODO
    printf("grayfs_symlink: from:%s to:%s\n", from, to);
    return -ENOTSUP;
}

/*
 * grayfs_readlink - Return the target of a symbolic link
 * See the readlink(2) man page for details, but note to 
 * return 0 upon success (not the number of characters read as
 * mentioned in the man page). The FUSE buffer MUST be NUL-terminated;
 * size includes the terminator. This differs from ordinary file reads.
 */
static int grayfs_readlink(const char *path, char *buf, size_t size) {
    // TODO
    printf("grayfs_readlink: path:%s size:%zu\n", path, size);
    return -ENOTSUP;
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
    // TODO
    printf("grayfs_chmod: path:%s mode:%d\n", path, (int)mode);
    return -ENOTSUP;
}

/*
 * grayfs_chown - Change the owner and group of the file object
 * See chown(2) man page for details.
 */
static int grayfs_chown(const char *path, uid_t uid, gid_t gid,
                        struct fuse_file_info *fi)
{
    // TODO
    printf("grayfs_chown: path:%s uid:%d, gid: %d\n", path, (int)uid, (int)gid);
    return -ENOTSUP;
}

/*
 * grayfs_utimens - Update the last access and modification times of the file
 * See the utime(2) man page for details.
 */
static int grayfs_utimens(const char *path, const struct timespec tv[2],
                   struct fuse_file_info *fi) {
    // TODO
    printf("grayfs_utimens: %s\n", path);
    return -ENOTSUP;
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

/*
 * TODO
 * Notice that the main function for grayfs has been written for you.
 * No changes required.
 */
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
