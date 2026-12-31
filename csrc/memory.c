/* Memory for large buffers on macOS, Linux and Windows. A result of 10M rows is a gigabyte, and what the C library does with one that was freed is
 * slow either way: it unmaps the block, and new pages cost more than the writing, or it keeps the block as if it were in use, and then the
 * kernel compresses garbage when memory gets short. Here a freed block stays mapped for the next query. After a second without one the kernel
 * is told that nobody needs what is in it. Then it isn't counted as memory of this process, and the kernel can have it for nothing. In a
 * process that is never idle, this happens to a block that nobody wanted for ten seconds.
 *
 * Freed blocks that don't fit what is asked for next must not add up, or a query would need more memory than it uses. So a block may be
 * one size larger than it has to be, and all blocks together stay within what was ever in use at once, and an eighth.
 *
 * What doesn't fit goes to files. The engine says of a block that it has finished it (`plc_use`): it will only be read from then on. Once more is
 * in use than the budget, the oldest of these are written to one, which then takes the place of their pages, at the same address. Nobody
 * who reads them has to know: the kernel reads pages back when they are touched, and drops them when it needs the memory. If that isn't enough, new
 * blocks are pages of files from the start. So every operator works on more than the memory holds, and does what it always does.
 *
 * There may be a limit on what is in use. `malloc` never refuses because of it: a query asks between batches, and gives up in good order.
 *
 * The engine and the glue are linked with these functions in place of the C library's. Python and everything else keep theirs. A sanitizer
 * has to see every block, so a build for one has none of this, and no limit.
 *
 * Windows can't put other pages under somebody who reads, so there a block that rests isn't written to a file of ours. It leaves the working set instead,
 * and Windows writes it to its page file. And only Blood's blocks come from here, which it takes with `_aligned_malloc`; the glue has the C library's. */
#define _GNU_SOURCE
#include "shim.h"

#if !defined(PLATELET_PLAIN_MALLOC) && (defined(__APPLE__) || defined(__linux__) || defined(_WIN32))
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#define PSAPI_VERSION 2 /* what the system calls are in kernel32 */
#include <windows.h>
#include <psapi.h>
#include <malloc.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#else
#ifdef __linux__
#include <dlfcn.h>
#include <malloc.h>
#include <signal.h>
#include <sys/vfs.h>
#else
#include <dispatch/dispatch.h>
#include <mach/mach.h>
#include <malloc/malloc.h>
#include <os/lock.h>
#include <sys/sysctl.h>
#endif
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/statvfs.h>
#include <time.h>
#include <unistd.h>
#endif

enum {
    LARGE = 1 << 17,   /* bytes; the C library has the rest */
    SOON = 1 << 16,    /* bytes; less isn't worth telling the kernel about ahead */
    HUGE = 1 << 20,    /* from here on a new block may be pages of a file */
    CLASSES = 80,      /* four sizes for every power of two, up to 128 GiB */
    SLOTS = 1 << 16,
    FILES = 8          /* whoever writes to a file locks it, so there are several */
};
static const size_t MOST = (size_t)1 << 36;
#ifndef _WIN32
static const off_t FILE_MOST = (off_t)1 << 43;
#endif
static const uint64_t IDLE = 1000000000ull, STALE = 10000000000ull, NEWS = 50000000ull;
static const uint64_t SPARE = 1 << 26;  /* of the disk stays free for everybody else */

/* Every block that we got from the system, by address, in a table with open addressing. */
typedef struct {
    uintptr_t at;      /* 0: free, GONE: was used */
    size_t used;       /* bytes that were asked for */
    int32_t class;
    int32_t next;      /* 1 + the slot of the next one in the list, if the block was freed or rests */
    int32_t prev;      /* the same for the one before, if it rests */
    int8_t state;
    int8_t apart;      /* it will be read in pieces */
#ifndef _WIN32
    int8_t nth;        /* which of the files has it, if FILED */
    uint32_t set;      /* and of which set of files: a child of fork has others than its parent. 0: one for itself */
    off_t place;       /* and where */
#endif
    size_t span;       /* how many bytes of a file it is, if FILED */
    uint32_t forks;    /* how often the process had forked when the pages were new */
    uint64_t freed;    /* when */
} Slot;
enum { GONE = 1 };
/* What a block in use is doing. MOVES: a thread is writing it to the file. PAGED: Windows has it, out of the working set. */
enum { BUSY, RESTS, MOVES, FILED, PAGED };

static Slot slots[SLOTS];
static size_t filled;                 /* slots that aren't free */
static int32_t hot[CLASSES];          /* 1 + the slot of the block that was freed last, so the oldest is at the end */
static int32_t cold[CLASSES];         /* the same for blocks whose pages the kernel may take */
static size_t hot_bytes, most_hot;
static _Atomic size_t live;           /* bytes in use. Changed with the lock, read without */
static size_t most_live;              /* the most since freed blocks last became cold */
static size_t peak;                   /* the most in use since `plc_peak` was called */
static _Atomic size_t limit = SIZE_MAX;
static uint32_t forks;
static _Atomic size_t budget;         /* what may be in use before blocks go to the file, if somebody said so; otherwise 0 */
static _Atomic size_t spare;          /* what we may have in use by what the system says, if there is no limit; 0: it wasn't asked yet */
static _Atomic uint64_t asked;        /* when it was */
static int32_t eldest, youngest;      /* 1 + the slots of the first and the last block that rests */
static char *folder;                  /* where the file is; NULL: where temporary files are; empty: nowhere */
#ifndef _WIN32
static int file[FILES] = {-1, -1, -1, -1, -1, -1, -1, -1};  /* they have no names any more */
static off_t file_end[FILES];         /* places are never used twice: what is freed becomes a hole */
static int turn;                      /* the file whose turn it is */
static uint32_t set = 1;
static _Atomic size_t filed;          /* bytes in the files now */
static int moving;                    /* blocks that a thread is writing */
#endif
static size_t written;                       /* bytes that went to files since `plc_spilled` was called */
static int refused;                   /* the file takes no more, until something in it is freed */
static uint64_t last;                 /* when a large block was last taken or freed */
static int waiting, forked;           /* whether `cool` is going to run, and whether it never can */

#ifdef __APPLE__
static const size_t PAGE = 1 << 14;

