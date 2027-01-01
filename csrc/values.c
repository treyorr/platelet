/* Python values out of frames and into them. Dates, times and durations are whole numbers here; _values.py turns them into
 * Python's own. Stable ABI, like _engine.c. */
#define Py_LIMITED_API 0x030a0000
#include <Python.h>
#include <errno.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "platelet_ffi.h"
#include "shim.h"

enum { TY_BOOLEAN, TY_INT8, TY_INT16, TY_INT32, TY_INT64, TY_UINT8, TY_UINT16, TY_UINT32, TY_UINT64, TY_FLOAT32, TY_FLOAT64, TY_STRING, TY_DATE, TY_DATETIME, TY_DURATION };

static int bit(const uint8_t *bits, uint64_t i) { return bits[i >> 3] >> (i & 7) & 1; }

/* --- Out --- */

static PyObject *none(void) {
    Py_INCREF(Py_None);
    return Py_None;
}

static PyObject *value_at(const platelet_ffi_Place *p, uint64_t i) {
    const char *b = (const char *)(uintptr_t)p->values;
    const char *heap = (const char *)(uintptr_t)p->heap;
#define NUMBER(T, make) { T x; memcpy(&x, b + i * sizeof x, sizeof x); return make(x); }
    switch (p->ty) {
    case TY_BOOLEAN: return PyBool_FromLong(bit((const uint8_t *)b, i + p->shift));
    case TY_INT8: NUMBER(int8_t, PyLong_FromLong)
    case TY_INT16: NUMBER(int16_t, PyLong_FromLong)
    case TY_INT32: case TY_DATE: NUMBER(int32_t, PyLong_FromLong)
    case TY_UINT8: NUMBER(uint8_t, PyLong_FromLong)
    case TY_UINT16: NUMBER(uint16_t, PyLong_FromLong)
    case TY_UINT32: NUMBER(uint32_t, PyLong_FromUnsignedLong)
    case TY_UINT64: NUMBER(uint64_t, PyLong_FromUnsignedLongLong)
    case TY_FLOAT32: NUMBER(float, PyFloat_FromDouble)
    case TY_FLOAT64: NUMBER(double, PyFloat_FromDouble)
    case TY_STRING: {
        uint32_t view[4];
        memcpy(view, b + i * 16, 16);
        return PyUnicode_FromStringAndSize(view[0] > 12 ? heap + view[3] : b + i * 16 + 4, view[0]);
    }
    default: NUMBER(int64_t, PyLong_FromLongLong)
    }
#undef NUMBER
}

/* The values `from..from + n` of a column, as a list. */
PyObject *plc_values(uint64_t frame, uint64_t column, uint64_t from, uint64_t n) {
    platelet_ffi_Shape shape = {0};
    pl_frame_shape(frame, &shape);
    if (from > shape.rows) from = shape.rows;
    if (n > shape.rows - from) n = shape.rows - from;
    PyObject *out = PyList_New((Py_ssize_t)n);
    uint64_t at = 0;
    for (uint64_t block = 0; out && at < n && block < shape.blocks; block++) {
        platelet_ffi_Place p = {0};
        if (pl_frame_place(frame, block, column, &p) != 1) {
            Py_CLEAR(out);
            PyErr_SetString(PyExc_IndexError, "no such column");
            break;
        }
        if (from >= p.rows) {
            from -= p.rows;
            continue;
        }
        const uint8_t *valid = (const uint8_t *)(uintptr_t)p.valid;
        for (uint64_t i = from; out && i < p.rows && at < n; i++, at++) {
            PyObject *v = valid && !bit(valid, i + p.shift) ? none() : value_at(&p, i);
            if (v) PyList_SetItem(out, (Py_ssize_t)at, v);
            else Py_CLEAR(out);
        }
        from = 0;
    }
    return out;
}

/* A whole column that isn't text: its values as bytes, side by side at their own width and with a byte for each Boolean, and None, or a byte for each row that is
 * 1 where it is null. What lies under a null can be anything. */
