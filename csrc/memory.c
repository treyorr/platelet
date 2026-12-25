/* Memory for large buffers on macOS and Linux. A result of 10M rows is a gigabyte, and what the C library does with one that was freed is
 * slow either way: it unmaps the block, and new pages cost more than the writing, or it keeps the block as if it were in use, and then the
 * kernel compresses garbage when memory gets short. Here a freed block stays mapped for the next query. After a second without one the kernel
 * is told that nobody needs what is in it. Then it isn't counted as memory of this process, and the kernel can have it for nothing.
 *
 * Freed blocks that don't fit what is asked for next must not add up, or a query would need more memory than it uses. So a block may be
 * one size larger than it has to be, and all blocks together stay within what was ever in use at once, and an eighth.
 *
 * The engine and the glue are linked with these functions in place of the C library's. Python and everything else keep theirs. */
#if defined(__APPLE__) || defined(__linux__)
#ifdef __linux__
#define _GNU_SOURCE
#include <dlfcn.h>
#include <signal.h>
#include <unistd.h>
#else
#include <dispatch/dispatch.h>
#include <malloc/malloc.h>
#include <os/lock.h>
#include <sys/sysctl.h>
#endif
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>

enum {
    LARGE = 1 << 17,   /* bytes; the C library has the rest */
    CLASSES = 80,      /* four sizes for every power of two, up to 128 GiB */
    SLOTS = 1 << 16
};
static const size_t MOST = (size_t)1 << 36;
static const uint64_t IDLE = 1000000000ull;

/* Every block that we got from the system, by address, in a table with open addressing. */
typedef struct {
    uintptr_t at;      /* 0: free, GONE: was used */
    size_t used;       /* bytes that were asked for */
    int32_t class;
    int32_t next;      /* 1 + the slot of the next one in the list, if the block was freed */
} Slot;
enum { GONE = 1 };

static Slot slots[SLOTS];
static size_t filled;                 /* slots that aren't free */
static int32_t hot[CLASSES];          /* 1 + the slot of the block that was freed last */
static int32_t cold[CLASSES];         /* the same for blocks whose pages the kernel may take */
static size_t hot_bytes, most_hot;
static size_t live, most_live;        /* bytes in use, and the most since all freed blocks were cold */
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
static void release_pages(void *p, size_t n) { tell(p, n, MADV_FREE_REUSABLE); }
static void reclaim_pages(void *p, size_t n) { tell(p, n, MADV_FREE_REUSE); }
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
static void release_pages(void *p, size_t n) {
    int failed;
    while ((failed = madvise(p, n, MADV_DONTNEED)) && errno == EAGAIN) {}
    if (failed) memset(p, 0, n);
}
static void reclaim_pages(void *p, size_t n) { (void)p; (void)n; }

#ifdef __GLIBC__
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

static size_t bytes_of(int class) { return (size_t)(4 + class % 4) << (15 + class / 4); }
static int class_of(size_t n) {
    int bits = 63 - __builtin_clzll(n - 1);                   /* 2^bits < n <= 2^(bits + 1) */
    return n == LARGE ? 0 : (bits - 17) * 4 + (int)((n - 1) >> (bits - 2)) - 3;
}
static size_t hash(uintptr_t at) { return (at >> 12) * 0x9E3779B97F4A7C15u >> 48; }

