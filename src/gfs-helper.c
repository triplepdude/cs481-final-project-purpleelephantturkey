/*
 * Long Gray Line File System
 * Copyright (C) 2022 Maria R. Ebling, Ph.D <maria.ebling@westpoint.edu>
 */

/*
 * This file contains helper functions so that you don't have to write
 * the C code to maintain the data structures needed to maintain your
 * file system data.
 */

#include <sys/types.h>
#include <sys/stat.h>
#include <unistd.h>

#include <stdlib.h>
#include <stdbool.h>
#include <string.h>
#include <stdio.h>

#include <libgen.h>
#include <assert.h>
#include <time.h>
#include <errno.h>
#include "./grayfs.h"
#include "./pathnames.h"
#include "./gfs-helper.h"
#include "./utils.h"

/*
 * getTypeChar - takes a FileType as input and returns a single character.
 */
char getTypeChar(enum FileType t) {
    char typeChar = '!';
    switch(t) {
        case GrayDir:  typeChar = 'd'; break;
        case GrayFile: typeChar = 'f'; break;
        case GrayLink: typeChar = 'l'; break;
        case GrayDev:  typeChar = 'v'; break;
        default:
            typeChar = '?';
            printf("Received a file type value of %d\n", (int)t);
            break;
    }
    return typeChar;
}

char *gray_dirname(char *path) {
    char *returnValue = NULL;
    returnValue = dirname(path);
    return returnValue;
}

char *gray_basename(char *path) {
    char *returnValue = NULL;
    returnValue = basename(path);
    return returnValue;
}


/*
 * init_fobj - Initializes a file object for GrayFS
 */
void init_fobj(struct gray_fobj* obj, enum FileType type, const char *name) {
    time_t now = time(0);

    assert(obj != NULL);
    assert(name != NULL);
    assert(strlen(name) < GRAY_NAME_SIZE);
    memzero((char *)obj, sizeof(struct gray_fobj));
    obj->type = type;
    strcpy(obj->name, name);
    switch (type) {
        case GrayDir:
            obj->mode = S_IFDIR | 0755;
            obj->nlink = 2;
            //obj->dev = 0;
            break;
        case GrayFile:
            obj->mode = S_IFREG | 0444;
            obj->nlink = 1;
            //obj->dev = 0;
            break;
        case GrayLink:
            obj->mode = S_IFLNK | 0777;
            obj->nlink = 1;
            //obj->dev = 0;
            break;
        case GrayDev:
            obj->mode = S_IFCHR | 0660;
            obj->nlink = 1;
            //obj->dev = 5;
            break;
        default:
            assert(false);
    }
    obj->user_id = getuid();
    obj->group_id = getgid();
    obj->atime = now;
    obj->mtime = now;
    obj->ctime = now;
    obj->extended_attr = NULL;
    memzero(obj->content, GRAY_MAX_FILESIZE);
    obj->length = 0;
    obj->parent = NULL;
    obj->children = NULL;
    obj->sibling = NULL;
}

/*
 * updateTimes - updates the accessed, modified, and status changed attributes
 *               of a grayfs file object
 */
void updateTimes(struct gray_fobj *object, bool accessed, bool modified, bool status) {
    assert(object != NULL);
    time_t now = time(0);
    if (accessed) {
        object->atime = now;
    }
    if (modified) {
        object->mtime = now;
    }
    if (status) {
        object->ctime = now;
    }
}

/*
 * gray_stat - Returns an fstat object based on the attributes of a file object
 *
 * We can ignore the st_dev, st_blksize, and st_ino.
 */
void gray_stat(struct gray_fobj *object, struct stat *stat_buf) {
    memzero((char *)stat_buf, sizeof(struct stat));
    stat_buf->st_mode = object->mode;
    stat_buf->st_nlink = object->nlink;
    stat_buf->st_uid = object->user_id;
    stat_buf->st_gid = object->group_id;
    stat_buf->st_size = object->length;
    stat_buf->st_atime = object->atime;
    stat_buf->st_mtime = object->mtime;
    stat_buf->st_ctime = object->ctime;
}

/*
 * getFileObject - Get the file object referenced by path
 */
struct gray_fobj *getFileObject(struct gray_fobj *root, const char *path) {
    return gray_child(root, path);
}

/* Find a matching entry in a linked list of children. */
struct gray_fobj *matchChild(struct gray_fobj *children, char *name) {
    struct gray_fobj *child = children;
    while (child != NULL && strcmp(child->name, name) != 0)
        child = child->sibling;
    return child;
}

/* Paths are relative to start, or absolute when start is the root object.
 * Components are names; lookup does not follow symlinks or resolve . and ...
 * NULL means lookup failed. Callbacks must determine the appropriate errno.
 */
struct gray_fobj *gray_child(struct gray_fobj *start, const char *path) {
    assert(start != NULL);
    assert(path != NULL);
    char *components[GRAY_MAX_DEPTH] = {0};
    int depth = extractComponents(path, components);
    if (depth <= 0) return NULL;

    struct gray_fobj *object = start;
    int first = 0;
    if (strcmp(components[0], "/") == 0) {
        if (strcmp(start->name, "/") != 0) object = NULL;
        first = 1;
    }
    for (int i = first; i < depth && object != NULL; i++) {
        if (object->type != GrayDir) {
            object = NULL;
            break;
        }
        object = matchChild(object->children, components[i]);
    }
    for (int i = 0; i < depth; i++) free(components[i]);
    return object;
}

/*
 * Directory hierarchy
 */
struct gray_fobj* gray_findLastSibling(struct gray_fobj *parent) {
    assert(parent != NULL);