PyObject *plc_packed(uint64_t frame, uint64_t column) {
    platelet_ffi_Shape shape = {0};
    platelet_ffi_Place p = {0};
    pl_frame_shape(frame, &shape);
    size_t width = 0;
    PyObject *values = NULL, *nulls = NULL, *out = NULL;
    uint64_t at = 0;
    for (uint64_t block = 0; block < shape.blocks; block++, at += p.rows) {
        if (pl_frame_place(frame, block, column, &p) != 1 || p.ty > TY_DURATION || p.ty == TY_STRING) {
            PyErr_SetString(PyExc_ValueError, "no such column of numbers");
            goto end;
        }
        const char *from = (const char *)(uintptr_t)p.values;
        const uint8_t *valid = (const uint8_t *)(uintptr_t)p.valid;
        if (!values) {
            width = p.ty == TY_BOOLEAN ? 1 : (size_t)plc_width((int)p.ty);
            if (!(values = PyBytes_FromStringAndSize(NULL, (Py_ssize_t)(shape.rows * width)))) goto end;
        }
        char *to = PyBytes_AsString(values) + at * width;
        if (p.ty == TY_BOOLEAN) for (uint64_t i = 0; i < p.rows; i++) to[i] = (char)bit((const uint8_t *)from, i + p.shift);
        else if (p.rows) memcpy(to, from, p.rows * width);
        if (!valid) continue;
        if (!nulls) {
            if (!(nulls = PyBytes_FromStringAndSize(NULL, (Py_ssize_t)shape.rows))) goto end;
            memset(PyBytes_AsString(nulls), 0, shape.rows);
        }
        char *flags = PyBytes_AsString(nulls) + at;
        for (uint64_t i = 0; i < p.rows; i++) flags[i] = (char)!bit(valid, i + p.shift);
    }
    if (!values && !(values = PyBytes_FromStringAndSize(NULL, 0))) goto end;
    out = PyTuple_Pack(2, values, nulls ? nulls : Py_None);
end:
    Py_XDECREF(values);
    Py_XDECREF(nulls);
    return out;
}

int plc_has_nulls(uint64_t frame, uint64_t column) {
    platelet_ffi_Shape shape = {0};
    platelet_ffi_Place p = {0};
    pl_frame_shape(frame, &shape);
    for (uint64_t block = 0; block < shape.blocks; block++) {
        if (pl_frame_place(frame, block, column, &p) != 1) {
            PyErr_SetString(PyExc_IndexError, "no such column");
            return -1;
        }
        if (p.valid) return 1;
    }
    return 0;
}

static double load_f64(const char *from, uint64_t i, int ty, uint64_t shift) {
    switch (ty) {
    case TY_BOOLEAN: return bit((const uint8_t *)from, i + shift);
    case TY_INT8: { int8_t x; memcpy(&x, from + i, 1); return x; }
    case TY_INT16: { int16_t x; memcpy(&x, from + i * 2, 2); return x; }
    case TY_INT32: case TY_DATE: { int32_t x; memcpy(&x, from + i * 4, 4); return x; }
    case TY_INT64: case TY_DATETIME: case TY_DURATION: { int64_t x; memcpy(&x, from + i * 8, 8); return (double)x; }
    case TY_UINT8: return (uint8_t)from[i];
    case TY_UINT16: { uint16_t x; memcpy(&x, from + i * 2, 2); return x; }
    case TY_UINT32: { uint32_t x; memcpy(&x, from + i * 4, 4); return x; }
    case TY_UINT64: { uint64_t x; memcpy(&x, from + i * 8, 8); return (double)x; }
    case TY_FLOAT32: { float x; memcpy(&x, from + i * 4, 4); return x; }
    default: { double x; memcpy(&x, from + i * 8, 8); return x; }
    }
}

