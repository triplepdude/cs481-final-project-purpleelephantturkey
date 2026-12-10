# Builds the benchmark driver.  GrayFS itself is built by ../src/Makefile.
CC = gcc
CFLAGS = -O2 -Wall -Wextra -Werror -std=gnu11

.PHONY: all clean
all: fsbench

fsbench: fsbench.c
	$(CC) $(CFLAGS) -o $@ $< -lm

clean:
	rm -f fsbench