static os_unfair_lock lock = OS_UNFAIR_LOCK_INIT;
static void lock_pool(void) { os_unfair_lock_lock(&lock); }
static void unlock_pool(void) { os_unfair_lock_unlock(&lock); }
static void reset_lock_child(void) { lock = OS_UNFAIR_LOCK_INIT; }
static uint64_t now(void) { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }
static size_t page_size(void) { return PAGE; }
static size_t phys_mem(void) {
    size_t mem = 0, size = sizeof mem;
    sysctlbyname("hw.memsize", &mem, &size, NULL, 0);
    return mem;
}
static void tell(void *p, size_t n, int advice) { while (madvise(p, n, advice) && errno == EAGAIN) {} }
/* Pages that were there when the process forked are the child's too. The advice then does nothing, and says that it worked. So the block gets
 * new pages. */
static void release_pages(void *p, size_t n, int shared) {
    if (!shared || mmap(p, n, PROT_READ | PROT_WRITE, MAP_ANON | MAP_PRIVATE | MAP_FIXED, -1, 0) == MAP_FAILED) tell(p, n, MADV_FREE_REUSABLE);
}
static int reclaim_pages(void *p, size_t n) { tell(p, n, MADV_FREE_REUSE); return 1; }
#elif defined(_WIN32)
static SRWLOCK lock = SRWLOCK_INIT;
static void lock_pool(void) { AcquireSRWLockExclusive(&lock); }
static void unlock_pool(void) { ReleaseSRWLockExclusive(&lock); }
static uint64_t now(void) {
    LARGE_INTEGER t, per; /* a second has `per` of these */
    QueryPerformanceFrequency(&per);
    QueryPerformanceCounter(&t);
    return (uint64_t)(t.QuadPart / per.QuadPart) * 1000000000ull + (uint64_t)(t.QuadPart % per.QuadPart) * 1000000000ull / (uint64_t)per.QuadPart;
}
static size_t page_size(void) { return 4096; }
static size_t phys_mem(void) {
    MEMORYSTATUSEX all = {.dwLength = sizeof all};
    return GlobalMemoryStatusEx(&all) ? (size_t)all.ullTotalPhys : (size_t)1 << 32;
}
static void *new_pages(size_t n) { return VirtualAlloc(NULL, n, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE); }
static void drop_pages(void *p, size_t n) { (void)n; VirtualFree(p, 0, MEM_RELEASE); }
/* A cold block keeps its addresses and gives up the rest. Taken again it is all zeros, but the system may refuse, as it may refuse a new one. */
static void release_pages(void *p, size_t n, int shared) {
    (void)shared;
    if (!VirtualFree(p, n, MEM_DECOMMIT)) memset(p, 0, n);
}
static int reclaim_pages(void *p, size_t n) { return VirtualAlloc(p, n, MEM_COMMIT, PAGE_READWRITE) != NULL; }
static void sched_yield(void) { SwitchToThread(); }
/* What the C library keeps of the small blocks that were freed. */
static void trim(void) { _heapmin(); }
/* The C library's own, which are asked by name, since ours have these names here. */
static void *(*crt_malloc)(size_t, size_t);
static void (*crt_free)(void *);
static INIT_ONCE crt_once = INIT_ONCE_STATIC_INIT;
static BOOL CALLBACK load_crt(INIT_ONCE *once, void *arg, void **out) {
    (void)once, (void)arg, (void)out;
    HMODULE crt = GetModuleHandleW(L"ucrtbase.dll");
    crt_malloc = (void *)GetProcAddress(crt, "_aligned_malloc");
    crt_free = (void *)GetProcAddress(crt, "_aligned_free");
    return crt_malloc && crt_free;
}
#else

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static void lock_pool(void) { pthread_mutex_lock(&lock); }
static void unlock_pool(void) { pthread_mutex_unlock(&lock); }
static void reset_lock_child(void) { pthread_mutex_init(&lock, NULL); }
static uint64_t now(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}
static size_t page_size(void) {
    static size_t ps;
    if (!ps) {
        long v = sysconf(_SC_PAGESIZE);
        ps = v > 0 ? (size_t)v : 4096;
    }
    return ps;
}
static size_t phys_mem(void) {
    long pages = sysconf(_SC_PHYS_PAGES);
    return pages > 0 ? (size_t)pages * page_size() : (size_t)1 << 32;
}
/* A cold block is all zeros here, which `take` relies on. The kernel refuses for memory that is locked, as after mlockall. */
static void release_pages(void *p, size_t n, int shared) {
    (void)shared;
    int failed;
    while ((failed = madvise(p, n, MADV_DONTNEED)) && errno == EAGAIN) {}
    if (failed) memset(p, 0, n);
}
static int reclaim_pages(void *p, size_t n) { (void)p; (void)n; return 1; }

#ifdef __GLIBC__
/* What the C library keeps of the small blocks that were freed. */
static void trim(void) { malloc_trim(0); }
extern void *__libc_malloc(size_t);
extern void *__libc_calloc(size_t, size_t);
extern void *__libc_realloc(void *, size_t);
extern void __libc_free(void *);
static void *sys_malloc(size_t n) { return __libc_malloc(n); }
static void *sys_calloc(size_t c, size_t s) { return __libc_calloc(c, s); }
static void *sys_realloc(void *p, size_t n) { return __libc_realloc(p, n); }
static void sys_free(void *p) { __libc_free(p); }
/* These two have no such names. Under LD_PRELOAD the plain ones may be another allocator's, which knows nothing of blocks from above. */
static int (*next_posix_memalign)(void **, size_t, size_t);
static size_t (*next_usable_size)(void *);
static pthread_once_t next_once = PTHREAD_ONCE_INIT;
static void load_next(void) {
    next_posix_memalign = dlsym(RTLD_NEXT, "posix_memalign");
    next_usable_size = dlsym(RTLD_NEXT, "malloc_usable_size");
}
static int sys_posix_memalign(void **out, size_t align, size_t n) {
    pthread_once(&next_once, load_next);
    return next_posix_memalign ? next_posix_memalign(out, align, n) : ENOMEM;
}
static size_t sys_usable_size(void *p) { pthread_once(&next_once, load_next); return next_usable_size(p); }
#else
static void trim(void) {}
static void *(*next_malloc)(size_t);
static void *(*next_calloc)(size_t, size_t);
static void *(*next_realloc)(void *, size_t);
static void (*next_free)(void *);
static int (*next_posix_memalign)(void **, size_t, size_t);
static size_t (*next_usable_size)(void *);
static pthread_once_t sys_once = PTHREAD_ONCE_INIT;
static void load_sys(void) {
    next_malloc = dlsym(RTLD_NEXT, "malloc");
    next_calloc = dlsym(RTLD_NEXT, "calloc");
    next_realloc = dlsym(RTLD_NEXT, "realloc");
    next_free = dlsym(RTLD_NEXT, "free");
    next_posix_memalign = dlsym(RTLD_NEXT, "posix_memalign");
    next_usable_size = dlsym(RTLD_NEXT, "malloc_usable_size");
}
static void *sys_malloc(size_t n) { pthread_once(&sys_once, load_sys); return next_malloc(n); }
static void *sys_calloc(size_t c, size_t s) { pthread_once(&sys_once, load_sys); return next_calloc(c, s); }
static void *sys_realloc(void *p, size_t n) { pthread_once(&sys_once, load_sys); return next_realloc(p, n); }
static void sys_free(void *p) { pthread_once(&sys_once, load_sys); next_free(p); }
static int sys_posix_memalign(void **out, size_t align, size_t n) { pthread_once(&sys_once, load_sys); return next_posix_memalign(out, align, n); }
static size_t sys_usable_size(void *p) { pthread_once(&sys_once, load_sys); return next_usable_size(p); }
#endif
#endif
#ifndef _WIN32
static void *new_pages(size_t n) {
    void *p = mmap(NULL, n, PROT_READ | PROT_WRITE, MAP_ANON | MAP_PRIVATE, -1, 0);
    return p == MAP_FAILED ? NULL : p;
}
static void drop_pages(void *p, size_t n) { munmap(p, n); }
#endif

