/* What Blood can't express: the address of a slice, bytes handed to C, and Arrow's release callbacks. */
#include "shim.h"

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "platelet_ffi.h"

typedef platelet_ffi_Place Place;
typedef platelet_ffi_Shape Shape;

uint64_t plc_addr(const void *p, size_t n) {
    (void)n;
    return (uint64_t)(uintptr_t)p;
}

/* What a Blood slice looks like in memory. It is copied before the next call on this thread. */
uint64_t plc_slice(uint64_t addr, uint64_t n) {
    static _Thread_local struct {
        const void *data;
        uint64_t len;
    } slice;
    static const uint64_t empty[2];
    slice.data = n ? (const void *)(uintptr_t)addr : (const void *)empty;
    slice.len = n;
    return (uint64_t)(uintptr_t)&slice;
}

void plc_reply(uint64_t to, const uint8_t *bytes, size_t n) {
    Reply *r = (Reply *)(uintptr_t)to;
    free(r->data);
    r->data = malloc(n + 1);
    if (!r->data) {
        r->lost = 1;
        return;
    }
    memcpy(r->data, bytes, n);
    r->data[n] = 0;
    r->len = n;
}

/* --- Types: by number, as in engine/base/type.blood. --- */

static const struct {
    const char *format;
    int width;
} types[] = {{"b", 0},  {"c", 1}, {"s", 2}, {"i", 4}, {"l", 8},  {"C", 1},   {"S", 2},    {"I", 4},
             {"L", 8},  {"f", 4}, {"g", 8}, {"vu", 16}, {"tdD", 4}, {"tsu:", 8}, {"tDu", 8}};
enum { TY_BOOLEAN = 0, TY_STRING = 11, TY_DATETIME = 13, OTHER = 15 };
int plc_width(int type) { return types[type].width; }

/* --- Schema: every node owns its name and format, the root owns its children. --- */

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