static int64_t load_i64(const char *from, uint64_t i, int ty, uint64_t shift) {
    switch (ty) {
    case TY_BOOLEAN: return bit((const uint8_t *)from, i + shift);
    case TY_INT8: return (int8_t)from[i];
    case TY_INT16: { int16_t x; memcpy(&x, from + i * 2, 2); return x; }
    case TY_INT32: case TY_DATE: { int32_t x; memcpy(&x, from + i * 4, 4); return x; }
    case TY_UINT8: return (uint8_t)from[i];
    case TY_UINT16: { uint16_t x; memcpy(&x, from + i * 2, 2); return x; }
    case TY_UINT32: { uint32_t x; memcpy(&x, from + i * 4, 4); return x; }
    case TY_UINT64: { uint64_t x; memcpy(&x, from + i * 8, 8); return (int64_t)x; }
    case TY_FLOAT32: { float x; memcpy(&x, from + i * 4, 4); return (int64_t)x; }
    case TY_FLOAT64: { double x; memcpy(&x, from + i * 8, 8); return (int64_t)x; }
    default: { int64_t x; memcpy(&x, from + i * 8, 8); return x; }
    }
}

/* mode 0: native bytes (Boolean as a byte per row). 1: float64, null -> NaN. 2: float32, null -> NaN. 3: int64. */
int plc_fill(uint64_t frame, uint64_t column, uint64_t dest, uint64_t n, uint64_t stride, int mode) {
    platelet_ffi_Shape shape = {0};
    platelet_ffi_Place p = {0};
    pl_frame_shape(frame, &shape);
    if (stride == 0 || n < shape.rows) {
        PyErr_SetString(PyExc_ValueError, "buffer is too small for this column");
        return -1;
    }
    uint64_t at = 0;
    for (uint64_t block = 0; block < shape.blocks; block++, at += p.rows) {
        if (pl_frame_place(frame, block, column, &p) != 1 || p.ty > TY_DURATION || p.ty == TY_STRING) {
            PyErr_SetString(PyExc_ValueError, "no such column of numbers");
            return -1;
        }
        const char *from = (const char *)(uintptr_t)p.values;
        const uint8_t *valid = (const uint8_t *)(uintptr_t)p.valid;
        char *to = (char *)(uintptr_t)dest + at * stride;
        size_t width = p.ty == TY_BOOLEAN ? 1 : (size_t)plc_width((int)p.ty);
        if (mode == 0 && p.ty != TY_BOOLEAN && stride == width && p.rows) {
            memcpy(to, from, p.rows * width);
            continue;
        }
        for (uint64_t i = 0; i < p.rows; i++) {
            char *cell = to + i * stride;
            int gone = valid && !bit(valid, i + p.shift);
            if (mode == 1) {
                double x = gone ? NAN : load_f64(from, i, (int)p.ty, p.shift);
                memcpy(cell, &x, 8);
            } else if (mode == 2) {
                float x = gone ? NAN : (float)load_f64(from, i, (int)p.ty, p.shift);
                memcpy(cell, &x, 4);
            } else if (mode == 3) {
                int64_t x = gone ? 0 : load_i64(from, i, (int)p.ty, p.shift);
                memcpy(cell, &x, 8);
            } else if (p.ty == TY_BOOLEAN) {
                cell[0] = (char)bit((const uint8_t *)from, i + p.shift);
            } else {
                memcpy(cell, from + i * width, width);
            }
        }
    }
    return 0;
}

/* --- In: a stream of one batch, whose memory goes with it. --- */

typedef struct {
    struct ArrowArray array;
    const void *buffers[4]; /* null flags, values, and for text its heap and the heap's length */
    int64_t heap_len;
    PyObject *held; /* the bytes that the values are in, if they aren't ours */
} Kid;
typedef struct {
    char *schema;
    uint64_t rows, cols, sent;
    const void *no_buffer[1];
    struct ArrowArray **ptrs;
    Kid kids[];
} Lists;

static void keep_quiet(struct ArrowArray *a) { a->release = NULL; }