static size_t bytes_of(int class) { return (size_t)(4 + class % 4) << (15 + class / 4); }
static int class_of(size_t n) {
    int bits = 63 - __builtin_clzll(n - 1);                   /* 2^bits < n <= 2^(bits + 1) */
    return n == LARGE ? 0 : (bits - 17) * 4 + (int)((n - 1) >> (bits - 2)) - 3;
}
static size_t hash(uintptr_t at) { return (at >> 12) * 0x9E3779B97F4A7C15u >> 48; }

static Slot *find(uintptr_t at) {
    for (size_t i = hash(at);; i = (i + 1) % SLOTS) {
        if (!slots[i].at) return NULL;  /* first, so that nobody finds a slot at NULL */
        if (slots[i].at == at) return &slots[i];
    }
}

static Slot *pop(int32_t *list) {
    if (!*list) return NULL;
    Slot *s = &slots[*list - 1];
    *list = s->next;
    return s;
}
static void push(int32_t *list, Slot *s) {
    s->next = *list;
    *list = (int32_t)(s - slots) + 1;
}

/* Makes room in the table: unmaps what was freed, and frees slots that no search has to walk over any more. */
static void sweep(void) {
    for (int c = 0; c < CLASSES; c++) {
        for (Slot *s; (s = pop(&hot[c])) || (s = pop(&cold[c]));) {
            drop_pages((void *)s->at, bytes_of(c));
            s->at = GONE;
        }
    }
    hot_bytes = 0;
    for (size_t i = SLOTS * 2; i-- > 0;) {
        if (slots[i % SLOTS].at == GONE && !slots[(i + 1) % SLOTS].at) {
            slots[i % SLOTS].at = 0;
            filled--;
        }
    }
}

/* Tells the kernel of the block, which nobody else knows now, so without the lock. */
static void chill(Slot *s) {
    int shared = s->forks != forks;
    s->forks = forks;
    unlock_pool();
    release_pages((void *)s->at, bytes_of(s->class), shared);
    lock_pool();
    push(&cold[s->class], s);
}

/* Chills all hot blocks if no query has wanted memory for a second, and otherwise those that were hot for too long. Answers whether some are
 * left. It is called with the lock, and a query may begin or end meanwhile. */
static int cool(void) {
    size_t before = hot_bytes;
    for (int c = 0; c < CLASSES;) {
        uint64_t t = now();
        int32_t *from = &hot[c];
        if (t - last < IDLE) while (*from && t - slots[*from - 1].freed < STALE) from = &slots[*from - 1].next;
        Slot *s = pop(from);
        if (s) {
            hot_bytes -= bytes_of(c);
            chill(s);
        } else c++;
    }
    if (hot_bytes < before) most_live = live + hot_bytes;
    return hot_bytes != 0;
}

#ifdef __APPLE__
static void cool_later(void *unused) {
    (void)unused;
    lock_pool();
    waiting = cool();
    if (waiting) dispatch_after_f(dispatch_time(DISPATCH_TIME_NOW, (int64_t)IDLE), dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), NULL, cool_later);
    unlock_pool();
}
static void schedule_cool(void) {
    waiting = 1;
    dispatch_after_f(dispatch_time(DISPATCH_TIME_NOW, (int64_t)IDLE), dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), NULL, cool_later);
}
#elif defined(_WIN32)
static DWORD WINAPI cool_thread(void *unused) {
    (void)unused;
    for (int more = 1; more;) {
        Sleep(1000);
        lock_pool();
        waiting = more = cool();
        unlock_pool();
    }
    trim();
    return 0;
}
static void schedule_cool(void) {
    HANDLE th = CreateThread(NULL, 1 << 16, cool_thread, NULL, STACK_SIZE_PARAM_IS_A_RESERVATION, NULL);
    waiting = th != NULL;
    if (th) CloseHandle(th);
}
#else
static void *cool_thread(void *unused) {
    (void)unused;
    for (int more = 1; more;) {
        struct timespec second = {1, 0};
        nanosleep(&second, NULL);
        lock_pool();
        waiting = more = cool();
        unlock_pool();
    }
    trim();
    return NULL;
}
/* The thread takes no signals, which are for Python's threads. */
static void schedule_cool(void) {
    pthread_attr_t attr;
    pthread_t th;
    sigset_t all, old;
    if (pthread_attr_init(&attr) != 0) return;
    pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED);
    sigfillset(&all);
    pthread_sigmask(SIG_SETMASK, &all, &old);
    waiting = pthread_create(&th, &attr, cool_thread, NULL) == 0;
    pthread_sigmask(SIG_SETMASK, &old, NULL);
    pthread_attr_destroy(&attr);
}
#endif

#ifndef _WIN32
/* The next block starts new files. */
static void forget_files(int shut) {
    for (int i = 0; i < FILES; i++) {
        if (shut && file[i] >= 0) close(file[i]);
        file[i] = -1;
        file_end[i] = 0;
    }
    set++;
    filed = 0;
}

/* In a child of fork the lock has to be free, and nothing can run later. */
static void before_fork(void) { lock_pool(); }
static void after_fork(void) {
    forks++;
    unlock_pool();
}
static void in_child(void) {
    forks++;
    reset_lock_child();
    waiting = 0;
    forked = 1;
    /* The parent goes on with the file. */
    for (size_t i = 0; moving && i < SLOTS; i++) if (slots[i].at > GONE && slots[i].state == MOVES) slots[i].state = FILED;
    moving = 0;
    forget_files(1);
}
__attribute__((constructor)) static void on_fork(void) { pthread_atfork(before_fork, after_fork, in_child); }
#endif

