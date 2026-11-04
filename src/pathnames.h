/*
 * Long Gray Line File System
 * Copyright (C) 2022 Maria R. Ebling, Ph.D <maria.ebling@westpoint.edu>
 */

#ifndef _PATHNAMES_H
#define _PATHNAMES_H

void getNextComponent(const char *path, char *component);
void stripFirstComponent(const char *path, char *remainder);
int extractComponents(const char *path, char *components[]);

/* extractComponents returns a count, -ENAMETOOLONG, or -ENOMEM.
 * Input is not modified. Caller supplies GRAY_MAX_DEPTH pointers and frees
 * the returned components on success. Root counts toward GRAY_MAX_DEPTH.
 * Names hold at most GRAY_NAME_SIZE - 1 bytes. Empty paths yield zero.
 * All output pointers are NULL on error. */

#endif /* "./pathnames.h" included */