    struct gray_fobj *nextChild = parent->children;
    struct gray_fobj *lastChild = NULL;
    while (nextChild != NULL) {
        lastChild = nextChild;
        nextChild = nextChild->sibling;
    }
    return lastChild;
}

/*
 * gray_findOlderSibling - return the older sibling of child
 *
 * Returns NULL if there are no older children.
 */
struct gray_fobj* gray_findOlderSibling(struct gray_fobj *parent, struct gray_fobj *child) {
    assert(parent != NULL);
    assert(parent->children != NULL);
    assert(child != NULL);
    assert(child->parent == parent);

    struct gray_fobj *nextChild = parent->children;
    struct gray_fobj *olderSibling = NULL;
    while ((nextChild != NULL) && (nextChild != child)) {
        olderSibling = nextChild;
        nextChild = nextChild->sibling;
    }
    return olderSibling;
}

/*
 * gray_insert - Insert a child object into the parent object
 */
void gray_insert(struct gray_fobj *parent, struct gray_fobj *child) {
    assert(parent != NULL);
    assert(parent->type == GrayDir);
    assert(child != NULL);
    assert(child->sibling == NULL);
    assert(child->parent == NULL);
    assert(child->children == NULL);

    /* Set up the directory hierarchy */
    child->parent = parent;
    if (child->type == GrayDir) parent->nlink++;

    /* Insert this child in the proper location */
    if (parent->children == NULL) {
        /* Add the first child */
        parent->children = child;
    } else {
        /* Add this child to the end of the list of children */
        struct gray_fobj *lastSibling;
        lastSibling = gray_findLastSibling(parent);
        assert(lastSibling->sibling == NULL);
        lastSibling->sibling = child;
    }
}

/*
 * gray_remove - Remove a child object from the parent object
 */
void gray_remove(struct gray_fobj *object) {
    assert(object != NULL);
    assert(object->parent != NULL);

    struct gray_fobj *parent = object->parent;
    struct gray_fobj *olderSibling = gray_findOlderSibling(parent, object);

    if (object->type == GrayDir) {
        assert(object->children == NULL);
        parent->nlink--;
    }

    if (olderSibling == NULL) {
        /*
         * There are no older siblings.
         * We just need to set the parent's children pointer to point at the
         * next younger child, which may be NULL.
         */
        parent->children = object->sibling;
    } else {
        /*
         * There is an older sibling.
         * We need to set the older sibling's sibling pointer to point at
         * the object's sibling pointer (the next younger child), which may
         * be NULL.
         */
        olderSibling->sibling = object->sibling;
    }

    // Free the object's memory
    free(object);
}

struct gray_fobj *find(struct gray_fobj *directory, char *name) {
    struct gray_fobj *thisObject;
    int nameLength = strlen(name);

    assert(directory != NULL);
    assert(nameLength != 0);
    thisObject = directory->children;
    while ((thisObject != NULL) && strncmp(name, thisObject->name, GRAY_NAME_SIZE)) {
        thisObject = thisObject->sibling;
    }
    return thisObject;
}

void printDirElements(struct gray_fobj *directory) {
    struct gray_fobj *child = NULL;

    assert(directory != NULL);
    assert(directory->type == GrayDir);


    printf("%s:\n", directory->name);

    child = directory->children;
    while (child != NULL) {
        printf("  %s: %c\n", child->name, getTypeChar(child->type));
        child = child->sibling;
    }
    printf("\n");
}

void printDirFull(struct gray_fobj *directory) {
    struct gray_fobj *child = NULL;

    printDirElements(directory);
    child = directory->children;
    while (child != NULL) {
        if (child->type == GrayDir) {
            printDirFull(child);
        }
        child = child->sibling;
    }

}

void printObject(struct gray_fobj *object) {
    char timeBuffer[20];
    assert(object != NULL);
    struct tm modified;
    localtime_r(&object->mtime, &modified);
    strftime(timeBuffer, sizeof(timeBuffer), "%Y-%m-%d %H:%M:%S", &modified);
    printf("%c %d %d %d %s %s\n", getTypeChar(object->type), object->user_id, object->group_id, object->length, timeBuffer, object->name);
}

void printObjectContent(struct gray_fobj *object) {
    assert(object != NULL);
    assert(object->type == GrayFile);
    assert(object->length >= 0 && object->length <= GRAY_MAX_FILESIZE);
    printf("Object name: %s\n", object->name);
    printf("Object content (%d bytes, hex):", object->length);
    for (int i = 0; i < object->length; i++)
        printf(" %02x", (unsigned char)object->content[i]);
    printf("\n");
}

/* Callbacks validate requests, clamp reads to EOF, and synchronize access.
 * Write/truncate use the old logical length; callers update it afterward.
 * These helpers do not validate arguments or update the logical length.
 */
int gray_read(struct gray_fobj *file, void *buffer, off_t offset, size_t size) {
    if (size == 0) return 0;
    updateTimes(file, true, false, false);
    if (offset >= file->length) return 0;
    memcpy(buffer, file->content + offset, size);
    return (int)size;
}

int gray_write(struct gray_fobj *file, off_t offset,
               const void *buffer, size_t size) {
    if (size == 0) return 0;
    if (offset > file->length) {
        memset(file->content + file->length, 0, (size_t)(offset - file->length));
    }
    memcpy(file->content + offset, buffer, size);
    updateTimes(file, false, true, true);
    return (int)size;
}

void gray_truncate(struct gray_fobj *file, off_t size) {
    if (size == file->length) return;
    size_t start = size < file->length ? (size_t)size : (size_t)file->length;
    memset(file->content + start, 0, GRAY_MAX_FILESIZE - start);
    updateTimes(file, false, true, true);
}