/* Unmaps hot blocks until all together are as few as they should be. Those smaller than class `c` go first, since what grows leaves them
 * behind. It is called with the lock, but lets go of it while the kernel works. */
static void fit(int c) {
    struct { void *at; size_t n; } old[64];
    for (;;) {
        int n = 0;
        size_t most = most_live + most_live / 8, room = limit == SIZE_MAX && spare ? spare : limit;
        if (room < most) most = room;
        for (int i = 0; i < CLASSES; i++) {
            int k = i < c ? c - 1 - i : i;
            for (Slot *s; n < 64 && live + hot_bytes > most && (s = pop(&hot[k])); n++) {
                hot_bytes -= bytes_of(k);
                old[n].at = (void *)s->at;
                old[n].n = bytes_of(k);
                s->at = GONE;  /* before the address can come back as another block */
            }
        }
        if (!n) return;
        unlock_pool();
        for (int i = 0; i < n; i++) drop_pages(old[i].at, old[i].n);
        lock_pool();
    }
}

/* Counts a block of class `c` that comes with new pages. */
static void count(int c) {
    live += bytes_of(c);
    if (live > peak) peak = live;
    if (live > most_live) most_live = live;
    fit(c);
}

size_t plc_in_use(void) { return atomic_load_explicit(&live, memory_order_relaxed); }
int plc_full(void) { return refused; }
void plc_set_budget(size_t bytes) { budget = bytes; }
size_t plc_limit(void) { return atomic_load_explicit(&limit, memory_order_relaxed); }
uint64_t plc_peak(void) {
    lock_pool();
    uint64_t most = peak;
    peak = live;
    unlock_pool();
    return most;
}
int plc_set_limit(size_t bytes) {
    lock_pool();
    limit = bytes;
    budget = 0;
    fit(CLASSES);
    unlock_pool();
    return 1;
}

/* Remembers a block, if there is room. It is called with the lock. */
static int note(Slot s) {
    if (filled >= SLOTS / 4 * 3) sweep();
    if (filled >= SLOTS / 4 * 3) return 0;
    size_t i = hash(s.at);
    while (slots[i].at > GONE) i = (i + 1) % SLOTS;
    filled += !slots[i].at;
    slots[i] = s;
    return 1;
}

/* A new block, or nothing if the C library has to do it. */
static void *map(size_t n, int c) {
    void *p = new_pages(bytes_of(c));
    if (!p) return NULL;
    lock_pool();
    int room = note((Slot){.at = (uintptr_t)p, .used = n, .class = c, .forks = forks});
    if (room) count(c);
    unlock_pool();
    if (room) return p;
    drop_pages(p, bytes_of(c));
    return NULL;
}

#ifdef __linux__
/* The number behind `key` in a file of the kernel, or the first one if there is no key. SIZE_MAX if there is none, or if it is "max". */
static size_t told(const char *path, const char *key) {
    char text[4096];
    int f = open(path, O_RDONLY | O_CLOEXEC);
    ssize_t n = f < 0 ? -1 : read(f, text, sizeof text - 1);
    if (f >= 0) close(f);
    if (n <= 0) return SIZE_MAX;
    text[n] = 0;
    const char *at = text;
    size_t k = strlen(key);
    while (k && strncmp(at, key, k)) {
        at = strchr(at, '\n');
        if (!at++) return SIZE_MAX;
    }
    at += k;
    while (*at == ' ') at++;
    return *at >= '0' && *at <= '9' ? (size_t)strtoull(at, NULL, 10) : SIZE_MAX;
}
/* The container that we are in, by the two versions of the interface: its limit, what it uses, and what that consists of. */
static const char *const GROUPS[2][3] = {
    {"/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory.current", "/sys/fs/cgroup/memory.stat"},
    {"/sys/fs/cgroup/memory/memory.limit_in_bytes", "/sys/fs/cgroup/memory/memory.usage_in_bytes", "/sys/fs/cgroup/memory/memory.stat"},
};
#endif
#ifdef _WIN32
/* How much a job, such as a container, lets this process commit, or SIZE_MAX. */
static size_t job_limit(void) {
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION job;
    if (!QueryInformationJobObject(NULL, JobObjectExtendedLimitInformation, &job, sizeof job, NULL)) return SIZE_MAX;
    DWORD set = job.BasicLimitInformation.LimitFlags;
    size_t most = set & JOB_OBJECT_LIMIT_PROCESS_MEMORY ? job.ProcessMemoryLimit : SIZE_MAX;
    if (set & JOB_OBJECT_LIMIT_JOB_MEMORY && job.JobMemoryLimit < most) most = job.JobMemoryLimit;
    return most;
}
#endif
#ifdef _WIN32
/* What is left of that. Others in the same job take of it too, and Windows doesn't say how much. */
static size_t job_room(size_t own) {
    size_t most = job_limit();
    return most == SIZE_MAX ? SIZE_MAX : own < most ? most - own : 0;
}
#endif
/* What the machine has, or the container that we are in. */
static size_t all_memory(void) {
    size_t most = phys_mem();
#ifdef _WIN32
    if (job_limit() < most) most = job_limit();
#elif defined(__linux__)
    for (int i = 0; i < 2; i++) {
        size_t n = told(GROUPS[i][0], "");
        if (n && n < most) most = n;
    }
#endif
    return most;
}
/* How much memory the system could still give to somebody, without anybody losing more than pages of files, and in `ours` how much this process has that
 * isn't pages of files. Answers 0 if the system doesn't say. */
