# Final Project: File system in Linux

*Individual effort (250 pts, plus up to 30 bonus points)*

:warning: Stanford's Measure of Software Similarity (MOSS) system will be used on this assignment, per [EECS Policy Letter #10](https://usarmywestpoint.sharepoint.com/:b:/r/sites/eecs.cadet/Shared%20Documents/1%20-%20EECS%20Policies/%2310%20Software%20Tools%20to%20Detect%20Similarities%2020260813.pdf?d=w5ff630086f6b4814a25bb5f0f69c8008&csf=1&web=1&e=jW1dgx). My intent in using this tool is as a deterrent.

*30 bonus points if you turn it in NLT 0600 on the early deadline (no grace/late days permitted for the extra credit)*

---

During this final project, you will move away from working in Pintos and apply your newfound skills to a production environment, working directly on Linux. You will modify a skeleton file system implementation that we provide to add support for an in-memory file system, called GrayFS.

GrayFS is written in C and uses the File system in USErspace (FUSE) library. Many experimental file systems start life as a user-space file system and only move into the kernel if/when they have proven successful. GrayFS keeps the contents of its files and directories in memory. When the file system is unmounted, the files are gone. Once your work is complete, users will be able to mount your file system into the Linux directory tree and use standard Unix utilities, such as `mkdir`, `cd`, `cat`, `echo`, and `ls` to view the files contained therein.

## Assumptions

* You have completed `Phase 3`
* You have accepted the `final-project` assignment in Classroom 50.

## Artifacts

You must submit the following artifacts in GitHub **NLT 0600 on the due date**:

* Source code
* Benchmarking write-up, in [write-up.md](write-up.md)
* Reflection, in [reflection.md](reflection.md)
* e-Acknowledgement Statement, in [DAAW.md](DAAW.md) (must be the final commit)

## Large Language Model Teaming

Read this section thoroughly before proceeding.

For this phase, limited LLM usage permitted with different HAT levels on different parts as follows:

* For implementing GrayFS, we will use a CS481-specific agent configured for HAT level 2. It may be helpful in giving you high-level guidance and where to start. It may also be helpful in debugging when your code is not doing what you expect it to do. If you decide to use the agent, it is your responsibility to make sure that you learn how to create a user-level file system. You will likely be tested on your understanding on the in-class portion of the project.
* For the file system benchmark portion, however, you may use HAT level 3. GenAI can create the benchmark for you, but you have to ensure that it is a valid file system benchmark and it does what you think it is doing.

For HAT Level 02, you have two GenAI options for you to use:

