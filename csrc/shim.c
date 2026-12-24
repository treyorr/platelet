/* What Blood can't express: the address of a slice, bytes handed to C, and Arrow's release callbacks. */
#include "shim.h"

#include <errno.h>
#include <stdlib.h>
#include <string.h>

#include "platelet_ffi.h"

typedef platelet_ffi_Place Place;
typedef platelet_ffi_Shape Shape;

uint64_t plc_addr(const void *p, size_t n) {
    (void)n;
    return (uint64_t)(uintptr_t)p;
}

void plc_reply(uint64_t to, const uint8_t *bytes, size_t n) {
    Reply *r = (Reply *)(uintptr_t)to;
    r->data = malloc(n + 1);
    if (!r->data) {
        r->lost = 1;
        return;
    }
    memcpy(r->data, bytes, n);
    r->data[n] = 0;
    r->len = n;
}

/* --- Schema: every node owns its name, the root owns its children. --- */

static void release_field(struct ArrowSchema *s) {
    free((void *)s->name);
    s->release = NULL;
}

static void release_schema(struct ArrowSchema *s) {
    for (int64_t i = 0; i < s->n_children; i++)
        if (s->children[i]->release) s->children[i]->release(s->children[i]);
    free(s->private_data);
    s->release = NULL;
}

static uint32_t read_u32(const char **p) {
    uint32_t n;
    memcpy(&n, *p, 4);
    *p += 4;
    return n;
}

/* `bytes` is `Schema.encode` from engine/core/expr.blood. */
static int build_schema(const char *bytes, struct ArrowSchema *out) {
    static const char *const formats[] = {"l", "g", "vu"};
    const char *p = bytes + 1;
    uint32_t n = read_u32(&p);
    struct ArrowSchema **ptrs = calloc(n + 1, sizeof(*ptrs) + sizeof(**ptrs));
    if (!ptrs) return ENOMEM;
    struct ArrowSchema *kids = (struct ArrowSchema *)(ptrs + n + 1);
    *out = (struct ArrowSchema){.format = "+s", .name = "", .children = ptrs, .release = release_schema, .private_data = ptrs};
    for (uint32_t i = 0; i < n; i++) {
        int type = *p++;
        uint32_t len = read_u32(&p);
        char *name = malloc(len + 1);
        if (!name) {
            release_schema(out);
            return ENOMEM;
        }
        memcpy(name, p, len);
        name[len] = 0;
        p += len;
        uint32_t shown = read_u32(&p);
        p += shown;
        kids[i] = (struct ArrowSchema){.format = formats[type], .name = name, .flags = 2, .release = release_field};
        ptrs[i] = &kids[i];
        out->n_children = i + 1;
    }
    return 0;
}

/* --- Arrays: one allocation and one frame handle per batch, counted by the arrays still alive, because
 * a consumer may move a child out and keep it longer than its parent. --- */

typedef struct {
    struct ArrowArray array;
    const void *buffers[4];
    int64_t heap_len;
} Kid;

typedef struct {
    int alive;
    uint64_t frame;
    const void *no_buffer[1];
    struct ArrowArray **ptrs;
    Kid kids[];
} Batch;

static void let_go(Batch *b) {
    if (__atomic_sub_fetch(&b->alive, 1, __ATOMIC_ACQ_REL) == 0) {
        pl_frame_free(b->frame);
        free(b);
    }
}

static void release_kid(struct ArrowArray *a) {
    Batch *b = a->private_data;
    a->release = NULL;
    let_go(b);
}

static void release_batch(struct ArrowArray *a) {
    Batch *b = a->private_data;
    for (int64_t i = 0; i < a->n_children; i++)
        if (a->children[i]->release) a->children[i]->release(a->children[i]);
    a->release = NULL;
    let_go(b);
}

static int build_batch(uint64_t frame, uint64_t block, uint64_t cols, struct ArrowArray *out) {
    static const uint64_t empty[8];
    Batch *b = calloc(1, sizeof(Batch) + cols * (sizeof(Kid) + sizeof(struct ArrowArray *)));
    if (!b) return ENOMEM;
    b->ptrs = (struct ArrowArray **)(b->kids + cols);
    b->alive = 1;
    b->frame = pl_frame_share(frame);
    if (!b->frame) {
        free(b);
        return EMFILE;
    }
    *out = (struct ArrowArray){.n_buffers = 1, .buffers = b->no_buffer, .children = b->ptrs, .release = release_batch, .private_data = b};
    for (uint64_t i = 0; i < cols; i++) {
        Place at = {0};
        if (pl_frame_place(frame, block, i, &at) != 1) {
            release_batch(out);
            return EIO;
        }
        Kid *k = &b->kids[i];
        k->heap_len = (int64_t)at.heap_len;
        k->buffers[0] = (const void *)(uintptr_t)at.valid;
        k->buffers[1] = (const void *)(uintptr_t)at.values;
        k->buffers[2] = at.heap_len ? (const void *)(uintptr_t)at.heap : (const void *)empty;
        k->buffers[3] = &k->heap_len;
        k->array = (struct ArrowArray){
            .length = (int64_t)at.rows, .null_count = (int64_t)at.nulls, .n_buffers = at.text ? 4 : 2,
            .buffers = k->buffers, .release = release_kid, .private_data = b};
        b->alive++;
        b->ptrs[i] = &k->array;
        out->length = (int64_t)at.rows;
        out->n_children = (int64_t)i + 1;
    }
    return 0;
}

/* --- Stream --- */

typedef struct {
    uint64_t frame, next;
    Shape shape;
    const char *error;
} Stream;

static int get_schema(struct ArrowArrayStream *stream, struct ArrowSchema *out) {
    Stream *s = stream->private_data;
    Reply r = {0};
    int rc = EIO;
    if (pl_frame_schema(s->frame, (uint64_t)(uintptr_t)&r) == 1) rc = r.data ? build_schema(r.data, out) : ENOMEM;
    free(r.data);
    s->error = rc ? "platelet could not export the schema" : NULL;
    return rc;
}

static int get_next(struct ArrowArrayStream *stream, struct ArrowArray *out) {
    Stream *s = stream->private_data;
    memset(out, 0, sizeof *out);
    s->error = NULL;
    if (s->next == s->shape.blocks) return 0;
    int rc = build_batch(s->frame, s->next, s->shape.cols, out);
    if (rc) s->error = rc == EMFILE ? "too many exported batches are alive (65,535 at most)" : "platelet could not export a batch";
    else s->next++;
    return rc;
}

static const char *get_last_error(struct ArrowArrayStream *stream) { return ((Stream *)stream->private_data)->error; }

static void release_stream(struct ArrowArrayStream *stream) {
    Stream *s = stream->private_data;
    pl_frame_free(s->frame);
    free(s);
    stream->release = NULL;
}

int plc_stream(uint64_t frame, struct ArrowArrayStream *out) {
    Stream *s = calloc(1, sizeof *s);
    if (!s) return ENOMEM;
    s->frame = pl_frame_share(frame);
    if (!s->frame || pl_frame_shape(s->frame, &s->shape) != 1) {
        if (s->frame) pl_frame_free(s->frame);
        free(s);
        return EMFILE;
    }
    *out = (struct ArrowArrayStream){get_schema, get_next, get_last_error, release_stream, s};
    return 0;
}
