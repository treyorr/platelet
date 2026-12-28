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

/* A stream of ours, whose memory plc_drop_import frees. `Import` and `Piece` in engine/ffi/frame.blood. */
typedef struct {
    uint64_t type, rows, nulls, shift, valid, values, heap, heap_len;
    uint64_t kind;
} Piece;
typedef struct {
    uint64_t schema, schema_len, blocks, rows, pieces;
} Import;

/* A query that can be stopped, on the stack of whoever waits for it. */
typedef struct {
    void *thread;  /* the PyThreadState that let go of the GIL */
    uint64_t looked; /* when signals were looked after last, in nanoseconds */
    uint64_t caller; /* Python's main thread if the query was called there, or else 0 */
    _Atomic int stop;
    size_t in_use, limit; /* if it stopped because it went over the limit, these two in bytes */
    int full;             /* and whether the disk had no room */
} Call;

/* What memory.c knows of large buffers, in bytes. A limit of SIZE_MAX is none. Setting one answers 0 if this build can't have it. */
size_t plc_in_use(void);
size_t plc_limit(void);
int plc_set_limit(size_t bytes);
/* The most that was in use since the last call. */
uint64_t plc_peak(void);
/* `plc_relieve` sends blocks that rest to a file if more is in use than the budget, and `plc_spilled` answers how
 * many bytes went since the last call. `plc_set_folder` says where the file is, with NULL for where temporary files are and "" for no file at all. */
/* What becomes of `n` things of `width` bytes at `p`: `Use` in engine/base/caller.blood. */
void plc_use(const void *p, size_t n, uint64_t width, uint64_t how);
void plc_relieve(void);
uint64_t plc_spilled(void);
int plc_set_folder(const char *path);
/* Whether the disk took no more when the file was written to last. */
int plc_full(void);
/* For tests: how much may be in use before anything goes to the file. 0: as much as usual. */
void plc_set_budget(size_t bytes);
uint64_t plc_budget(void);
uint64_t plc_room(void);

/* Streams a frame, one batch per block, without copying. Answers 0, or an errno code. */
int plc_stream(uint64_t frame, struct ArrowArrayStream *out);

/* An Arrow schema from `Schema.encode` in engine/exec/decode.blood. Answers 0, or an errno code. */
int plc_schema(const char *bytes, struct ArrowSchema *out);
/* A stream of one array, which moves into it with its schema. Answers 0, or an errno code. */
int plc_batch(struct ArrowSchema *schema, struct ArrowArray *array, struct ArrowArrayStream *out);
/* Bytes per value of a type at rest, by its number. */
int plc_width(int type);

/* In values.c, for files that include Python.h. */
#ifdef Py_PYTHON_H
PyObject *plc_values(uint64_t frame, uint64_t column, uint64_t from, uint64_t n);
PyObject *plc_packed(uint64_t frame, uint64_t column);
int plc_has_nulls(uint64_t frame, uint64_t column);
int plc_fill(uint64_t frame, uint64_t column, uint64_t dest, uint64_t n, uint64_t stride, int mode);
int plc_lists(PyObject *schema, PyObject *columns, Py_ssize_t rows, struct ArrowArrayStream *out);
#endif