static Slot *find(uintptr_t at) {
    for (size_t i = hash(at);; i = (i + 1) % SLOTS) {
        if (slots[i].at == at) return &slots[i];
        if (!slots[i].at) return NULL;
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
            munmap((void *)s->at, bytes_of(c));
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

#ifdef __APPLE__
/* Tells the kernel of all hot blocks, unless a query wants them meanwhile. */
static void cool(void *unused) {
    (void)unused;
    lock_pool();
    for (int c = 0; c < CLASSES && now() - last >= IDLE;) {
        Slot *s = pop(&hot[c]);
        if (!s) {
            c++;
            continue;
        }
        hot_bytes -= bytes_of(c);
        unlock_pool();
        release_pages((void *)s->at, bytes_of(c));
        lock_pool();
        push(&cold[c], s);
    }
    waiting = hot_bytes > 0;
    if (!waiting) most_live = live;
    if (waiting) dispatch_after_f(dispatch_time(DISPATCH_TIME_NOW, (int64_t)IDLE), dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), NULL, cool);
    unlock_pool();
}
static void schedule_cool(void) {
    waiting = 1;
    dispatch_after_f(dispatch_time(DISPATCH_TIME_NOW, (int64_t)IDLE), dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), NULL, cool);
}
#else
static void *cool_thread(void *unused) {
    (void)unused;
    for (;;) {
        uint64_t wait_ns = IDLE;
        lock_pool();
        if (hot_bytes == 0) {
            waiting = 0;
            most_live = live;
            unlock_pool();
            return NULL;
        }
        uint64_t elapsed = now() - last;
        if (elapsed >= IDLE) {
            for (int c = 0; c < CLASSES && now() - last >= IDLE;) {
                Slot *s = pop(&hot[c]);
                if (!s) {
                    c++;
                    continue;
                }
                hot_bytes -= bytes_of(c);
                unlock_pool();
                release_pages((void *)s->at, bytes_of(c));
                lock_pool();
                push(&cold[c], s);
            }
            if (hot_bytes == 0) {
                waiting = 0;
                most_live = live;
                unlock_pool();
                return NULL;
            }
            wait_ns = IDLE;
        } else {
            wait_ns = IDLE - elapsed;
        }
        unlock_pool();
        struct timespec ts = {(time_t)(wait_ns / 1000000000ull), (long)(wait_ns % 1000000000ull)};
        nanosleep(&ts, NULL);
    }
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

/* In a child of fork the lock has to be free, and nothing can run later. */
static void before_fork(void) { lock_pool(); }
static void after_fork(void) { unlock_pool(); }
static void in_child(void) {
    reset_lock_child();
    waiting = 0;
    forked = 1;
}
__attribute__((constructor)) static void on_fork(void) { pthread_atfork(before_fork, after_fork, in_child); }

/* Counts a block of class `c` that comes with new pages, and unmaps hot ones if that makes too many. Smaller ones go first, since what grows
 * leaves them behind. It is called with the lock, but lets go of it while the kernel works. */
static void count(int c) {
    struct { void *at; size_t n; } old[64];
    live += bytes_of(c);
    if (live > most_live) most_live = live;
    for (;;) {
        int n = 0;
        for (int i = 0; i < CLASSES; i++) {
            int k = i < c ? c - 1 - i : i;
            for (Slot *s; n < 64 && live + hot_bytes > most_live + most_live / 8 && (s = pop(&hot[k])); n++) {
                hot_bytes -= bytes_of(k);
                old[n].at = (void *)s->at;
                old[n].n = bytes_of(k);
                s->at = GONE;  /* before the address can come back as another block */
            }
        }
        if (!n) return;
        unlock_pool();
        for (int i = 0; i < n; i++) munmap(old[i].at, old[i].n);
        lock_pool();
    }
}

/* A new block, or nothing if the C library has to do it. */
static void *map(size_t n, int c) {
    void *p = mmap(NULL, bytes_of(c), PROT_READ | PROT_WRITE, MAP_ANON | MAP_PRIVATE, -1, 0);
    if (p == MAP_FAILED) return NULL;
    lock_pool();
    if (filled >= SLOTS / 4 * 3) sweep();
    int room = filled < SLOTS / 4 * 3;
    if (room) {
        size_t i = hash((uintptr_t)p);
        while (slots[i].at > GONE) i = (i + 1) % SLOTS;
        filled += !slots[i].at;
        slots[i] = (Slot){(uintptr_t)p, n, c, 0};
        count(c);
    }
    unlock_pool();
    if (room) return p;
    munmap(p, bytes_of(c));
    return NULL;
}

static void *take(size_t n, int zeroed) {
    if (n < LARGE || n > MOST) return NULL;
    int c = class_of(n);
    lock_pool();
    last = now();
    Slot *s = pop(&hot[c]);
    if (!s && c + 1 < CLASSES) s = pop(&hot[c + 1]);
    int was_hot = s != NULL;
    if (!s) s = pop(&cold[c]);
    if (s) {
        c = s->class;
        s->used = n;
    }
    void *p = s ? (void *)s->at : NULL;
    if (was_hot) {
        hot_bytes -= bytes_of(c);
        live += bytes_of(c);
    } else if (s) {
        count(c);
    }
    unlock_pool();
    if (!p) return map(n, c);
    if (!was_hot) reclaim_pages(p, bytes_of(c));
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
    size_t n = bytes_of(s->class);
    live -= n;
    if (!most_hot) most_hot = phys_mem() / 8;
    if (!forked && hot_bytes + n <= most_hot) {
        push(&hot[s->class], s);
        hot_bytes += n;
        last = now();
        if (!waiting) schedule_cool();
    } else {
        /* Nobody else knows the block now, so the kernel can be told without the lock. */
        unlock_pool();
        release_pages(p, n);
        lock_pool();
        push(&cold[s->class], s);
    }
    unlock_pool();
    return 1;
}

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
            if (n >= LARGE && n <= bytes_of(s->class) && n > bytes_of(s->class) / 2) {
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
