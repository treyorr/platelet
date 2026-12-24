#pragma once
#include <stddef.h>
#include <stdint.h>

/* Bytes that a call into the engine sends back. Zero it first, free `data` afterwards. */
typedef struct {
    char *data;
    size_t len;
    int lost; /* no memory for the bytes */
} Reply;

/* The Arrow C stream interface, https://arrow.apache.org/docs/format/CStreamInterface.html */
struct ArrowSchema {
    const char *format, *name, *metadata;
    int64_t flags, n_children;
    struct ArrowSchema **children, *dictionary;
    void (*release)(struct ArrowSchema *);
    void *private_data;
};
struct ArrowArray {
    int64_t length, null_count, offset, n_buffers, n_children;
    const void **buffers;
    struct ArrowArray **children, *dictionary;
    void (*release)(struct ArrowArray *);
    void *private_data;
};
struct ArrowArrayStream {
    int (*get_schema)(struct ArrowArrayStream *, struct ArrowSchema *);
    int (*get_next)(struct ArrowArrayStream *, struct ArrowArray *);
    const char *(*get_last_error)(struct ArrowArrayStream *);
    void (*release)(struct ArrowArrayStream *);
    void *private_data;
};

/* Streams a frame, one batch per block, without copying. Answers 0, or an errno code. */
int plc_stream(uint64_t frame, struct ArrowArrayStream *out);