static void free_lists(Lists *l) {
    for (uint64_t i = 0; i < l->cols; i++) {
        Kid *k = &l->kids[i];
        if (k->held) { /* the last frame may go while the GIL is released */
            PyGILState_STATE had = PyGILState_Ensure();
            Py_DECREF(k->held);
            PyGILState_Release(had);
            k->buffers[1] = NULL;
        }
        for (int b = 0; b < 3; b++) free((void *)k->buffers[b]);
    }
    free(l->schema);
    free(l);
}
static void release_all(struct ArrowArray *a) {
    a->release = NULL;
    free_lists(a->private_data);
}
static int lists_schema(struct ArrowArrayStream *s, struct ArrowSchema *out) { return plc_schema(((Lists *)s->private_data)->schema, out); }
static int lists_next(struct ArrowArrayStream *s, struct ArrowArray *out) {
    Lists *l = s->private_data;
    memset(out, 0, sizeof *out);
    if (l->sent) return 0;
    l->sent = 1;
    *out = (struct ArrowArray){.length = (int64_t)l->rows, .n_buffers = 1, .n_children = (int64_t)l->cols, .buffers = l->no_buffer, .children = l->ptrs,
                               .release = release_all, .private_data = l};
    return 0;
}
static const char *lists_error(struct ArrowArrayStream *s) { return ((Lists *)s->private_data)->sent ? NULL : "no memory"; }
static void lists_release(struct ArrowArrayStream *s) {
    if (!((Lists *)s->private_data)->sent) free_lists(s->private_data);
    s->release = NULL;
}

static int fits(long long x, int type) {
    static const long long low[] = {0, INT8_MIN, INT16_MIN, INT32_MIN, 0, 0, 0, 0}, high[] = {0, INT8_MAX, INT16_MAX, INT32_MAX, 0, UINT8_MAX, UINT16_MAX, UINT32_MAX};
    return type == TY_DATE ? x >= INT32_MIN && x <= INT32_MAX : type == TY_INT64 || type > TY_STRING || (x >= low[type] && x <= high[type]);
}

/* A text as a view: its length, then either all of it, or four bytes and its place in the heap. */
static int put_text(Kid *k, char *data, Py_ssize_t i, PyObject *v, size_t *room) {
    Py_ssize_t n;
    const char *s = PyUnicode_AsUTF8AndSize(v, &n);
    if (!s) return -1;
    uint32_t len = (uint32_t)n, at = (uint32_t)k->heap_len;
    memcpy(data + i * 16, &len, 4);
    memcpy(data + i * 16 + 4, s, n > 12 ? 4 : (size_t)n);
    if (n <= 12) return 0;
    if (k->heap_len + n > INT32_MAX) return PyErr_SetString(PyExc_MemoryError, "a column can't take more than 2 GiB of text at once"), -1;
    if ((size_t)(k->heap_len + n) > *room) {
        size_t more = (size_t)(k->heap_len + n) * 2 + 64;
        char *bigger = realloc((void *)k->buffers[2], more);
        if (!bigger) return PyErr_NoMemory(), -1;
        *room = more, k->buffers[2] = bigger;
    }
    memcpy((char *)k->buffers[2] + at, s, (size_t)n);
    memcpy(data + i * 16 + 12, &at, 4);
    k->heap_len += n;
    return 0;
}

static int put(char *data, Py_ssize_t i, PyObject *v, int type) {
    if (type == TY_FLOAT64 || type == TY_FLOAT32) {
        double x = PyFloat_AsDouble(v);
        if (x == -1 && PyErr_Occurred()) return -1;
        float y = (float)x;
        type == TY_FLOAT64 ? memcpy(data + i * 8, &x, 8) : memcpy(data + i * 4, &y, 4);
        return 0;
    }
    if (type == TY_BOOLEAN) {
        int yes = PyObject_IsTrue(v);
        if (yes > 0) data[i >> 3] |= (char)(1 << (i & 7));
        return yes < 0 ? -1 : 0;
    }
    if (type == TY_UINT64) {
        unsigned long long x = PyLong_AsUnsignedLongLong(v);
        if (x == (unsigned long long)-1 && PyErr_Occurred()) return -1;
        memcpy(data + i * 8, &x, 8);
        return 0;
    }
    long long x = PyLong_AsLongLong(v);
    if (x == -1 && PyErr_Occurred()) return -1;
    if (!fits(x, type)) return PyErr_SetString(PyExc_OverflowError, "out of range"), -1;
    memcpy(data + i * plc_width(type), &x, (size_t)plc_width(type)); /* little-endian */
    return 0;
}