static int ask_system(size_t *left, size_t *ours) {
#ifdef __APPLE__
    static mach_port_t host;
    if (!host) host = mach_host_self();
    vm_statistics64_data_t vm;
    task_vm_info_data_t task;
    mach_msg_type_number_t n = HOST_VM_INFO64_COUNT, k = TASK_VM_INFO_COUNT;
    if (host_statistics64(host, HOST_VM_INFO64, (host_info64_t)&vm, &n) || task_info(mach_task_self(), TASK_VM_INFO, (task_info_t)&task, &k)) return 0;
    *left = ((size_t)vm.free_count + vm.inactive_count) * vm_kernel_page_size;
    *ours = (size_t)task.phys_footprint;
    return 1;
#elif defined(_WIN32)
    /* Windows gives no more than it can keep, so what counts is what may still be committed, too. */
    MEMORYSTATUSEX all = {.dwLength = sizeof all};
    PROCESS_MEMORY_COUNTERS_EX own = {.cb = sizeof own};
    if (!GlobalMemoryStatusEx(&all) || !GetProcessMemoryInfo(GetCurrentProcess(), (PROCESS_MEMORY_COUNTERS *)&own, sizeof own)) return 0;
    *left = (size_t)(all.ullAvailPhys < all.ullAvailPageFile ? all.ullAvailPhys : all.ullAvailPageFile);
    *ours = own.PrivateUsage;
    if (job_room(*ours) < *left) *left = job_room(*ours);
    return 1;
#else
    size_t kb = told("/proc/meminfo", "MemAvailable:");
    char text[128] = {0};
    unsigned long long resident, files;
    int f = open("/proc/self/statm", O_RDONLY | O_CLOEXEC);
    ssize_t n = f < 0 ? -1 : read(f, text, sizeof text - 1);
    if (f >= 0) close(f);
    if (kb == SIZE_MAX || n <= 0 || sscanf(text, "%*u %llu %llu", &resident, &files) != 2) return 0;
    *left = kb << 10;
    *ours = resident > files ? (size_t)(resident - files) * page_size() : 0;
    for (int i = 0; i < 2; i++) {
        size_t most = told(GROUPS[i][0], ""), used = told(GROUPS[i][1], "");
        if (most == SIZE_MAX || used == SIZE_MAX) continue;
        size_t old = told(GROUPS[i][2], "inactive_file"), new = told(GROUPS[i][2], "active_file");
        if (old != SIZE_MAX && new != SIZE_MAX) used -= old + new < used ? old + new : used;
        size_t room = used < most ? most - used : 0;
        if (room < *left) *left = room;
    }
    return 1;
#endif
}
/* Without a limit we may have all that the system can give, but for a tenth of the memory, and for 512 MB if that isn't more than three tenths. That is for the
 * small blocks that nobody counts, and for everybody else. The answer is a new one if the last is older than `NEWS`, since others take memory too, and give it back.
 *
 * Linux ends a process that wants more than there is. macOS moves what others have to its swap file, and a query was no slower for that than with a
 * file of its own. So there we may have 70% of the memory whatever others have. */
static size_t look(void) {
    uint64_t t = now(), before = asked;
    size_t was = spare;
    if (was && (t - before < NEWS || !atomic_compare_exchange_strong(&asked, &before, t))) return was;
    static _Atomic size_t memory;
    if (!memory) memory = all_memory();
    size_t all = memory, small = all / 10 * 3, keep = all / 10, least = 1, left, ours, most = all / 10 * 7;
    if (small > (size_t)1 << 29) small = (size_t)1 << 29;
    if (keep < small) keep = small;
#ifdef __APPLE__
    least = most;
#endif
    if (ask_system(&left, &ours)) {
        /* What NumPy and others in this process have isn't ours to use again. */
        size_t have = live + hot_bytes;
        left += have < ours ? have : ours;
        most = left > keep + least ? left - keep : least;
        if (most > all - keep) most = all - keep;
    }
    asked = t;
    spare = most;
    return most;
}
/* Three quarters of the limit, so that what can't go to the file has the rest, or else what the system can give. */
uint64_t plc_budget(void) {
    size_t most = atomic_load_explicit(&limit, memory_order_relaxed);
    return most != SIZE_MAX ? most / 4 * 3 : look();
}
/* What may be in use, by what we knew last. */
static size_t allowed(void) {
    size_t n = atomic_load_explicit(&budget, memory_order_relaxed), most = atomic_load_explicit(&limit, memory_order_relaxed);
    if (n) return n;
    if (most != SIZE_MAX) return most / 4 * 3 ? most / 4 * 3 : 1;
    n = atomic_load_explicit(&spare, memory_order_relaxed);
    return n ? n : look();
}
/* Whether `more` bytes are too many. Before anything goes to a file the system is asked again. */
static int over(size_t more) {
    size_t want = atomic_load_explicit(&live, memory_order_relaxed) + more;
    if (want <= allowed()) return 0;
    if (budget || limit != SIZE_MAX) return 1;
    return want > look();
}

/* What isn't in use yet, or half of all if that is more: what is in use then can go to the file. */
uint64_t plc_room(void) {
    size_t most = budget ? budget : plc_budget(), used = live;
    return used < most / 2 ? most - used : most / 2;
}

#ifndef _WIN32
/* A file of `size` bytes, or -1. It has no name, so that nothing is left when the process ends in any way. With `solid` it has its place on the disk
 * already, and otherwise it is one hole. It reads `folder`, so it is called with the lock. */
static int new_file(off_t size, int solid) {
    if (folder && !*folder) return -1;
    const char *in = folder, *tmp = getenv("TMPDIR");
    char name[4096];
    if (!in) {
        in = tmp && *tmp ? tmp : "/tmp";
#ifdef __linux__
        struct statfs fs;
        if (!statfs(in, &fs) && fs.f_type == 0x01021994) in = "/var/tmp";  /* a tmpfs, which is memory */
#endif
    }
    if (snprintf(name, sizeof name, "%s/platelet-XXXXXX", in) >= (int)sizeof name) return -1;
    int f = mkstemp(name), good = f >= 0;
    if (!good) return -1;
    unlink(name);
    fcntl(f, F_SETFD, FD_CLOEXEC);
#ifdef __APPLE__
    fstore_t place = {.fst_flags = F_ALLOCATEALL, .fst_posmode = F_PEOFPOSMODE, .fst_length = size};
    good = !solid || !fcntl(f, F_PREALLOCATE, &place);
#else
    good = !solid || !fallocate(f, 0, 0, size);
#endif
    if (good && !ftruncate(f, size)) return f;
    close(f);
    return -1;
}
static size_t pages(size_t n) { return (n + page_size() - 1) & ~(page_size() - 1); }

/* If what we have is all that there is, pages of a file that wait to be written are in the way, and in a container the kernel may end the process because of
 * them. So then they never wait. Otherwise they can stay in memory that nobody else needs. */
