/*
 * Long Gray Line File System
 * Copyright (C) 2022 Maria R. Ebling, Ph.D <maria.ebling@westpoint.edu>
 */

#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "grayfs.h"
#include "pathnames.h"

static void check(const char *path, int count, const char *expected[]) {
    char original[GRAY_MAX_PATHLENGTH];
    strcpy(original, path);
    char *parts[GRAY_MAX_DEPTH];
    assert(extractComponents(path, parts) == count);
    assert(strcmp(original, path) == 0);
    for (int i = 0; i < count; i++) {
        assert(strcmp(parts[i], expected[i]) == 0);
        free(parts[i]);
    }
    for (int i = count; i < GRAY_MAX_DEPTH; i++) assert(parts[i] == NULL);
}

static void *parse_repeatedly(void *unused) {
    (void)unused;
    const char *expected[] = {"/", "usr", "local", "bin"};
    for (int i = 0; i < 1000; i++) check("/usr/local/bin/", 4, expected);
    return NULL;
}

int main(void) {
    const char *absolute[] = {"/", "usr", "local", "bin"};
    const char *relative[] = {"usr", "local", "bin"};
    const char *root[] = {"/"};
    const char *dot[] = {".", "foo"};
    check("/usr/local/bin", 4, absolute);
    check("usr/local/bin/", 3, relative);
    check("//usr///local/bin//", 4, absolute);
    check("/", 1, root);
    check("", 0, NULL);
    check("./foo", 2, dot);
    char component[GRAY_NAME_SIZE];
    char remainder[GRAY_MAX_PATHLENGTH];
    getNextComponent("file/child", component);
    assert(strcmp(component, "file") == 0);
    getNextComponent("", component);
    assert(component[0] == 0);
    stripFirstComponent("/file/child", remainder);
    assert(strcmp(remainder, "child") == 0);
    stripFirstComponent("file/", remainder);
    assert(remainder[0] == 0);

    char boundary[GRAY_NAME_SIZE + 1];
    memset(boundary, 'x', GRAY_NAME_SIZE - 1);
    boundary[GRAY_NAME_SIZE - 1] = 0;
    const char *long_name[] = {boundary};
    check(boundary, 1, long_name);
    boundary[GRAY_NAME_SIZE - 1] = 'x';
    boundary[GRAY_NAME_SIZE] = 0;
    char *parts[GRAY_MAX_DEPTH];
    assert(extractComponents(boundary, parts) == -ENAMETOOLONG);
    for (int i = 0; i < GRAY_MAX_DEPTH; i++) assert(parts[i] == NULL);

    char deep[GRAY_MAX_PATHLENGTH] = "/";
    for (int i = 1; i < GRAY_MAX_DEPTH; i++) strcat(deep, "d/");
    int count = extractComponents(deep, parts);
    assert(count == GRAY_MAX_DEPTH);
    for (int i = 0; i < count; i++) free(parts[i]);
    strcat(deep, "extra");
    assert(extractComponents(deep, parts) == -ENAMETOOLONG);
    for (int i = 0; i < GRAY_MAX_DEPTH; i++) assert(parts[i] == NULL);
    char overlong[GRAY_MAX_PATHLENGTH + 1];
    memset(overlong, 'x', sizeof(overlong) - 1);
    overlong[sizeof(overlong) - 1] = 0;
    assert(extractComponents(overlong, parts) == -ENAMETOOLONG);

    pthread_t threads[4];
    for (int i = 0; i < 4; i++)
        assert(pthread_create(&threads[i], NULL, parse_repeatedly, NULL) == 0);
    for (int i = 0; i < 4; i++) assert(pthread_join(threads[i], NULL) == 0);
    puts("pathname tests passed");
    return 0;
}
