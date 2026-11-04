/*
 * Long Gray Line File System
 * Copyright (C) 2022 Maria R. Ebling, Ph.D <maria.ebling@westpoint.edu>
 */

/*
 * This file contains helpers specifically to help manage pathnames.
 * You should NOT need to make changes here.
 */

#include <assert.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include "grayfs.h"
#include "pathnames.h"

/* Destination holds GRAY_NAME_SIZE bytes. Input does not start with '/'. */
void getNextComponent(const char *path, char *component) {
    assert(path != NULL && component != NULL);
    assert(path[0] != '/');
    size_t length = strcspn(path, SEPARATOR);
    assert(length < GRAY_NAME_SIZE);
    memcpy(component, path, length);
    component[length] = '\0';
}

/* Destination holds GRAY_MAX_PATHLENGTH bytes and does not overlap path. */
void stripFirstComponent(const char *path, char *remainder) {
    assert(path != NULL && remainder != NULL);
    assert(strlen(path) < GRAY_MAX_PATHLENGTH);
    const char *next = path;
    while (*next == TOKEN) next++;
    next += strcspn(next, SEPARATOR);
    while (*next == TOKEN) next++;
    strcpy(remainder, next);
}

/* No tokenizer state is shared between calls or threads. Absolute paths
 * include '/' as the first component; repeated and trailing slashes are ignored.
 * On failure all allocated components are freed and every output is NULL.
 */
int extractComponents(const char *path, char *components[]) {
    assert(path != NULL && components != NULL);
    int depth = 0;
    int error = -ENAMETOOLONG;
    for (int i = 0; i < GRAY_MAX_DEPTH; i++) components[i] = NULL;
    if (strnlen(path, GRAY_MAX_PATHLENGTH) == GRAY_MAX_PATHLENGTH)
        return error;

    const char *next = path;
    if (*next == TOKEN) {
        components[depth] = strdup(SEPARATOR);
        if (components[depth] == NULL) return -ENOMEM;
        depth++;
    }
    while (*next != '\0') {
        while (*next == TOKEN) next++;
        if (*next == '\0') break;
        size_t length = strcspn(next, SEPARATOR);
        if (length >= GRAY_NAME_SIZE || depth == GRAY_MAX_DEPTH) goto fail;
        components[depth] = malloc(length + 1);
        if (components[depth] == NULL) {
            error = -ENOMEM;
            goto fail;
        }
        memcpy(components[depth], next, length);
        components[depth][length] = '\0';
        depth++;
        next += length;
    }
    return depth;

fail:
    for (int i = 0; i < depth; i++) {
        free(components[i]);
        components[i] = NULL;
    }
    return error;
}