static void write_through(int f) {
#ifdef __linux__
    if (limit == SIZE_MAX || limit > all_memory() / 2) fcntl(f, F_SETFL, O_RDWR | O_DIRECT);
#else
    (void)f;
#endif
}
/* A place for `n` bytes in file `nth`, or -1. It is called with the lock. */
static off_t reserve(size_t n, int *nth) {
    struct statvfs fs;
    int i = *nth = turn;
    turn = (turn + 1) % FILES;
    /* The file is as long as it will ever get. To make it longer later has to wait for everybody who writes. */
    if (file[i] < 0 && (file[i] = new_file(FILE_MOST, 0)) >= 0) write_through(file[i]);
    if (refused || file[i] < 0 || file_end[i] + (off_t)n > FILE_MOST) return -1;
    if (fstatvfs(file[i], &fs) || (uint64_t)fs.f_bavail * fs.f_frsize < (uint64_t)n + SPARE) {
        refused = 1;
        return -1;
    }
    off_t at = file_end[i];
    file_end[i] += (off_t)n;
    filed += n;
    written += n;
    return at;
}
/* Gives a place back. It is called without the lock. */
static void leave(uint32_t of, int nth, off_t at, size_t n) {
    lock_pool();
    int ours = of == set, f = file[nth];
    unlock_pool();
    if (!ours) return;
#ifdef __APPLE__
    struct fpunchhole hole = {.fp_offset = at, .fp_length = (off_t)n};
    int solid = fcntl(f, F_PUNCHHOLE, &hole);
#else
    int solid = fallocate(f, FALLOC_FL_PUNCH_HOLE | FALLOC_FL_KEEP_SIZE, at, (off_t)n);
#endif
    lock_pool();
    filed -= n;
    refused = 0;
    for (int i = 0; !filed && i < FILES; i++) {
        file_end[i] = 0;
        if (solid && file[i] >= 0 && (ftruncate(file[i], 0) || ftruncate(file[i], FILE_MOST))) refused = 1;
    }
    unlock_pool();
}
#endif

/* With PLATELET_STRICT_REST, writing to a block that rests ends the process, which shows a buffer that isn't finished after all. */
static void guard(Slot *s, int on) {
#if defined(PLATELET_STRICT_REST) && defined(_WIN32)
    DWORD before;
    VirtualProtect((void *)s->at, bytes_of(s->class), on ? PAGE_READONLY : PAGE_READWRITE, &before);
#elif defined(PLATELET_STRICT_REST)
    mprotect((void *)s->at, bytes_of(s->class), on ? PROT_READ : PROT_READ | PROT_WRITE);
#else
    (void)s, (void)on;
#endif
}
/* A strict build also checks the list of blocks that rest, whenever it changes. */
static void check(void) {
#ifdef PLATELET_STRICT_REST
    int32_t prev = 0;
    for (int32_t i = eldest; i; prev = i, i = slots[i - 1].next) {
        if (slots[i - 1].at <= GONE || slots[i - 1].state != RESTS || slots[i - 1].prev != prev) abort();
    }
    if (prev != youngest) abort();
#endif
}
static void part(Slot *s) {
    if (s->prev) slots[s->prev - 1].next = s->next;
    else eldest = s->next;
    if (s->next) slots[s->next - 1].prev = s->prev;
    else youngest = s->prev;
    s->state = BUSY;
    check();
    guard(s, 0);
}
#ifndef _WIN32
#ifdef PLATELET_STRICT_REST
enum { FILED_PAGES = PROT_READ };
#else
enum { FILED_PAGES = PROT_READ | PROT_WRITE };
#endif
static int write_all(int f, const char *p, size_t n, off_t at) {
    while (n) {
        ssize_t k = pwrite(f, p, n < 1 << 30 ? n : 1 << 30, at);
        if (k < 0 && errno == EINTR) continue;
#ifdef __linux__
        /* Not every file system can write so. */
        if (k < 0 && errno == EINVAL && fcntl(f, F_GETFL) & O_DIRECT && !fcntl(f, F_SETFL, O_RDWR)) continue;
#endif
        if (k <= 0) return 0;
        p += k;
        at += k;
        n -= (size_t)k;
    }
    return 1;
}
/* Moves blocks that rest to the file, the oldest first, until `more` bytes fit too. Whoever reads one meanwhile finds the same bytes before
 * and after. */
static void spill(size_t more) {
    size_t most = allowed();
    lock_pool();
    while (eldest && live + more > most) {
        Slot *s = &slots[eldest - 1];
        size_t n = pages(s->used), all = bytes_of(s->class);
        void *p = (void *)s->at;
        int nth;
        off_t at = reserve(n, &nth);
        if (at < 0) break;
        part(s);
        s->state = MOVES;
        guard(s, 1);
        moving++;
        live -= all;
        int f = file[nth];
        uint32_t of = set;
        unlock_pool();
        int done = write_all(f, p, n, at) && mmap(p, n, FILED_PAGES, MAP_PRIVATE | MAP_FIXED, f, at) != MAP_FAILED;
        if (done && s->apart) madvise(p, n, MADV_RANDOM);
        if (done && all > n) munmap((char *)p + n, all - n);
        if (!done) leave(of, nth, at, n);
        lock_pool();
        moving--;
        if (!done) guard(s, 0);
        s->state = done ? FILED : BUSY;
        s->set = of;
        s->nth = (int8_t)nth;
        s->place = at;
        s->span = n;
        if (!done) {
            live += all;
            refused = 1;
        }
    }
    unlock_pool();
}
/* Pages of a new file of `all` bytes, for `n` that the memory has no room for, or NULL. The file is the block's own, and its place on the disk
 * is there from the start: a write to a page that the disk can't take ends the process, and macOS hangs for seconds when several threads write to
 * pages of a hole. */