/* `bytes` is `Schema.encode` from engine/exec/decode.blood. */
int plc_schema(const char *bytes, struct ArrowSchema *out) {
    const char *p = bytes + 1;
    uint32_t n = read_u32(&p);
    struct ArrowSchema **ptrs = calloc(n + 1, sizeof(*ptrs) + sizeof(**ptrs));
    if (!ptrs) return ENOMEM;
    struct ArrowSchema *kids = (struct ArrowSchema *)(ptrs + n + 1);
    *out = (struct ArrowSchema){.format = "+s", .name = "", .children = ptrs, .release = release_schema, .private_data = ptrs};
    for (uint32_t i = 0; i < n; i++) {
        int type = *p++;
        if (type == OTHER) {
            release_schema(out);
            return ENOTSUP;
        }
        uint32_t len = read_u32(&p);
        const char *from = p;
        p += len;
        uint32_t shown = read_u32(&p);
        p += shown;
        uint32_t zone = read_u32(&p);
        size_t format = strlen(types[type].format);
        /* The name, and after it the format with the time zone. */
        char *name = malloc(len + 1 + format + zone + 1);
        if (!name) {
            release_schema(out);
            return ENOMEM;
        }
        memcpy(name, from, len);
        name[len] = 0;
        memcpy(name + len + 1, types[type].format, format);
        memcpy(name + len + 1 + format, p, zone);
        name[len + 1 + format + zone] = 0;
        p += zone;
        kids[i] = (struct ArrowSchema){.format = name + len + 1, .name = name, .flags = 2, .release = release_field};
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
        /* Arrow counts `offset` for every buffer, and `values` is past it already. */
        k->buffers[1] = (const void *)(uintptr_t)(at.values - at.shift * (uint64_t)types[at.ty].width);
        k->buffers[2] = at.heap_len ? (const void *)(uintptr_t)at.heap : (const void *)empty;
        k->buffers[3] = &k->heap_len;
        k->array = (struct ArrowArray){
            .length = (int64_t)at.rows, .null_count = (int64_t)at.nulls, .offset = (int64_t)at.shift, .n_buffers = at.ty == TY_STRING ? 4 : 2,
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
    if (pl_frame_schema(s->frame, (uint64_t)(uintptr_t)&r) == 1) rc = r.data ? plc_schema(r.data, out) : ENOMEM;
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
    struct ArrowSchema schema;
    int rc = get_schema(out, &schema); /* so that a type we can't express fails here */
    if (rc) release_stream(out);
    else schema.release(&schema);
    return rc;
}

/* --- A stream of one array that someone else made --- */

typedef struct {
    struct ArrowSchema schema;
    struct ArrowArray array;
} One;

static int one_schema(struct ArrowArrayStream *s, struct ArrowSchema *out) {
    One *o = s->private_data;
    *out = o->schema;
    o->schema.release = NULL;
    return out->release ? 0 : EINVAL;
}
static int one_next(struct ArrowArrayStream *s, struct ArrowArray *out) {
    One *o = s->private_data;
    *out = o->array;
    o->array.release = NULL;
    return 0;
}
static const char *one_error(struct ArrowArrayStream *s) { return (void)s, NULL; }
static void one_release(struct ArrowArrayStream *s) {
    One *o = s->private_data;
    if (o->schema.release) o->schema.release(&o->schema);
    if (o->array.release) o->array.release(&o->array);
    free(o);
    s->release = NULL;
}

int plc_batch(struct ArrowSchema *schema, struct ArrowArray *array, struct ArrowArrayStream *out) {
    One *o = malloc(sizeof *o);
    if (!o) return ENOMEM;
    *o = (One){*schema, *array};
    schema->release = NULL;
    array->release = NULL;
    *out = (struct ArrowArrayStream){one_schema, one_next, one_error, one_release, o};
    return 0;
}

/* --- Import: the whole stream, flattened into pieces of one column each. --- */

typedef struct {
    Import head;
    struct ArrowSchema schema;
    struct ArrowArray *arrays;
    uint64_t n;
    char *text;
    uint64_t *rows, **tables;
    Piece *pieces;
    struct ArrowArray *kept; /* children that were moved out of `arrays` */
    uint64_t n_kept;
} Held;

void plc_drop_import(uint64_t import) {
    Held *h = (Held *)(uintptr_t)import;
    for (uint64_t i = 0; i < h->n; i++)
        if (h->arrays[i].release) h->arrays[i].release(&h->arrays[i]);
    for (uint64_t i = 0; i < h->n_kept; i++) h->kept[i].release(&h->kept[i]);
    free(h->kept);
    if (h->schema.release) h->schema.release(&h->schema);
    for (uint64_t i = 0; h->tables && i < h->n * (uint64_t)h->schema.n_children; i++) free(h->tables[i]);
    free(h->tables);
    free(h->arrays);
    free(h->text);
    free(h->rows);
    free(h->pieces);
    free(h);
}

/* Lets go of the text that was copied, which are the pieces that can't stay where they are. A parent can only be released as a whole, so
 * the other children are moved out of it first. */
void plc_trim(uint64_t import) {
    Held *h = (Held *)(uintptr_t)import;
    uint64_t cols = (uint64_t)h->schema.n_children, all = h->n * cols, copied = 0;
    for (uint64_t i = 0; i < all; i++) copied += h->pieces[i].kind != 0;
    if (!copied || !(h->kept = malloc((all - copied + 1) * sizeof *h->kept))) return;
    for (uint64_t b = 0; b < h->n; b++) {
        for (uint64_t i = 0; i < cols; i++) {
            struct ArrowArray *c = h->arrays[b].children[i];
            if (h->pieces[b * cols + i].kind || !c->release) continue;
            h->kept[h->n_kept++] = *c;
            c->release = NULL;
        }
        h->arrays[b].release(&h->arrays[b]);
    }
}

/* The number of a type, and what to call one that we have no number for. */
static int type_of(const struct ArrowSchema *s, const char **note) {
    const char *f = s->format;
    *note = "";
    if (s->dictionary) {
        *note = "Categorical";
        return OTHER;
    }
    if (!strncmp(f, "tsu:", 4)) {
        *note = f + 4;
        return TY_DATETIME;
    }
    if (!strcmp(f, "u") || !strcmp(f, "U")) return TY_STRING;
    for (int i = 0; i < OTHER; i++)
        if (!strcmp(f, types[i].format)) return i;
    static const struct {
        const char *start, *name;
    } others[] = {{"n", "Null"}, {"e", "Float16"}, {"d:", "Decimal"}, {"td", "Date64"}, {"tt", "Time"}, {"ts", "Datetime in another unit"}, {"tD", "Duration in another unit"},
                  {"ti", "Interval"}, {"+l", "List"}, {"+L", "List"}, {"+w", "List"}, {"+v", "List"}, {"+s", "Struct"}, {"+m", "Map"}};
    *note = "Binary";
    for (size_t i = 0; i < sizeof others / sizeof *others; i++)
        if (!strncmp(f, others[i].start, strlen(others[i].start))) {
            *note = others[i].name;
            break;
        }
    return OTHER;
}

static void put_text(char **p, const char *s) {
    uint32_t n = (uint32_t)strlen(s);
    memcpy(*p, &n, 4);
    memcpy(*p + 4, s, n);
    *p += 4 + n;
}

/* The schema as `Schema.decode` reads it. */
static int describe(Held *h) {
    size_t size = 5;
    const char *note;
    for (int64_t i = 0; i < h->schema.n_children; i++) {
        const struct ArrowSchema *c = h->schema.children[i];
        type_of(c, &note);
        size += 13 + (c->name ? strlen(c->name) : 0) + strlen(note);
    }
    h->text = malloc(size);
    if (!h->text) return ENOMEM;
    char *p = h->text;
    uint32_t n = (uint32_t)h->schema.n_children;
    *p++ = 0;
    memcpy(p, &n, 4);
    p += 4;
    for (int64_t i = 0; i < h->schema.n_children; i++) {
        const struct ArrowSchema *c = h->schema.children[i];
        *p++ = (char)type_of(c, &note);
        put_text(&p, c->name ? c->name : "");
        put_text(&p, "");
        put_text(&p, note);
    }
    h->head.schema = (uint64_t)(uintptr_t)h->text;
    h->head.schema_len = size;
    return 0;
}

static int flatten(Held *h) {
    uint64_t cols = (uint64_t)h->schema.n_children;
    h->rows = calloc(h->n + 1, sizeof *h->rows);
    h->pieces = calloc(h->n * cols + 1, sizeof *h->pieces);
    h->tables = calloc(h->n * cols + 1, sizeof *h->tables);
    if (!h->rows || !h->pieces || !h->tables) return ENOMEM;
    for (uint64_t b = 0; b < h->n; b++) {
        const struct ArrowArray *a = &h->arrays[b];
        h->rows[b] = (uint64_t)a->length;
        for (uint64_t i = 0; i < cols; i++) {
            const struct ArrowArray *c = a->children[i];
            const char *f = h->schema.children[i]->format, *note;
            Piece *p = &h->pieces[b * cols + i];
            p->type = (uint64_t)type_of(h->schema.children[i], &note);
            p->rows = h->rows[b];
            if (p->type == OTHER) continue;
            p->shift = (uint64_t)(a->offset + c->offset);
            /* A count is about the whole child, of which the parent may show a part. */
            p->nulls = c->null_count == 0 ? 0 : (uint64_t)-1;
            p->valid = p->nulls ? (uint64_t)(uintptr_t)c->buffers[0] : 0;
            if (!p->valid) p->nulls = 0;
            p->kind = f[0] == 'u' ? 1 : f[0] == 'U' ? 2 : 0;
            uint64_t width = p->kind ? p->kind * 4 : (uint64_t)types[p->type].width;
            p->values = (uint64_t)(uintptr_t)c->buffers[1] + p->shift * width;
            if (p->kind) p->heap = (uint64_t)(uintptr_t)c->buffers[2];
            else if (p->type == TY_STRING) {
                uint64_t n = (uint64_t)c->n_buffers - 3;
                const int64_t *lens = c->buffers[c->n_buffers - 1];
                if (n == 1) {
                    p->heap = (uint64_t)(uintptr_t)c->buffers[2];
                    p->heap_len = (uint64_t)lens[0];
                } else if (n > 1) {
                    uint64_t *t = h->tables[b * cols + i] = malloc(n * 16);
                    if (!t) return ENOMEM;
                    for (uint64_t k = 0; k < n; k++) {
                        t[k] = (uint64_t)(uintptr_t)c->buffers[2 + k];
                        t[n + k] = (uint64_t)lens[k];
                    }
                    p->kind = 3;
                    p->heap = (uint64_t)(uintptr_t)t;
                    p->heap_len = n;
                }
            }
        }
    }
    h->head.blocks = h->n;
    h->head.rows = (uint64_t)(uintptr_t)h->rows;
    h->head.pieces = (uint64_t)(uintptr_t)h->pieces;
    return 0;
}

static void refuse(uint64_t to, const char *class, const char *text) {
    char line[512];
    int n = snprintf(line, sizeof line, "%s\n%s", class, text);
    plc_reply(to, (const uint8_t *)line, n < (int)sizeof line ? (size_t)n : sizeof line - 1);
}

/* A producer may leave the count open. */
static int has_null_rows(const struct ArrowArray *a) {
    const uint8_t *valid = a->n_buffers > 0 ? a->buffers[0] : NULL;
    if (a->null_count >= 0 || !valid) return a->null_count > 0;
    for (int64_t i = a->offset; i < a->offset + a->length; i++)
        if (!(valid[i >> 3] >> (i & 7) & 1)) return 1;
    return 0;
}

/* Reads the stream to its end and releases it. Answers an Import, or zero with the error in `to`. */
uint64_t plc_import(uint64_t stream, uint64_t to) {
    struct ArrowArrayStream *s = (struct ArrowArrayStream *)(uintptr_t)stream;
    Held *h = calloc(1, sizeof *h);
    const char *text = NULL;
    int rc = h ? s->get_schema(s, &h->schema) : ENOMEM;
    if (!rc && strcmp(h->schema.format, "+s")) text = "from_arrow takes a table, and this is a single column";
    for (uint64_t room = 0; !rc && !text;) {
        if (h->n == room) {
            room = room ? room * 2 : 8;
            struct ArrowArray *more = realloc(h->arrays, room * sizeof *more);
            if (!more) {
                rc = ENOMEM;
                break;
            }
            h->arrays = more;
        }
        struct ArrowArray *a = &h->arrays[h->n];
        memset(a, 0, sizeof *a);
        rc = s->get_next(s, a);
        if (rc || !a->release) break;
        h->n++;
        if (has_null_rows(a)) text = "a table from Arrow has rows that are null as a whole";
    }
    if (rc && h && rc != ENOMEM) text = s->get_last_error(s);
    if (!rc && !text) rc = describe(h);
    if (!rc && !text) rc = flatten(h);
    if (rc || text) refuse(to, text && !rc ? "UnsupportedError" : "ParseError", text ? text : rc == ENOMEM ? "out of memory" : "the Arrow stream failed");
    s->release(s);
    if (!rc && !text) return (uint64_t)(uintptr_t)h;
    if (h) plc_drop_import((uint64_t)(uintptr_t)h);
    return 0;
}