1. Microsoft Copilot: [CS481-AY271-L02](https://m365.cloud.microsoft/chat/?titleId=T_39210de5-e59a-315f-f1c6-fb533c61e346)
1. ChatGPT on GenAI.mil [CS481-AY271-L02-gpt-5.6-terra](https://chatgpt.genai.mil/g/g-f063ac5e45034497b0fad0ca72fd2232)

For HAT level 03, you are free to choose a model and provider.

If at all possible, provide a transcript of your session(s). If sharing transcripts is not posssible, instruct your agent to generate a summary of the conversation. In either case, fully document the assistance you received in your DAAW.md.

Be aware that [reflection.md](reflection.md) asks how it went. We look forward to reading about your experiences.

## Background

UNIX presents a single file system tree to its users. Branches within this tree might actually exist in a number of places, such as disks or network locations, but UNIX abstracts this away. The administrative act of grafting a device's file system onto the UNIX file system tree is called _mounting_.

You can observe what devices make up a particular UNIX computer's file system by running the following command:

```
mount
```

Of particular interest in this command's output are columns one and three. Column one indicates the device mounted; for example, `/dev/sda1`, the first partition (`1`) on the first (`a`) internal spinning disk (`sd`). Column three indicates where the device is mounted; for example, `/boot`. The logical location in the file system at which a device is mounted is called a _mount point_.  All file systems begin in a root directory (`/`).

Introducing a new file system is a matter of running: `mount <device> <mount point>`. GrayFS takes care of mounting your file system at the mount point that you specify on the command line. Not all directories in Linux can support mounting a file system. We have given you a special place in which to create your mount point: `/data/CS481/cadets/<first.last>`. You should make a new directory called `gfs` (or whatever you like) within your mount directory.

> :warning: N.B. The mount point directory (e.g., `gfs`) MUST be empty.

Removing a device from the file system when using FUSE is typically a matter of running: `fusermount3 -u <mount point>` (or `fusermount -u` on systems using that command name).

> :warning: N.B. With this assignment, **you** are responsible for unmounting the file system when you are done testing or using it, even though you don't explicitly mount it.

If you run into problem unmounting, you can create a new mount point (e.g., `gfs2`) and keep working; this should (hopefully!) be rare. Any mess that is left behind will be cleaned up at the next reboot.

### User-Level File Systems

The code that implements a file system has historically existed in the UNIX kernel, but Linux and other variants of UNIX have support for file systems that are implemented in user space. When a file system is in user space, the UNIX kernel makes calls to a user-space program that in turn interprets a file system for the kernel, almost like a "reverse system call". There are advantages (e.g., ease of implementation, protection against buggy new file systems) and disadvantages (e.g., security, performance) of this approach. Over time, as file systems mature, they are often moved into the kernel to achieve better performance.

### FUSE

Build from the repository root. You need a C compiler, Make, pkg-config, and
FUSE 3 development headers/libraries (`libfuse3-dev` on Debian/Ubuntu), plus a
working FUSE device in your Linux/WSL environment.

```shell
make -C src
make -C src test
```

The provided tests exercise the supplied helpers without mounting a filesystem.
They do not test or complete your FUSE callbacks. The starter builds, but most
mounted operations will return "Operation not supported" until you implement them.

FUSE is one example of a system for supporting user-level file systems. You can learn more about FUSE in its GitHub [repository](https://github.com/libfuse/libfuse) and you will find a couple of examples of FUSE file systems under `examples` in that same repository.

We have provided you with a skeleton FUSE module, called `grayfs.c`, which you should find in your repo. We have also provided you a place to create your mount point, called `/data/CS481/cadets/<first.last>` where you need to substitute your first and last name. Within this directory, you can create a mount point using `mkdir -p /data/CS481/cadets/<first.last>/<mount-point>` where `<mount-point>` might be "gfs". From a shell, enter your coding directory (i.e., the directory into which you cloned the repository) and run:

```
cd <your-coding-directory>
mkdir <mount-point>
```

Then, to run your file system, move over to your coding directory (i.e., the directory into which you cloned the repository) and run grayfs:

```
cd <your-coding-directory>
./src/grayfs -s -f /data/CS481/cadets/<first.last>/<mount-point>
```

You can now cd into `/data/CS481/cadets/<first.last>/<mount-point>` and use it like any other directory.

The `grayfs` command above mounts an in-memory file system at your mount point with the following options:

* Your file system will run in single-threaded mode ('-s'), which avoids many race conditions and other complications!
* Your file system remains in the foreground ('-f'), which will enable your printf statements to appear.
* You can also enable FUSE debugging output ('-d').

Once you have completed implementation of GrayFS, you should be able to run commands, such as the following:

```
cd /data/CS481/cadets/<first.last>/<mount-point>
ls
echo "some content" > /data/CS481/cadets/<first.last>/<mount-point>/file
cat /data/CS481/cadets/<first.last>/<mount-point>/file
ls -la /data/CS481/cadets/<first.last>/<mount-point>
strace ls /data/CS481/cadets/<first.last>/<mount-point>      # This might help you debug!
```
### FUSE on Windows WSL

You are encouraged to complete this phase using the WSL environment prescribed in the course "Setup Dev Env" instructions.
Using the WSL environment will alleviate some of the issues that occur when you are not able to unmount your file system cleanly.

When setting up your mount point within WSL, make sure you are in your linux home directory.
You can move into your home directory by using the `cd` command with no arguments.

From your home directory create a directory for your mount point as described above, in this example the name of the mount point is `gfs`.

```shell
cd
mkdir gfs
```

Then, to run your file system, move to your coding (source) directory and run grayfs, same as above:

```shell
cd <your-coding-directory>
./src/grayfs -s -f $HOME/gfs
```

As above you can execute file system commands from within your mount point.

```shell
cd $HOME/gfs
ls
echo "some content" > file
cat file
ls -la $HOME/gfs
strace ls $HOME/gfs      # This might help you debug!
```


### Introduction to GrayFS

We have provided some helper functions to support your in-memory file system. Look at the definitions in `gfs-helper.h`. You will find `struct gray_fobj`. This structure manages file system objects, like files, directories, and links. It supports helper functions, such as

* inserting and removing file objects from the directory structure,
* stat'ing file objects,
* reading, writing, and truncating files,
* updating times associated with file objects.

You can look at `gfs-helper.c` to see how these functions are implemented.

The skeleton user-level file system is provided in `grayfs.c`. This is the file that you will extend to complete the implementation of GrayFS.

The `struct fuse_operations` structure toward the bottom of the file tells FUSE which functions to call when a particular file system operation is required. It is very similar to the system call table in the Pintos syscall_handler. You will find functions, such as `grayfs_getattr`, `grayfs_mkdir`, `grayfs_rmdir`, `grayfs_readdir`, `grayfs_create`, and the like. Some of these functions first find the required file system object in the file system hierarchy and then call the corresponding helper function to carry out the command. For example, the `grayfs_read` function calls the `gray_read` helper function. Initially, the implementations of the grayfs functions simply print a message to indicate that they were called and then return `-ENOTSUP`. As you implement the functions, more and more file system functionality comes to life!

`main()`: The main function handles any command-line arguments and initializes the file system.

All of this should look rather like your Phase 1 project on system calls; indeed, the whole concept is like a system call in reverse (i.e., kernel calls user space).

## Instructions

### In-Memory File Objects

We represent objects with `struct gray_fobj` in `src/gfs-helper.h`:

* `type` identifies a directory, regular file, symbolic link, or special file.
* `name` holds a terminated pathname component of at most 127 bytes.
* `mode`, `user_id`, and `group_id` describe file type, permissions, and ownership.
* `atime`, `mtime`, and `ctime` store access, modification, and status-change times
  at one-second resolution.
* `content` holds up to **1,024 bytes**, and `length` records the logical byte count.
  Regular-file data can contain any byte, including NUL. No terminator is required
  and all 1,024 bytes are usable. Never use `strlen`, `strcpy`, `strncpy`, or `%s`
  to measure, copy, or print regular-file data.
* A symbolic link stores its target pathname bytes in `content`, with the target
  length in `length`. Path arguments and names are still C strings. FUSE's
  `readlink` callback must append a NUL within its output buffer; the buffer size
  includes that terminator. Ordinary file reads must not append a terminator.
* `parent`, `children`, and `sibling` form the directory tree and linked child lists.
  Directories do not store their children in `content`; their reported size is zero.
* `nlink` is one for regular files and symlinks, and two plus the number of immediate
  subdirectories for directories. Insert/remove helpers maintain parent link counts.
* `extended_attr` is reserved and unused. There is no device-number field;
  device numbers and extended attributes are outside this assignment's scope.

### Supplied helpers and your responsibilities

Implement the callbacks in `src/grayfs.c`. The helpers maintain storage and tree
structure, but **your callbacks must validate requests and return negative errno
values and maintain logical file lengths**. Byte helpers do not validate
requests. Assertions elsewhere in the helpers describe programmer preconditions;
they are not a replacement for handling invalid filesystem requests.

Before using the byte helpers, validate the object type, nonnegative offset/size,
and capacity (write offsets must not exceed 1,024, even for zero-byte writes).
Return `-EINVAL` for negative offsets or sizes, and `-EFBIG` if a
write or truncation would exceed 1,024 bytes. Reject an oversized write without
modifying the file; do not partially write it. Use subtraction after checking the
offset bound to avoid overflow in capacity checks. Reads at or beyond EOF return
zero. For a read starting below EOF, clamp the helper count to the smaller of
the requested size and `length - offset`; `gray_read` does not clamp it for you.
A zero-byte write does not extend a file.

Writes overwrite exactly the requested bytes, preserve any existing tail, and
zero-fill gaps. Truncation may shrink or extend a file; newly exposed bytes are
zero. Neither operation relies on C-string termination. The helpers require
regular-file objects, valid lengths, and buffers that do not overlap object storage.
Call `gray_write` and `gray_truncate` while the object still has its **old**
logical length. After a successful nonempty write, set `length` to the greater
of its previous value and the write offset plus the returned byte count. After
truncation, set `length` to the requested size. Neither helper updates `length`.
Updating length before calling the helper can skip necessary zeroing. Keep both
the helper call and length update under the same lock.
Use separate counted copies for symbolic-link targets.

The lookup helpers do not mutate their path arguments. They accept absolute paths
from the root or paths relative to the starting directory. They return NULL for a
missing entry, a non-directory intermediate component, or a parsing failure;
**your callback must distinguish the required error**. Lookup does not follow
symlinks or resolve `.` and `..`; FUSE supplies normalized callback paths.
`extractComponents` reports `-ENAMETOOLONG` or `-ENOMEM` and frees partial results
on failure. On success, callers free its returned component strings. Absolute
paths count `/` toward the ten-component limit, allowing nine names below root.
Check name/path/depth limits before creating objects; reject excessive lengths
with `-ENAMETOOLONG` rather than truncating names or aliasing a deeper path.

`init_fobj` requires a valid name and initializes default metadata. Your creation
callbacks apply the requested permissions. `gray_insert` requires an unattached
child with no children and a directory parent. `gray_remove` unlinks and **frees**
a heap-allocated object; a directory must be empty. Validate those conditions first.
Your callbacks also update directory metadata when entries change.

All access to shared objects requires student-provided synchronization, including
lookup, subsequent use, and deletion. Helpers do not acquire locks.

### Useful GrayFS Functions

You will need to make use of the following GrayFS functions during the course of completing this project:

1. The `gfs-helper.c` file provides some helper functions that you may find useful:

    ```C
    // Gets the directory component of a pathname (strips the final component)
    // Destructive to the path sent in
    char *gray_dirname(char *path);

    // Gets the final component of the pathname (often the file name)
    // Destructive to the path sent in
    char *gray_basename(char *path);

    // Initializes a file object obj, setting its type and component name
    void init_fobj(struct gray_fobj* obj, enum FileType type, const char *name);

    // Get the file object referenced by path starting at the root
    struct gray_fobj *getFileObject(struct gray_fobj *root, const char *path);

    // Given a path and a starting file object, crawl the path to find
    // the file object associated with the final component of the path
    struct gray_fobj *gray_child(struct gray_fobj *start, const char *path);

    // Insert a child object into the parent object
    void gray_insert(struct gray_fobj *parent, struct gray_fobj *child);

    // Remove and free a heap-allocated child object (directories must be empty)
    void gray_remove(struct gray_fobj *object);

    // Returns an struct stat object based on the attributes of the given
    // file object
    void gray_stat(struct gray_fobj *object, struct stat *stat_buf);

    // Read size bytes after the caller clamps size to EOF; return the count
    int gray_read(struct gray_fobj *file, void *buffer, off_t offset, size_t size);

    // Write exactly size bytes to the specified file, starting at offset
    int gray_write(struct gray_fobj *file, off_t offset,
                   const void *buffer, size_t size);

    // Prepare storage for size; caller then updates the logical length
    void gray_truncate(struct gray_fobj *file, off_t size);

    // Updates the time of last access, modification, and/or status change
    // of the object to the current time
    void updateTimes(struct gray_fobj *object, bool accessed, bool modified,
                     bool status);
    ```

1. FUSE provides a filler function to help you implement `readdir`.

    ```C
    // FUSE provides a filler function to help you create directory entries
    // in your buffer. It wants five arguments. For the final three parameters,
    // send it: NULL, 0, and 0.
    int filler(void *buf, const char *filename, const struct stat *st,
               off_t offset, enum fuse_fill_dir_flags flags);
    ```


### Programming

The required calls are listed below. Keep these assignment simplifications:

* Rename is required only within one parent directory; return `-ENOTSUP` for
  cross-directory moves. Hard links are unsupported.
* `grayfs_access` and permission enforcement on open are optional. Required
  metadata operations still preserve file-type bits and implement their documented
  special values (for example, unchanged ownership and `UTIME_NOW`/`UTIME_OMIT`).
* Special-file creation records the requested type and permissions. Ignore the
  device number. Implementing device I/O, FIFO blocking, or socket transport is
  not required; do not treat these objects as ordinary byte files.
* For FUSE `readlink`, terminate output and return zero on success. This differs
  from the Linux `readlink(2)` syscall. For ordinary reads/writes, return byte counts.


1. You will need to implement the file system functions for the following basic calls:

    ```C
    // Get the file's attributes
    static int grayfs_getattr(const char *path, struct stat *stbuf,
                              struct fuse_file_info *fi)
    ```
2. You will need to implement the following directory-related calls:

    ```C
    // Create the directory of the give name with the specified mode
    int grayfs_mkdir(const char *path, mode_t mode)

    // Remove the directory of the given name
    int grayfs_rmdir(const char *path)

    // Return one or more directory entries
    static int grayfs_readdir(const char *path, void *buf,
                              fuse_fill_dir_t filler,
                              off_t offset, struct fuse_file_info *fi,
                              enum fuse_readdir_flags flags)
    ```
3. You will need to implement the following file-related calls:

    ```C
    // Create a file object named path with the given flags and mode
    int grayfs_create(const char *path, mode_t mode, struct fuse_file_info *fi)

    // Truncate the file specified by path to the given length
    static int grayfs_truncate(const char *path, off_t size,
                               struct fuse_file_info *fi)

    // Open the file object specified by path
    static int grayfs_open(const char *path, struct fuse_file_info *fi)

    // Read length bytes from the file specified by path starting at offset
    static int grayfs_read(const char *path, char *buf, size_t size, off_t offset,
                           struct fuse_file_info *fi)

    // Write the buffer into the file specified by path starting at offset
    static int grayfs_write(const char *path, const char *buf, size_t size,
                            off_t offset, struct fuse_file_info *fi)

    // Delete the specified file, link, or special file
    static int grayfs_unlink(const char *path)

    // Rename the file object from oldpath to newpath
    static int grayfs_rename(const char *from, const char *to, unsigned int flags)
    ```

4. You will need to implement the following functions related to special files and links:

    ```C
    // Create a special file, such as a device, FIFO, or socket
    static int grayfs_mknod(const char *path, mode_t mode, dev_t rdev)

    // Create a symbolic link from newpath to path
    static int grayfs_symlink(const char *from, const char *to)

    // Return the target of the link in buf;
    // Note: Return 0 upon success (in contrast to the Linux readlink man page)
    static int grayfs_readlink(const char *path, char *buf, size_t size)
    ```

5. You will need to implement the following functions related to access control:

    ```C
    // Change the mode of the file object
    static int grayfs_chmod(const char *path, mode_t mode,
                            struct fuse_file_info *fi)

    // Change the owner and/or group of the file object
    static int grayfs_chown(const char *path, uid_t uid, gid_t gid,
                            struct fuse_file_info *fi)

    // Change the last access and modified times of the file object where:
    //     times[0] is the last access time
    //     times[1] is the last modified time
    int grayfs_utimens(const char *path, const struct timespec tv[2],
                       struct fuse_file_info *fi)
    ```


Using `grayfs.c` as a starting point, complete the implementation of the **FUSE** module that implements the in-memory file system.


### Where to start

As in your Phase 1 assignment, you want to consider the order in which you implement the various file system calls needed to complete the assignment. Because you are now experienced system programmers, we will leave the order of implementation to you with two hints and one reminder:

### Hints:
1. `getattr` is called approximately 2 bajillion times (yes, I counted)
2. `strace` is your friend

:warning: Reminder: Implement the smallest number of calls and test those before continuing on to the next call(s).

### Testing

First run `make -C src test`. These tests must pass before and after your callback
changes. They compare counted bytes and exercise EOF, capacity, truncation,
directory links, and pathname parsing. They are not a full filesystem grader.

For mounted correctness checks, use `--direct-io` so reads exercise your callbacks
instead of cached file data. This GrayFS option sets FUSE's `direct_io`
configuration; it is separate from the `-s` threading option. The default caching
behavior is unchanged when `--direct-io` is omitted. Record this option if you
choose to use it for benchmarks.

Run the filesystem in terminal 1 from the repository root:

```shell
./src/grayfs -s -f --direct-io <rootdir>
```

In terminal 2, substitute your mount point for `<rootdir>`:

```shell
cd <rootdir>
echo 'foo contents' > foo.txt
echo 'bar contents' > bar.txt
cat foo.txt bar.txt > baz.txt
wc -c foo.txt bar.txt baz.txt   # 13, 13, and 26 bytes, including newlines
stat -c '%s %h' foo.txt        # 13 bytes, 1 link
touch foo.txt
chmod 666 bar.txt
ln -s foo.txt foosymlink
stat -c '%s %h' foosymlink     # Target pathname: 7 bytes, 1 link
cat foosymlink                # foo contents
mkdir folder
stat -c '%h' .                # 3: two base links plus one subdirectory
ls -la
rm foo.txt
cat foosymlink                # Expected: No such file or directory
rmdir folder
```

Ownership, timestamps, permission bits, directory sizes, and `ls` block totals
may differ across environments. Check logical byte sizes and expected behavior
rather than matching an entire `ls -la` transcript.

Also test missing parents, non-directory intermediate components, duplicate
names, removal of nonempty directories, same-parent rename, and over-capacity
writes that leave the previous content unchanged. Use `strace` to identify the
callbacks needed by a command. See the comments in `src/grayfs.c` and manual
pages for each operation's contract.

### Error Handling

As with other CS481 projects, you will need to handle errors in your callbacks.
Return negative errno values to FUSE; do not return `-1` and set `errno`.
Assertions in supplied helpers must not be used to reject user requests.

The error codes most useful for this project include:

* `EINVAL` -- Invalid argument, including negative offsets or truncation sizes.
* `EFBIG` -- A write or truncation would exceed the 1,024-byte per-file limit.
* `ENAMETOOLONG` -- A name, path, or component count exceeds the template limits.
* `ENOMEM` -- Object or pathname allocation failed.


* `EEXIST` -- File exists. Typically, this error results when something is expected NOT to exist, but does, in fact, exist. For example, if the target of `mkdir` or `mknod` already exists, this would be the error returned by the file system.

* `EISDIR` -- Is a directory. Typically, this error results when a pathname was not expected to be a directory, but is, in fact, a directory. For example, your file system should return this error in the event that the user attempts to read a directory, such as by calling `cat <rootdir>/folder` where the `folder` component is a directory rather that a regular file.

* `ENOTDIR` -- Not a directory. Typically, this error results when some pathname was expected to be a directory, but is, in fact, NOT a directory. For example, your file system should return this error if the user tries to access `<rootdir>/component1/component2`, but `component1` is a file rather than a directory.

* `ENOENT` -- No such file or directory. Typically, this error results from trying to perform a function on a pathname that doesn't exist, either because one of the components of the pathname doesn't exist or because the final entry of the pathname doesn't exist. It can also result when following a "dangling" symbolic link, such as when the source of the symlink has been removed, but the symlink still remains

* `ENOTSUP` -- Function not supported. Typically, this error results when a file system function has not (yet) been implemented. The skeleton code we have given you returns `-ENOTSUP` for all the functions that you need to implement. You will need to remove this return value once your implementation is complete.

* `ENOTEMPTY` -- Directory not empty. Typically, this error results when a directory was expected to be empty, but wasn't. For example, `rmdir` expects to operate on an empty directory.

Other error numbers and their description can be found in the `errno(3)` manual page.

## Multi-threading

Multithreading is **required**. Start with `-s` while developing basic operations,
then omit `-s` and test concurrent requests. A single filesystem mutex is acceptable;
you are not required to maximize parallelism. A lock must cover lookup and the
operation using the result so another callback cannot free an object in between.
Protect the tree, contents, lengths, metadata, and diagnostics that inspect them.
The supplied pathname parser has no shared tokenizer state.

Run multiple workers creating, writing, reading, renaming, and deleting distinct
files in the same directory. Check exact bytes, final directory contents, and link
counts after the workers finish. Also test simultaneous operations on one file
and competing namespace operations; valid serialized outcomes are acceptable,
but crashes, corrupted contents, and broken tree links are not.

## Benchmark

Design a benchmark investigation comparing your GrayFS implementation with a
Linux filesystem. Your goal is to ask a meaningful performance question and use
careful experiments to answer it. You choose the workloads, measurements, and
conditions; no particular performance result is expected.

Following the GenAI policy above, explore at least three candidate benchmark
ideas. Choose a question to investigate and explain why your chosen benchmark
can answer it. Before collecting measurements, record your prediction and the
reasoning behind it. You may use one benchmark program or several; a Python
program, shell script, or another suitable tool is acceptable. Put your code and
invocation instructions in `benchmark/`.

### Design a fair comparison

Identify what you will vary, what you will measure, and what you will hold
constant. Use equivalent workloads, file sizes (at most 1,024 bytes), operation
counts, and correctness checks on GrayFS and the Linux comparison filesystem.
Explain what work your measurements include and what they leave out. Separate
setup and correctness checking from the timed work unless they are part of the
question you are investigating.

Verify that operations succeed and that the resulting contents and filesystem
state are correct before interpreting performance measurements. Pilot your
benchmark to choose a duration that gives meaningful measurements and allows
repeated trials within a practical runtime.

Use a monotonic clock for elapsed-time measurements. Run at least five measured
trials per configuration. Describe how you prepare each trial, including any
warm-up, and apply that procedure consistently. Choose and justify how you
summarize the results, and report their variability. Explain any exclusions;
do not discard measurements simply because they disagree with your prediction.
Retain every raw trial, including any excluded from a summary.

Record enough detail for another student to reproduce the experiment: your
OS/environment, comparison filesystem, mount and cache options, thread count,
file sizes, operation counts, initial conditions, and measurement method. Disable
callback logging and FUSE debug output during timing, and report this choice.
Consider whether the benchmark tool or environment affects what you measure.
Do not clear system-wide caches on shared machines.

### Investigate your observations

Run your initial comparison, then distinguish what you observed from your
explanations for it. What evidence supports your interpretation? What other
explanations could account for the results? Are you measuring the behavior your
question asks about?

Design and run **at least one follow-up experiment** to test an explanation for
your initial observations. State what you change, what you keep constant, and
what different outcomes would imply. The follow-up may reuse your benchmark
with a controlled change; it does not require another program. Apply the same
correctness, repetition, and reporting requirements to the follow-up.

Explain whether the follow-up strengthens, weakens, or leaves your explanation
unresolved. Relate your interpretation to your implementation and the systems
you compared, and identify the limits of your evidence. A careful investigation
can produce small differences, an unsupported prediction, or an inconclusive
follow-up. You are expected to justify your conclusions, not produce a particular
trend or a surprising result.

## Experiment

Store all raw results in CSV files in `data/`, identifying the experiment,
configuration, and trial. Keep the initial and follow-up results distinguishable.

Complete [write-up.md](write-up.md) with your question and prediction, experimental
design, initial results, follow-up investigation, and conclusions. Include a table
and graph comparing GrayFS with the Linux filesystem, show variability, and link
your benchmark code and raw data. Explain your summary method and any exclusions.

Complete [reflection.md](reflection.md) with your learning and GenAI reflections.
Follow the GenAI section's transcript or summary requirements and document
assistance in [DAAW.md](DAAW.md).

## Grading

The assignment is worth **250 points**, with **up to 30 bonus points** for meeting
the early deadline described above. The early-submission bonus is separate from
the 250-point total.

| Component                                       | Points |
| ----------------------------------------------- | --- |
| Filesystem implementation and correctness       | 100 |
| Synchronization and multithreaded correctness   | 25  |
| Benchmark investigation, detailed below         | 75  |
| In-class assessment on 9 December 2026          | 50  |
| **Total** | **250** |

### Benchmark investigation

| Criterion | Points | Evidence |
| ------------------------------------- | ------ | ------------------------------------------------------------ |
| Question and prediction | 10 | Considers three ideas; selects a meaningful question; records a reasoned prediction. |
| Experimental design and correctness | 15 | Workload addresses the question; comparison is fair; benchmark verifies successful and correct operations. |
| Measurement and reproducibility | 15 | Repeated trials, controlled conditions, justified summaries, variability, raw data, and reproducible instructions. |
| Follow-up investigation | 15 | Tests an explanation from the initial results through a deliberate change; explains what the outcomes imply. |
| Interpretation and limitations | 15 | Distinguishes observations from explanations; considers alternatives; connects conclusions to evidence and implementation. |
| Presentation | 5 | Clear write-up, labeled table and graph, units, and traceable links to code and data. |
| **Benchmark total** | **75** | |

Credit depends on the quality of the investigation, not whether GrayFS is faster,
the prediction is correct, or the results are surprising. An inconclusive
follow-up can earn full credit when it is well designed, carefully executed, and
honestly interpreted.

Benchmark methodology will be graded separately from filesystem correctness where
possible, so one implementation defect does not automatically erase credit for
sound experimental work.

Given the cumulative nature of this final project, excessive assistance will be penalized.
