CC = gcc
CPPFLAGS += -D_FILE_OFFSET_BITS=64
CFLAGS = -Wall -Werror -g
FUSE_CFLAGS = $(shell pkg-config fuse3 --cflags)
FUSE_LIBS = $(shell pkg-config fuse3 --libs)
HELPER_OBJS = gfs-helper.o pathnames.o utils.o

.PHONY: all test clean
all: gfs-helper-test grayfs pathnames-test

test: pathnames-test gfs-helper-test
	./pathnames-test
	./gfs-helper-test

grayfs: grayfs.c $(HELPER_OBJS) grayfs.h gfs-helper.h pathnames.h utils.h
	$(CC) $(CPPFLAGS) $(CFLAGS) $(FUSE_CFLAGS) $(LDFLAGS) -o $@ grayfs.c $(HELPER_OBJS) $(FUSE_LIBS) $(LDLIBS)

gfs-helper-test: gfs-helper-test.o $(HELPER_OBJS)
	$(CC) $(CFLAGS) $(LDFLAGS) -o $@ $^ $(LDLIBS)

pathnames-test: pathnames-test.o pathnames.o
	$(CC) $(CFLAGS) $(LDFLAGS) -o $@ $^ -pthread $(LDLIBS)

pathnames-test.o: CFLAGS += -pthread

gfs-helper.o gfs-helper-test.o: gfs-helper.h grayfs.h pathnames.h utils.h
pathnames.o pathnames-test.o: pathnames.h grayfs.h
utils.o: utils.h

clean:
	rm -f gfs-helper-test grayfs pathnames-test *.o
