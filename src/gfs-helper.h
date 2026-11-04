/*
 * Long Gray Line File System
 * Copyright (C) 2022 Maria R. Ebling, Ph.D <maria.ebling@westpoint.edu>
 */

#ifndef _GFS_HELPER_H
#define _GFS_HELPER_H 1

#include <sys/types.h>
#include <sys/stat.h>
#include <unistd.h>
#include <stdbool.h>
#include "./grayfs.h"

/*
 * FileType - an enumeration of the different types of file objects.
 */
enum FileType {GrayDir, GrayFile, GrayLink, GrayDev};

/*
 * gray_fobj - a file object in Gray FS
 */
struct gray_fobj {
    enum FileType type;               // Type of the file object (dir, file, link, dev)
    char name[GRAY_NAME_SIZE];        // Name of the file object
    mode_t mode;                      // Mode and file-type indicator
    uid_t user_id;                    // User ID of the file object's owner
    gid_t group_id;                   // Group ID of the file object's group
    time_t atime;                     // Time of last access
    time_t mtime;                     // Time of last modification
    time_t ctime;                     // Time of last status change
    char *extended_attr;              // Initialize dictionary of extended attributes
    char content[GRAY_MAX_FILESIZE];  // Counted bytes; no terminator required
    int length;                       // Logical byte count (0 through GRAY_MAX_FILESIZE)
    int nlink;                        // Number of links
    struct gray_fobj *parent;         // Internal: Used for directory hierarchy
    struct gray_fobj *children;       // Internal: Used for directory hierarchy
    struct gray_fobj *sibling;        // Internal: Used for directory hierarchy
};

char *gray_basename(char *path);
char *gray_dirname(char *path);

// Initialize obj; name is terminated and shorter than GRAY_NAME_SIZE.
void init_fobj(struct gray_fobj* obj, enum FileType type, const char *name);

// Insert the child file object into the parent. Parent must be a GrayDir.
void gray_insert(struct gray_fobj *parent, struct gray_fobj *child);

// Remove and free a heap-allocated child; directories must be empty.
void gray_remove(struct gray_fobj *child);

// Fill the stat_buf with the stat information of the object
void gray_stat(struct gray_fobj *object, struct stat *stat_buf);

/* Byte I/O preconditions (validated by student callbacks):
 * file is a regular file with a valid length; offsets/sizes are nonnegative;
 * writes and truncation fit GRAY_MAX_FILESIZE (write offset <= capacity);
 * reads starting below EOF have size <= length - offset (caller clamps it);
 * buffers hold size bytes and do not overlap file storage. NULL is allowed
 * only when size is zero. These helpers do not validate requests.
 * Write/truncate receive the OLD length; callbacks update it after the call.
 * After a nonempty write, the caller sets length to
 * max(old length, offset + returned count); after truncation, to the requested
 * size. Zero-byte writes leave it alone.
 * Callers must synchronize lookup and use; helpers do not acquire locks.
 */
// Read exactly the caller-clamped size; EOF returns zero. No terminator.
int gray_read(struct gray_fobj *file, void *buffer, off_t offset, size_t size);

// Write exactly size bytes and return size. Zero-fill gaps; preserve the tail.
int gray_write(struct gray_fobj *file, off_t offset,
               const void *buffer, size_t size);

// Zero-fill an extension or discard a tail; caller then sets the byte count.
void gray_truncate(struct gray_fobj *file, off_t size);

// Update the accessed, modified, state change times of the object
void updateTimes(struct gray_fobj *object, bool accessed, bool modified, bool status);

// Lookup without modifying path; NULL on failure (no errno distinction).
// Relative paths start at start; absolute paths require start to be root.
// Does not resolve symlinks, . or ...
// Return the file object specified by path starting at start
struct gray_fobj *gray_child(struct gray_fobj *start, const char *path);

// Return the file object specified by path, traversing from root
struct gray_fobj *getFileObject(struct gray_fobj *root, const char *path);

// Print out a directory listing, a file listing, or the contents of an object */
void printDirFull(struct gray_fobj *directory);
void printObject(struct gray_fobj *object);
void printObjectContent(struct gray_fobj *object);

#endif /* "./gfs-helper.h" included */
