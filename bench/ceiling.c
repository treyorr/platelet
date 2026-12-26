// What the machine can do, for bench/ceiling.py: memory bandwidth, and codecs of other libraries on all threads.
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

enum { MOST = 256 };

typedef struct {
    int kind, threads, index;
    uint8_t *a, *b;
    size_t n;
    void **fns;
    const uint64_t *at, *in, *out, *place;
    size_t pages;
    _Atomic size_t *next, *made, *bad;
} Job;

static _Atomic uint64_t sink;

static double now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec * 1e-9;
}

static double together(Job job, void *(*run)(void *)) {
    pthread_t threads[MOST];
    Job jobs[MOST];
    double start = now();
    for (int i = 0; i < job.threads; i++) {
        jobs[i] = job;
        jobs[i].index = i;
        pthread_create(&threads[i], 0, run, &jobs[i]);
    }
    for (int i = 0; i < job.threads; i++) pthread_join(threads[i], 0);
    return now() - start;
}

// A block at a time from a counter, so that slow cores take fewer.
static void *move(void *p) {
    Job *j = p;
    const size_t block = 1 << 20;
    uint64_t sum = 0;
    for (size_t i; (i = atomic_fetch_add(j->next, 1)) < j->n / block;) {
        uint8_t *a = j->a + i * block, *b = j->b + i * block;
        if (j->kind == 0) {
            const uint64_t *x = (const uint64_t *)a;
            for (size_t k = 0; k < block / 8; k++) sum += x[k];
        } else if (j->kind == 1) memcpy(b, a, block);
        else memset(b, (int)i, block);
    }
    atomic_fetch_add(&sink, sum);
    return 0;
}

// Seconds to read (0), copy (1) or write (2) n bytes.
double bandwidth(int kind, int threads, uint8_t *a, uint8_t *b, size_t n) {
    _Atomic size_t next = 0;
    return together((Job){.kind = kind, .threads = threads, .a = a, .b = b, .n = n, .next = &next}, move);
}

typedef size_t Zstd(void *, void *, size_t, const void *, size_t);
typedef size_t ZstdLevel(void *, void *, size_t, const void *, size_t, int);
typedef int Lz4(const char *, char *, int, int);

// Pages from a counter. Each goes to a buffer that its thread keeps, or to its place in b. fns: for zstd the function and one that makes a context, for LZ4 the function.
static void *code(void *p) {
    Job *j = p;
    size_t most = 0, made = 0, bad = 0;
    for (size_t i = 0; i < j->pages; i++) if (j->out[i] > most) most = j->out[i];
    uint8_t *kept = j->place ? 0 : malloc(most);
    void *context = j->kind < 2 ? ((void *(*)(void))j->fns[1])() : 0;
    for (size_t i; (i = atomic_fetch_add(j->next, 1)) < j->pages;) {
        const uint8_t *from = j->a + j->at[i];
        uint8_t *to = j->place ? j->b + j->place[i] : kept;
        size_t got;
        if (j->kind == 0) got = ((Zstd *)j->fns[0])(context, to, j->out[i], from, j->in[i]);
        else if (j->kind == 1) got = ((ZstdLevel *)j->fns[0])(context, to, j->out[i], from, j->in[i], 1);
        else got = (size_t)((Lz4 *)j->fns[0])((const char *)from, (char *)to, (int)j->in[i], (int)j->out[i]);
        if (got == 0 || got > j->out[i] || (j->kind == 0 && got != j->out[i])) bad++;
        else made += got;
    }
    free(kept);  // the contexts stay: the process measures and ends
    atomic_fetch_add(j->made, made);
    atomic_fetch_add(j->bad, bad);
    return 0;
}

// Seconds to unpack zstd (0), or to pack with zstd's level 1 (1) or LZ4 (2). Negative if a page failed. made: bytes that came out.
double codec(int kind, int threads, void **fns, uint8_t *a, uint8_t *b, const uint64_t *at, const uint64_t *in, const uint64_t *out, const uint64_t *place,
             size_t pages, uint64_t *made) {
    _Atomic size_t next = 0, total = 0, bad = 0;
    double took = together((Job){.kind = kind, .threads = threads, .fns = fns, .a = a, .b = b, .at = at, .in = in, .out = out, .place = place, .pages = pages,
                                 .next = &next, .made = &total, .bad = &bad}, code);
    *made = total;
    return bad ? -1 : took;
}