static void *file_pages(size_t n, size_t all) {
    lock_pool();
    int f = live + n > allowed() && !refused ? new_file((off_t)all, 1) : -1;
    unlock_pool();
    if (f < 0) return NULL;
    void *p = mmap(NULL, all, PROT_READ | PROT_WRITE, MAP_SHARED, f, 0);
    close(f);  /* the mapping keeps it */
    return p == MAP_FAILED ? NULL : p;
}
static void drop_file_pages(void *p, size_t n) { munmap(p, n); }
#else
/* As above. The files are temporary ones, which Windows keeps in memory while it can, and they are deleted when the process ends in any way. */
static void *file_pages(size_t n, size_t all) {
    static unsigned long long made;
    wchar_t dir[4096], name[4096];
    lock_pool();
    int good = live + n > allowed() && !refused && !(folder && !*folder);
    if (good && folder) good = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, folder, -1, dir, 4000) != 0;
    else if (good) good = GetTempPathW(4000, dir) - 1 < 3999;
    ULARGE_INTEGER room;
    if (good && GetDiskFreeSpaceExW(dir, &room, NULL, NULL) && room.QuadPart < (uint64_t)all + SPARE) good = !(refused = 1);
    if (good) swprintf(name, 4096, L"%ls\\platelet-%lu-%llu-%llu", dir, GetCurrentProcessId(), GetTickCount64(), ++made);
    unlock_pool();
    if (!good) return NULL;
    HANDLE f = CreateFileW(name, GENERIC_READ | GENERIC_WRITE | DELETE, FILE_SHARE_DELETE, NULL, CREATE_NEW,
                           FILE_ATTRIBUTE_TEMPORARY | FILE_FLAG_DELETE_ON_CLOSE, NULL);
    if (f == INVALID_HANDLE_VALUE) return NULL;
    /* The mapping makes the file as long as it is, or fails if the disk is full. */
    HANDLE m = CreateFileMappingW(f, NULL, PAGE_READWRITE, (DWORD)((uint64_t)all >> 32), (DWORD)all, NULL);
    void *p = m ? MapViewOfFile(m, FILE_MAP_WRITE, 0, 0, all) : NULL;
    if (m) CloseHandle(m);
    /* Gone from the folder now, as an unlinked file is: the view keeps what is in it. A file system that can't do this keeps the name until then. */
    FILE_DISPOSITION_INFO_EX gone = {FILE_DISPOSITION_FLAG_DELETE | FILE_DISPOSITION_FLAG_POSIX_SEMANTICS};
    if (p) SetFileInformationByHandle(f, FileDispositionInfoEx, &gone, sizeof gone);
    CloseHandle(f);
    return p;
}
static void drop_file_pages(void *p, size_t n) {
    (void)n;
    UnmapViewOfFile(p);
    lock_pool();
    refused = 0;
    unlock_pool();
}
/* What the process may still commit: what the system has, or less if a job says so. */
static size_t commit_room(void) {
    MEMORYSTATUSEX all = {.dwLength = sizeof all};
    PROCESS_MEMORY_COUNTERS_EX own = {.cb = sizeof own};
    if (!GlobalMemoryStatusEx(&all) || !GetProcessMemoryInfo(GetCurrentProcess(), (PROCESS_MEMORY_COUNTERS *)&own, sizeof own)) return 0;
    size_t room = (size_t)all.ullAvailPageFile, job = job_room(own.PrivateUsage);
    return job < room ? job : room;
}
/* Windows can't put a file where a block is without a moment in which a reader finds nothing there. So a block that rests stays where it is, and leaves
 * the working set: Windows writes it to its page file when the memory is wanted, and reads it back when somebody does. It stays committed, so this goes
 * only as far as more can be committed. */
static void spill(size_t more) {
    static _Atomic size_t keep;
    if (!keep) keep = all_memory() / 8;
    size_t most = allowed();
    lock_pool();
    while (eldest && live + more > most && !(folder && !*folder) && commit_room() > more + keep) {
        Slot *s = &slots[eldest - 1];
        size_t all = bytes_of(s->class);
        void *p = (void *)s->at;
        part(s);
        s->state = PAGED;
        guard(s, 1);
        live -= all;
        written += all;
        unlock_pool();
        VirtualUnlock(p, all);  /* says that the pages weren't locked, and takes them out of the working set all the same */
        lock_pool();
    }
    unlock_pool();
}
#endif
/* A new block that is pages of a file, if the memory has no room for it. */
static void *map_file(size_t n, int c) {
    size_t all = bytes_of(c);
    void *p = file_pages(n, all);
    if (!p) return NULL;
    lock_pool();
    int room = note((Slot){.at = (uintptr_t)p, .used = n, .class = c, .state = FILED, .span = all});
    if (room) written += all;
    unlock_pool();
    if (room) return p;
    drop_file_pages(p, all);
    return NULL;
}

static void rest(uintptr_t at) {
    lock_pool();
    Slot *s = find(at);
    if (s && s->state == BUSY) {
        s->state = RESTS;
        guard(s, 1);
        s->next = 0;
        s->prev = youngest;
        *(youngest ? &slots[youngest - 1].next : &eldest) = (int32_t)(s - slots) + 1;
        youngest = (int32_t)(s - slots) + 1;
        check();
    }
    unlock_pool();
}
/* If the block is in the file already, a page that is written to becomes memory again, which nobody counts. */
static void wake(uintptr_t at) {
    lock_pool();
    Slot *s;
    while ((s = find(at)) && s->state == MOVES) {
        unlock_pool();
        sched_yield();
        lock_pool();
    }
    if (s && s->state == RESTS) part(s);
#ifdef _WIN32
    if (s && s->state == PAGED) {  /* it is written to, so it is memory again, and counted */
        guard(s, 0);
        s->state = BUSY;
        live += bytes_of(s->class);
        if (live > peak) peak = live;
    }
#elif defined(PLATELET_STRICT_REST)
    if (s && s->state == FILED) mprotect((void *)s->at, s->span, PROT_READ | PROT_WRITE);
#endif
    unlock_pool();
}
/* The kernel reads 128 KB for every page that somebody touches, unless it knows better. */
static void read_apart(uintptr_t at) {
    lock_pool();
    Slot *s = find(at);
    if (s) s->apart = 1;
#ifndef _WIN32
    if (s && s->state == FILED) madvise((void *)s->at, s->span, MADV_RANDOM);
#endif
    unlock_pool();
}
void plc_use(const void *p, size_t n, uint64_t width, uint64_t how) {
    uintptr_t at = (uintptr_t)p, page = at & ~(page_size() - 1);
    if (how == 3) {
#ifndef _WIN32
        /* For a few pages the call costs more than it saves: a sort of 60M rows would make millions. */
        if (filed && n * width >= SOON) madvise((void *)page, at + n * width - page, MADV_WILLNEED);
#endif
    } else if (page == at) (how == 0 ? rest : how == 1 ? wake : read_apart)(at);
}
void plc_relieve(void) {
    /* Others may have taken memory since. A query that has little needn't know. */
    if (!budget && limit == SIZE_MAX && plc_in_use() > allowed() / 8) look();
    if (over(0)) spill(0);
}
uint64_t plc_spilled(void) {
    lock_pool();
    uint64_t n = written;
    written = 0;
    unlock_pool();
    return n;
}
int plc_set_folder(const char *path) {
    char *mine = path ? strdup(path) : NULL;
    if (path && !mine) return 0;
    lock_pool();
    if (path && folder ? !strcmp(path, folder) : path == folder) {
        refused = 0;
        unlock_pool();
        free(mine);
        return 1;
    }
    char *old = folder;
    folder = mine;
    refused = 0;
#ifndef _WIN32
    /* The old files stay open if there is something in them, since a thread may be writing. */
    forget_files(!filed);
#endif
    unlock_pool();
    free(old);
    return 1;
}