/* One column, from a list, or from bytes that are its values already. Those are used where they are. */
static int fill(Kid *k, PyObject *values, int type, Py_ssize_t rows) {
    size_t width = (size_t)plc_width(type), size = type == TY_BOOLEAN ? (size_t)rows / 8 + 8 : ((size_t)rows + 1) * width;
    int64_t nulls = 0;
    if (PyBytes_Check(values)) {
        char *from;
        Py_ssize_t n;
        if (PyBytes_AsStringAndSize(values, &from, &n) || n != rows * (Py_ssize_t)width) return PyErr_SetString(PyExc_ValueError, "the columns have different lengths"), -1;
        Py_INCREF(values);
        k->held = values;
        k->buffers[1] = from;
    } else {
        char *data = calloc(1, size);
        size_t room = 0;
        k->buffers[1] = data;
        if (!data) return PyErr_NoMemory(), -1;
        uint8_t *valid = NULL;
        for (Py_ssize_t i = 0; i < rows; i++) {
            PyObject *v = PyList_GetItem(values, i);
            if (!v) return -1;
            if (v == Py_None) {
                if (!valid) {
                    k->buffers[0] = valid = malloc((size_t)rows / 8 + 8);
                    if (!valid) return PyErr_NoMemory(), -1;
                    memset(valid, 0xff, (size_t)rows / 8 + 8);
                }
                valid[i >> 3] &= (uint8_t)~(1 << (i & 7));
                nulls++;
            } else if (type == TY_STRING ? put_text(k, data, i, v, &room) : put(data, i, v, type)) return -1;
        }
        for (int i = 0; i < 3; i++) plc_use(k->buffers[i], 0, 1, 0);
    }
    k->buffers[3] = &k->heap_len;
    k->array = (struct ArrowArray){.length = rows, .null_count = nulls, .n_buffers = type == TY_STRING ? 4 : 2, .buffers = k->buffers, .release = keep_quiet};
    return 0;
}

/* A stream over `columns`, whose types `schema` gives, as `Schema.encode` in engine/exec/decode.blood. */
int plc_lists(PyObject *schema, PyObject *columns, Py_ssize_t rows, struct ArrowArrayStream *out) {
    Py_ssize_t cols = PyList_Size(columns), size;
    char *bytes;
    if (cols < 0 || PyBytes_AsStringAndSize(schema, &bytes, &size)) return -1;
    Lists *l = calloc(1, sizeof *l + (size_t)cols * (sizeof(Kid) + sizeof(void *)));
    if (l) l->schema = malloc((size_t)size);
    if (!l || !l->schema) {
        free(l);
        PyErr_NoMemory();
        return -1;
    }
    memcpy(l->schema, bytes, (size_t)size);
    l->rows = (uint64_t)rows, l->cols = (uint64_t)cols;
    l->ptrs = (struct ArrowArray **)(l->kids + cols);
    const char *p = bytes + 5;
    for (Py_ssize_t i = 0; i < cols; i++) {
        int type = *p++;
        for (int t = 0; t < 3; t++) {
            uint32_t n;
            memcpy(&n, p, 4);
            p += 4 + n;
        }
        l->ptrs[i] = &l->kids[i].array;
        if (fill(&l->kids[i], PyList_GetItem(columns, i), type, rows)) {
            free_lists(l);
            return -1;
        }
    }
    *out = (struct ArrowArrayStream){lists_schema, lists_next, lists_error, lists_release, l};
    return 0;
}
