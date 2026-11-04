/*
 * Long Gray Line File System
 * Copyright (C) 2022 Maria R. Ebling, Ph.D <maria.ebling@westpoint.edu>
 */

#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "gfs-helper.h"

static void test_bytes(void) {
    struct gray_fobj file;
    init_fobj(&file, GrayFile, "binary");
    unsigned char payload[GRAY_MAX_FILESIZE];
    for (size_t i = 0; i < sizeof(payload); i++) payload[i] = (unsigned char)i;
    struct { unsigned char before, bytes[GRAY_MAX_FILESIZE], after; } out;
    memset(&out, 0xa5, sizeof(out));
    assert(gray_read(&file, out.bytes, 0, 1) == 0);
    assert(out.bytes[0] == 0xa5);
    assert(gray_write(&file, 0, payload, sizeof(payload)) == sizeof(payload));
    assert(file.length == 0);  // Helpers leave length management to the caller.
    file.length = GRAY_MAX_FILESIZE;
    struct stat st;
    gray_stat(&file, &st);
    assert(st.st_size == GRAY_MAX_FILESIZE && st.st_nlink == 1);
    assert(gray_read(&file, out.bytes, 0, sizeof(out.bytes)) == sizeof(payload));
    assert(memcmp(out.bytes, payload, sizeof(payload)) == 0);
    assert(out.before == 0xa5 && out.after == 0xa5);

    unsigned char small[] = {0xa5, 0xa5, 0xa5};
    assert(gray_read(&file, small + 1, 255, 1) == 1);
    assert(small[0] == 0xa5 && small[1] == 255 && small[2] == 0xa5);
    memset(out.bytes, 0xa5, sizeof(out.bytes));
    assert(gray_read(&file, out.bytes, GRAY_MAX_FILESIZE - 1, 1) == 1);
    assert(out.bytes[0] == 255 && out.bytes[1] == 0xa5);
    assert(gray_read(&file, small, GRAY_MAX_FILESIZE, sizeof(small)) == 0);
    assert(gray_read(&file, small, GRAY_MAX_FILESIZE + 100, sizeof(small)) == 0);
    assert(gray_read(&file, NULL, 0, 0) == 0);

    unsigned char replacement[] = {0xff, 0, 0x80};
    file.atime = file.mtime = file.ctime = 1;
    assert(gray_write(&file, 10, replacement, sizeof(replacement)) == 3);
    assert(file.length == GRAY_MAX_FILESIZE && file.atime == 1);
    assert(file.mtime != 1 && file.ctime != 1);
    assert(memcmp(file.content + 10, replacement, sizeof(replacement)) == 0);
    assert((unsigned char)file.content[13] == payload[13]);
    file.atime = 1;
    assert(gray_read(&file, small, 0, 1) == 1 && file.atime != 1);

    gray_truncate(&file, 2);
    assert(file.length == GRAY_MAX_FILESIZE);
    file.length = 2;
    gray_stat(&file, &st);
    assert(file.length == 2 && st.st_size == 2);
    gray_truncate(&file, GRAY_MAX_FILESIZE);
    assert(file.length == 2);
    file.length = GRAY_MAX_FILESIZE;
    assert(file.length == GRAY_MAX_FILESIZE);
    for (int i = 2; i < file.length; i++) assert(file.content[i] == 0);
    gray_truncate(&file, 0);
    assert(file.length == GRAY_MAX_FILESIZE);
    file.length = 0;
    assert(gray_write(&file, 20, NULL, 0) == 0 && file.length == 0);
    assert(gray_write(&file, GRAY_MAX_FILESIZE, NULL, 0) == 0);
    assert(gray_write(&file, 5, replacement, sizeof(replacement)) == 3);
    assert(file.length == 0);
    file.length = 8;
    for (int i = 0; i < 5; i++) assert(file.content[i] == 0);
    assert(memcmp(file.content + 5, replacement, sizeof(replacement)) == 0);
    gray_stat(&file, &st);
    assert(st.st_size == 8);
}

static struct gray_fobj *new_object(enum FileType type, const char *name) {
    struct gray_fobj *object = malloc(sizeof(*object));
    assert(object != NULL);
    init_fobj(object, type, name);
    return object;
}

static void test_tree(void) {
    struct gray_fobj root;
    init_fobj(&root, GrayDir, "/");
    struct gray_fobj *dir = new_object(GrayDir, "dir");
    struct gray_fobj *first = new_object(GrayFile, "first");
    struct gray_fobj *middle = new_object(GrayFile, "middle");
    struct gray_fobj *last = new_object(GrayFile, "last");
    gray_insert(&root, dir);
    gray_insert(dir, first);
    gray_insert(dir, middle);
    gray_insert(dir, last);
    assert(root.nlink == 3 && dir->nlink == 2);
    struct stat st;
    gray_stat(&root, &st);
    assert(st.st_nlink == 3 && st.st_size == 0);
    for (int i = 0; i < 100; i++) assert(gray_child(&root, "/") == &root);
    assert(getFileObject(&root, "/dir/first") == first);
    assert(gray_child(&root, "/dir") == dir);
    assert(gray_child(dir, "first") == first);
    assert(gray_child(&root, "/missing/file") == NULL);
    assert(gray_child(&root, "/dir/missing") == NULL);
    assert(gray_child(&root, "/dir/first/child") == NULL);
    assert(gray_child(&root, "") == NULL);
    gray_remove(middle);
    assert(first->sibling == last);
    gray_remove(first);
    assert(dir->children == last);
    gray_remove(last);
    assert(dir->children == NULL);
    gray_remove(dir);
    assert(root.children == NULL && root.nlink == 2);

    struct gray_fobj link;
    init_fobj(&link, GrayLink, "link");
    memcpy(link.content, "target", 6);
    link.length = 6;
    gray_stat(&link, &st);
    assert(st.st_size == 6 && st.st_nlink == 1 && S_ISLNK(st.st_mode));
}

int main(void) {
    test_bytes();
    test_tree();
    puts("gfs-helper tests passed");
    return 0;
}