static void *take(size_t n, int zeroed) {
    if (n < LARGE || n > MOST) return NULL;
    int c = class_of(n);
    if (over(n)) {
        spill(n);
        void *p = n >= HUGE ? map_file(n, c) : NULL;
        if (p) return p;
    }
    lock_pool();
    last = now();
    Slot *s = pop(&hot[c]);
    if (!s && c + 1 < CLASSES) s = pop(&hot[c + 1]);
    int was_hot = s != NULL;
    if (!s) s = pop(&cold[c]);
    if (s) {
        c = s->class;
        s->used = n;
        s->apart = 0;
    }
    void *p = s ? (void *)s->at : NULL;
    if (was_hot) {
        hot_bytes -= bytes_of(c);
        live += bytes_of(c);
        if (live > peak) peak = live;
    } else if (s) {
        count(c);
    }
    unlock_pool();
    if (!p) return map(n, c);
    if (!was_hot && !reclaim_pages(p, bytes_of(c))) {
        lock_pool();
        live -= bytes_of(c);
        s->at = GONE;
        unlock_pool();
        drop_pages(p, bytes_of(c));
        return map(n, c);
    }
#ifdef __APPLE__
    if (zeroed) memset(p, 0, n);
#else
    /* `release_pages` left zeros in a cold one. */
    if (zeroed && was_hot) memset(p, 0, n);
#endif
    return p;
}

/* Whether the block was one of ours. */
static int give(void *p) {
    if ((uintptr_t)p % page_size()) return 0;
    lock_pool();
    Slot *s = find((uintptr_t)p);
    if (!s) {
        unlock_pool();
        return 0;
    }
    while (s->state == MOVES) {
        unlock_pool();
        sched_yield();
        lock_pool();
    }
    size_t n = bytes_of(s->class);
    if (s->state == RESTS) part(s);
    if (s->state == FILED) {
        size_t all = s->span;
#ifndef _WIN32
        uint32_t of = s->set;
        int nth = s->nth;
        off_t at = s->place;
#endif
        s->at = GONE;
        unlock_pool();
        drop_file_pages(p, all);  /* what was behind it may be somebody else's by now */
#ifndef _WIN32
        leave(of, nth, at, all);
#endif
        return 1;
    }
#ifdef _WIN32
    if (s->state == PAGED) {  /* to hand it out again would bring it back from the page file for nothing */
        s->at = GONE;
        unlock_pool();
        drop_pages(p, n);
        return 1;
    }
#endif
    live -= n;
    if (!most_hot) most_hot = phys_mem() / 8;
    if (!forked && hot_bytes + n <= most_hot) {
        push(&hot[s->class], s);
        hot_bytes += n;
        last = s->freed = now();
        if (!waiting) schedule_cool();
    } else chill(s);
    unlock_pool();
    return 1;
}

#ifdef _WIN32
/* Blood's runtime allocates with these two only. Its blocks are aligned to 64 bytes at most, and ours to 64 KiB. */
void *plc_aligned_malloc(size_t n, size_t align) __asm__("_aligned_malloc");
void *plc_aligned_malloc(size_t n, size_t align) {
    void *p = align <= 1 << 16 ? take(n, 0) : NULL;
    if (p) return p;
    InitOnceExecuteOnce(&crt_once, load_crt, NULL, NULL);
    return crt_malloc(n, align);
}
void plc_aligned_free(void *p) __asm__("_aligned_free");
void plc_aligned_free(void *p) {
    if (!p || give(p)) return;
    InitOnceExecuteOnce(&crt_once, load_crt, NULL, NULL);
    crt_free(p);
}
#else
void *malloc(size_t n) {
    void *p = take(n, 0);
#ifdef __APPLE__
    return p ? p : malloc_zone_malloc(malloc_default_zone(), n);
#else
    return p ? p : sys_malloc(n);
#endif
}
void *calloc(size_t count, size_t size) {
    size_t n;
    if (__builtin_mul_overflow(count, size, &n)) return NULL;
    void *p = take(n, 1);
#ifdef __APPLE__
    return p ? p : malloc_zone_calloc(malloc_default_zone(), count, size);
#else
    return p ? p : sys_calloc(count, size);
#endif
}
int posix_memalign(void **out, size_t align, size_t n) {
    *out = align <= page_size() ? take(n, 0) : NULL;
#ifdef __APPLE__
    if (!*out) *out = malloc_zone_memalign(malloc_default_zone(), align, n);
    return *out ? 0 : ENOMEM;
#else
    if (*out) return 0;
    return sys_posix_memalign(out, align, n);
#endif
}
void free(void *p) {
    if (!p || give(p)) return;
#ifdef __APPLE__
    malloc_zone_t *zone = malloc_zone_from_ptr(p);
    malloc_zone_free(zone ? zone : malloc_default_zone(), p);
#else
    sys_free(p);
#endif
}
void *realloc(void *p, size_t n) {
    if (!p) return malloc(n);
    size_t used = 0;
    if ((uintptr_t)p % page_size() == 0) {
        lock_pool();
        Slot *s = find((uintptr_t)p);
        if (s) {
            used = s->used;
            if (s->state == RESTS) part(s);
            if (s->state == BUSY && n >= LARGE && n <= bytes_of(s->class) && n > bytes_of(s->class) / 2) {
                s->used = n;
                unlock_pool();
                return p;
            }
        }
        unlock_pool();
    }
    if (!used) {
        if (n < LARGE) {
#ifdef __APPLE__
            malloc_zone_t *zone = malloc_zone_from_ptr(p);
            return malloc_zone_realloc(zone ? zone : malloc_default_zone(), p, n);
#else
            return sys_realloc(p, n);
#endif
        }
#ifdef __APPLE__
        used = malloc_size(p);
#else
        used = sys_usable_size(p);
#endif
    }
    void *q = malloc(n);
    if (!q) return NULL;
    memcpy(q, p, used < n ? used : n);
    free(p);
    return q;
}
#endif
#else
size_t plc_in_use(void) { return 0; }
size_t plc_limit(void) { return SIZE_MAX; }
uint64_t plc_peak(void) { return 0; }
int plc_set_limit(size_t bytes) { return bytes == SIZE_MAX; }
void plc_use(const void *p, size_t n, uint64_t width, uint64_t how) { (void)p, (void)n, (void)width, (void)how; }
void plc_relieve(void) {}
uint64_t plc_spilled(void) { return 0; }
int plc_set_folder(const char *path) { return (void)path, 1; }
int plc_full(void) { return 0; }
void plc_set_budget(size_t bytes) { (void)bytes; }
uint64_t plc_budget(void) { return UINT64_MAX; }
uint64_t plc_room(void) { return UINT64_MAX; }
#endif
