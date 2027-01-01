/* The CPython side of the engine: bytes in, bytes or a Frame out. Stable ABI, one binary for 3.10 on. */
#define Py_LIMITED_API 0x030a0000
#include <Python.h>
#include <errno.h>
#include <stdatomic.h>
#include <stdlib.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <bcrypt.h>
#else
#include <pthread.h>
#include <time.h>
#include <unistd.h>
#include <sys/random.h>
#endif
#ifdef __linux__
#include <sys/syscall.h>
#endif

#include "platelet_ffi.h"
#include "shim.h"

#define TO(r) ((uint64_t)(uintptr_t)(r))
/* An argument parsed as "S". The caller's tuple keeps it alive while the GIL is released. "y#" would be
 * shorter, but built with the headers of 3.13 it fails at run time on 3.12 and older. */
typedef struct {
    char *data;
    Py_ssize_t len;
} Bytes;
#define BYTES(b) (const uint8_t *)(b).data, (size_t)(b).len
static Bytes view(PyObject *o) {
    Bytes b = {0};
    PyBytes_AsStringAndSize(o, &b.data, &b.len);
    return b;
}

static PyTypeObject *FrameType;
#define NOT_YET "a column has a type that platelet can't hand over yet; look at .schema"

/* Raises platelet._errors.<class>, or Python's own ValueError. */
static void raise(const char *class, PyObject *text) {
    PyObject *errors = text ? PyImport_ImportModule(strcmp(class, "ValueError") ? "platelet._errors" : "builtins") : NULL;
    PyObject *type = errors ? PyObject_GetAttrString(errors, class) : NULL;
    if (type) PyErr_SetObject(type, text);
    Py_XDECREF(type);
    Py_XDECREF(errors);
    Py_XDECREF(text);
}

/* Raises an OSError for `errno\npath`. Python picks the subclass by the number. */
static void raise_os(char *what, const char *end) {
    int code = atoi(what);
    char *path = strchr(what, '\n') + 1;
    PyObject *name = PyUnicode_DecodeFSDefaultAndSize(path, end - path);
    PyObject *e = name ? PyObject_CallFunction(PyExc_OSError, "isO", code, strerror(code), name) : NULL;
    if (e) PyErr_SetObject((PyObject *)Py_TYPE(e), e);
    Py_XDECREF(e);
    Py_XDECREF(name);
}

/* Raises what a failed call left behind: `Class\nmessage`, `OSError\nerrno\npath`, or the trap that stopped it. Call it on the
 * thread that made the call, before any other call into the engine. */
static PyObject *fail(Reply *r) {
    int trap = blood_last_trap_code();
    if (r->data && !trap) {
        char *text = strchr(r->data, '\n');
        if (text) {
            *text++ = 0;
            if (!strcmp(r->data, "OSError")) raise_os(text, r->data + r->len);
            else raise(r->data, PyUnicode_DecodeUTF8(text, (Py_ssize_t)(r->data + r->len - text), "replace"));
        }
    } else if (r->lost) PyErr_NoMemory();
    else raise("EngineError", PyUnicode_FromFormat("the engine stopped (%d: %s); this is a bug in platelet", trap, trap ? blood_last_trap_msg() : "no result"));
    free(r->data);
    return NULL;
}

static PyObject *answer(int status, Reply *r) {
    if (status != 1 || !r->data) return fail(r);
    PyObject *out = PyBytes_FromStringAndSize(r->data, (Py_ssize_t)r->len);
    free(r->data);
    return out;
}

/* --- What a query asks its caller. `base.Caller` in engine/base/caller.blood. --- */

static uint64_t seed;
uint64_t plc_seed(void) { return seed; }

#define NAP 50000000u /* how long Ctrl-C may go unnoticed, in nanoseconds */
#ifdef __APPLE__
static uint64_t now(void) { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }
static int is_main_thread(void) { return pthread_main_np(); }
#elif defined(_WIN32)
static uint64_t now(void) {
    LARGE_INTEGER t, per; /* a second has `per` of these */
    QueryPerformanceFrequency(&per);
    QueryPerformanceCounter(&t);
    return (uint64_t)(t.QuadPart / per.QuadPart) * 1000000000ull + (uint64_t)(t.QuadPart % per.QuadPart) * 1000000000ull / (uint64_t)per.QuadPart;
}
/* Windows doesn't say which thread is the first. Python does, if somebody imported `threading`; else there is only the main one to ask. It is
 * not imported for this, which would make every import of platelet slower. It is called with the GIL. */
static int is_main_thread(void) {
    PyObject *threading = PyDict_GetItemString(PyImport_GetModuleDict(), "threading");
    if (!threading) return 1;
    PyObject *thread = PyObject_CallMethod(threading, "main_thread", NULL);
    PyObject *ident = thread ? PyObject_GetAttrString(thread, "ident") : NULL;
    int it_is = ident && PyLong_AsUnsignedLong(ident) == GetCurrentThreadId();
    Py_XDECREF(ident);
    Py_XDECREF(thread);
    PyErr_Clear();
    return it_is;
}
#else
static uint64_t now(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}
#ifdef __linux__
static int is_main_thread(void) { return (pid_t)syscall(SYS_gettid) == getpid(); }
#else
static int is_main_thread(void) { return 0; }
#endif
#endif
#ifdef _WIN32
static uint64_t me(void) { return GetCurrentThreadId(); }
#else
static uint64_t me(void) { return (uint64_t)(uintptr_t)pthread_self(); }
#endif

uint64_t plc_clock(void) { return now(); }
int plc_listens(uint64_t call) { return ((Call *)(uintptr_t)call)->caller == me(); }

/* The query that gives up because all of them together went over the limit. The others go on, with the memory that it frees. */
static _Atomic uint64_t gives_up;

static int over_limit(Call *c) {
    plc_relieve();
    size_t in_use = plc_in_use(), limit = plc_limit();
    uint64_t nobody = 0;
    if (in_use <= limit || !atomic_compare_exchange_strong(&gives_up, &nobody, TO(c))) return 0;
    c->in_use = in_use;
    c->limit = limit;
    c->full = plc_full();
    atomic_store(&c->stop, 1);
    return 1;
}

/* Python runs signal handlers on its main thread only, and that is waiting for the query. So it looks after them here,
 * every now and then. If a handler raises, the exception stays pending and the query stops. */
int plc_stopped(uint64_t call) {
    Call *c = (Call *)(uintptr_t)call;
    if (atomic_load_explicit(&c->stop, memory_order_relaxed) || over_limit(c)) return 1;
    if (c->caller != me()) return 0;
    uint64_t t = now();
    if (t - c->looked < NAP) return 0;
    PyEval_RestoreThread(c->thread);
    int raised = PyErr_CheckSignals();
    c->thread = PyEval_SaveThread();
    c->looked = now();
    if (raised) atomic_store(&c->stop, 1);
    return raised != 0;
}

/* --- Frame --- */

typedef struct {
    PyObject_HEAD
    uint64_t handle;
} Frame;

static void frame_dealloc(PyObject *self) {
    PyTypeObject *type = Py_TYPE(self);
    pl_frame_free(((Frame *)self)->handle);
    PyObject_Free(self);
    Py_DECREF(type);
}

static Py_ssize_t frame_len(PyObject *self) {
    platelet_ffi_Shape shape = {0};
    pl_frame_shape(((Frame *)self)->handle, &shape);
    return (Py_ssize_t)shape.rows;
}

static void end_stream(PyObject *capsule) {
    struct ArrowArrayStream *s = PyCapsule_GetPointer(capsule, "arrow_array_stream");
    if (!s) {
        PyErr_Clear();
        return;
    }
    if (s->release) s->release(s);
    free(s);
}

static void end_schema(PyObject *capsule) {
    struct ArrowSchema *s = PyCapsule_GetPointer(capsule, "arrow_schema");
    if (s->release) s->release(s);
    free(s);
}

/* From `Schema.encode`. */
static PyObject *arrow_schema(PyObject *Py_UNUSED(module), PyObject *bytes) {
    char *from = PyBytes_AsString(bytes);
    struct ArrowSchema *s = from ? calloc(1, sizeof *s) : NULL;
    if (!s) return from ? PyErr_NoMemory() : NULL;
    int rc = plc_schema(from, s);
    if (rc) {
        free(s);
        if (rc == ENOMEM) return PyErr_NoMemory();
        raise("UnsupportedError", PyUnicode_FromString(NOT_YET));
        return NULL;
    }
    PyObject *capsule = PyCapsule_New(s, "arrow_schema", end_schema);
    if (!capsule) {
        s->release(s);
        free(s);
    }
    return capsule;
}

static PyObject *frame_stream(PyObject *self, PyObject *Py_UNUSED(none)) {
    struct ArrowArrayStream *s = calloc(1, sizeof *s);
    if (!s) return PyErr_NoMemory();
    int rc = plc_stream(((Frame *)self)->handle, s);
    if (rc) {
        free(s);
        if (rc == ENOTSUP) raise("UnsupportedError", PyUnicode_FromString(NOT_YET));
        else raise("EngineError", PyUnicode_FromString("too many frames and exported batches are alive (65,535 at most)"));
        return NULL;
    }
    PyObject *capsule = PyCapsule_New(s, "arrow_array_stream", end_stream);
    if (!capsule) {
        s->release(s);
        free(s);
    }
    return capsule;
}

static PyObject *frame_schema(PyObject *self, PyObject *Py_UNUSED(none)) {
    Reply r = {0};
    int status = pl_frame_schema(((Frame *)self)->handle, TO(&r));
    return answer(status, &r);
}

static PyObject *frame_values(PyObject *self, PyObject *args) {
    unsigned long long column, from, n;
    if (!PyArg_ParseTuple(args, "KKK", &column, &from, &n)) return NULL;
    return plc_values(((Frame *)self)->handle, column, from, n);
}

static PyObject *frame_packed(PyObject *self, PyObject *args) {
    unsigned long long column;
    if (!PyArg_ParseTuple(args, "K", &column)) return NULL;
    return plc_packed(((Frame *)self)->handle, column);
}

static PyObject *frame_has_nulls(PyObject *self, PyObject *args) {
    unsigned long long column;
    if (!PyArg_ParseTuple(args, "K", &column)) return NULL;
    int v = plc_has_nulls(((Frame *)self)->handle, column);
    if (v < 0) return NULL;
    return PyBool_FromLong(v);
}

static PyObject *frame_fill(PyObject *self, PyObject *args) {
    unsigned long long column, dest, n, stride;
    int mode;
    if (!PyArg_ParseTuple(args, "KKKKi", &column, &dest, &n, &stride, &mode)) return NULL;
    if (plc_fill(((Frame *)self)->handle, column, dest, n, stride, mode)) return NULL;
    Py_RETURN_NONE;
}

/* As the signed number that the option of a `frame` node is. */
static PyObject *frame_handle(PyObject *self, void *Py_UNUSED(closure)) { return PyLong_FromLongLong((long long)((Frame *)self)->handle); }

static PyMethodDef frame_methods[] = {
    {"stream", frame_stream, METH_NOARGS, "An Arrow C stream capsule over the frame's memory."},
    {"schema", frame_schema, METH_NOARGS, "The frame's schema."},
    {"values", frame_values, METH_VARARGS, "values(column, from, n) -> a list, with dates, times and durations as whole numbers"},
    {"packed", frame_packed, METH_VARARGS, "packed(column) -> the values of a column that isn't text as bytes, and None or a byte for each row that is 1 where it is null"},
    {"has_nulls", frame_has_nulls, METH_VARARGS, "has_nulls(column) -> whether any block of the column has a validity bitmap"},
    {"fill", frame_fill, METH_VARARGS, "fill(column, buffer, mode) -> write the column into a writable buffer"},
    {0}};
static PyGetSetDef frame_getset[] = {{"handle", frame_handle, NULL, "Names the frame in a plan while this object is alive.", NULL}, {0}};
static PyType_Slot frame_slots[] = {
    {Py_tp_dealloc, frame_dealloc}, {Py_tp_methods, frame_methods}, {Py_tp_getset, frame_getset}, {Py_sq_length, frame_len}, {0, NULL}};
static PyType_Spec frame_spec = {
    "platelet._engine.Frame", sizeof(Frame), 0, Py_TPFLAGS_DEFAULT | Py_TPFLAGS_DISALLOW_INSTANTIATION, frame_slots};

/* --- Module --- */

static PyObject *scan(PyObject *Py_UNUSED(module), PyObject *args) {
    PyObject *arg;
    if (!PyArg_ParseTuple(args, "S", &arg)) return NULL;
    Bytes source = view(arg);
    Reply r = {0};
    int status;
    Py_BEGIN_ALLOW_THREADS
    status = pl_scan(BYTES(source), TO(&r));
    Py_END_ALLOW_THREADS
    return answer(status, &r);
}

static PyObject *check(PyObject *Py_UNUSED(module), PyObject *args) {
    PyObject *schema, *step;
    if (!PyArg_ParseTuple(args, "SS", &schema, &step)) return NULL;
    Reply r = {0};
    int status = pl_check(BYTES(view(schema)), BYTES(view(step)), TO(&r));
    return answer(status, &r);
}

/* A Frame for a handle, or the error that came instead of one. */
static PyObject *wrap(uint64_t handle, Reply *r) {
    if (!handle) return fail(r);
    Frame *f = PyObject_New(Frame, FrameType);
    if (!f) pl_frame_free(handle);
    else f->handle = handle;
    return (PyObject *)f;
}

static PyObject *text(int status, Reply *r) {
    PyObject *bytes = answer(status, r), *out = bytes ? PyUnicode_FromEncodedObject(bytes, "utf-8", "replace") : NULL;
    Py_XDECREF(bytes);
    return out;
}

static PyObject *explain(PyObject *Py_UNUSED(module), PyObject *args) {
    PyObject *plan;
    if (!PyArg_ParseTuple(args, "S", &plan)) return NULL;
    Reply r = {0};
    return text(pl_explain(BYTES(view(plan)), TO(&r)), &r);
}

static Call begin(void) {
    Call c = {.looked = now(), .caller = is_main_thread() ? me() : 0};
    c.thread = PyEval_SaveThread(); /* last, since asking who we are may need the GIL */
    return c;
}

/* Whether a query ran to its end. If not, an exception is set, and the reply is gone. */
static int ended(Call *c, Reply *r) {
    uint64_t self = TO(c);
    atomic_compare_exchange_strong(&gives_up, &self, 0);
    PyEval_RestoreThread(c->thread);
    if (!c->stop) return 1;
    free(r->data);
    if (!PyErr_Occurred()) /* what a signal handler raised */
        raise("MemoryLimitError", PyUnicode_FromFormat("%zu MB were in use when the query stopped, and the limit is %zu MB\n"
            "  this counts all frames that are alive%s; see set_memory_limit", c->in_use / 1000000, c->limit / 1000000, c->full ? ", and the disk has no room for more" : ""));
    return 0;
}

static PyObject *collect(PyObject *Py_UNUSED(module), PyObject *args) {
    PyObject *plan;
    if (!PyArg_ParseTuple(args, "S", &plan)) return NULL;
    Bytes b = view(plan);
    Reply r = {0};
    Call call = begin();
    uint64_t handle = pl_collect(BYTES(b), TO(&call), TO(&r));
    if (call.stop && handle) pl_frame_free(handle);
    if (!ended(&call, &r)) return NULL;
    if (handle && r.lost) {
        pl_frame_free(handle);
        return PyErr_NoMemory();
    }
    if (!handle || !r.data) return wrap(handle, &r);
    /* A plan that ends in rules also says how many rows broke which. */
    PyObject *frame = wrap(handle, &r), *counts = PyBytes_FromStringAndSize(r.data, (Py_ssize_t)r.len);
    PyObject *both = frame && counts ? PyTuple_Pack(2, frame, counts) : NULL;
    free(r.data);
    Py_XDECREF(frame);
    Py_XDECREF(counts);
    return both;
}

static PyObject *analyze(PyObject *Py_UNUSED(module), PyObject *args) {
    PyObject *plan;
    if (!PyArg_ParseTuple(args, "S", &plan)) return NULL;
    Bytes b = view(plan);
    Reply r = {0};
    Call call = begin();
    int status = pl_analyze(BYTES(b), TO(&call), TO(&r));
    return ended(&call, &r) ? text(status, &r) : NULL;
}

static PyObject *import(struct ArrowArrayStream stream) {
    Reply r = {0};
    uint64_t handle;
    Py_BEGIN_ALLOW_THREADS
    handle = pl_from_arrow(TO(&stream), TO(&r));
    Py_END_ALLOW_THREADS
    return wrap(handle, &r);
}

/* How many columns the capsule of a schema has. */
static PyObject *width(PyObject *Py_UNUSED(module), PyObject *capsule) {
    struct ArrowSchema *s = PyCapsule_GetPointer(capsule, "arrow_schema");
    if (!s) return NULL;
    if (!s->release) return PyErr_SetString(PyExc_ValueError, "this Arrow schema was used already"), NULL;
    return PyLong_FromLongLong(strcmp(s->format, "+s") ? -1 : (long long)s->n_children);
}

/* A stream of the one batch that `__arrow_c_array__` gives. */
static PyObject *from_batch(PyObject *Py_UNUSED(module), PyObject *args) {
    PyObject *type, *array;
    if (!PyArg_ParseTuple(args, "OO", &type, &array)) return NULL;
    struct ArrowSchema *s = PyCapsule_GetPointer(type, "arrow_schema");
    struct ArrowArray *a = s ? PyCapsule_GetPointer(array, "arrow_array") : NULL;
    if (!a) return NULL;
    if (!s->release || !a->release) return PyErr_SetString(PyExc_ValueError, "this Arrow array was used already"), NULL;
    struct ArrowArrayStream stream;
    if (plc_batch(s, a, &stream)) return PyErr_NoMemory();
    return import(stream);
}

static PyObject *from_arrow(PyObject *Py_UNUSED(module), PyObject *capsule) {
    struct ArrowArrayStream *from = PyCapsule_GetPointer(capsule, "arrow_array_stream");
    if (!from) return NULL;
    if (!from->release) {
        PyErr_SetString(PyExc_ValueError, "this Arrow stream was used already");
        return NULL;
    }
    struct ArrowArrayStream stream = *from;
    from->release = NULL;
    return import(stream);
}

static PyObject *from_lists(PyObject *Py_UNUSED(module), PyObject *args) {
    PyObject *schema, *columns;
    Py_ssize_t rows;
    struct ArrowArrayStream stream;
    if (!PyArg_ParseTuple(args, "SOn", &schema, &columns, &rows) || plc_lists(schema, columns, rows, &stream)) return NULL;
    return import(stream);
}

/* The limit for large buffers in bytes, or none. */
static PyObject *set_limit(PyObject *Py_UNUSED(module), PyObject *bytes) {
    size_t n = bytes == Py_None ? SIZE_MAX : PyLong_AsSize_t(bytes);
    if (PyErr_Occurred()) return NULL;
    int done;
    Py_BEGIN_ALLOW_THREADS
    done = plc_set_limit(n);
    Py_END_ALLOW_THREADS
    return PyBool_FromLong(done);
}

static PyObject *in_use(PyObject *Py_UNUSED(module), PyObject *Py_UNUSED(none)) { return PyLong_FromSize_t(plc_in_use()); }

/* Where the spill file is, or None for where temporary files are. */
static PyObject *set_folder(PyObject *Py_UNUSED(module), PyObject *path) {
    const char *at = path == Py_None ? NULL : PyBytes_AsString(path);
    if (PyErr_Occurred()) return NULL;
    if (!plc_set_folder(at)) return PyErr_NoMemory();
    Py_RETURN_NONE;
}
static PyObject *set_budget(PyObject *Py_UNUSED(module), PyObject *bytes) {
    size_t n = PyLong_AsSize_t(bytes);
    if (PyErr_Occurred()) return NULL;
    plc_set_budget(n);
    Py_RETURN_NONE;
}
static PyObject *spilled(PyObject *Py_UNUSED(module), PyObject *Py_UNUSED(none)) { return PyLong_FromUnsignedLongLong(plc_spilled()); }

static PyMethodDef methods[] = {
    {"scan", scan, METH_VARARGS, "scan(source) -> the schema of the file that a source node names"},
    {"check", check, METH_VARARGS, "check(schema, step) -> the schema after the step"},
    {"explain", explain, METH_VARARGS, "explain(plan) -> how it would run, as text"},
    {"analyze", analyze, METH_VARARGS, "analyze(plan) -> how it ran, as text"},
    {"collect", collect, METH_VARARGS, "collect(plan) -> Frame, or (Frame, counts) if the plan ends in rules"},
    {"from_arrow", from_arrow, METH_O, "from_arrow(capsule) -> Frame over the memory of an Arrow C stream"},
    {"from_batch", from_batch, METH_VARARGS, "from_batch(schema, array) -> Frame over the memory of an Arrow array of structs"},
    {"arrow_schema", arrow_schema, METH_O, "arrow_schema(schema) -> an Arrow C schema capsule"},
    {"width", width, METH_O, "width(capsule) -> the number of columns that an Arrow C schema has, or -1"},
    {"from_lists", from_lists, METH_VARARGS, "from_lists(schema, columns, rows) -> Frame of lists, or of bytes that hold a column's values"},
    {"set_limit", set_limit, METH_O, "set_limit(bytes or None) -> whether this build can have a limit for large buffers"},
    {"set_folder", set_folder, METH_O, "set_folder(path as bytes, or None) says where the spill file is"},
    {"set_budget", set_budget, METH_O, "set_budget(bytes) for tests: how much may be in use before anything goes to the spill file; 0 for the usual"},
    {"spilled", spilled, METH_NOARGS, "spilled() -> the bytes that went to the spill file since the last call"},
    {"in_use", in_use, METH_NOARGS, "in_use() -> the bytes of all large buffers that the engine and the glue hold"},
    {0}};

/* The seed of all hashes. Results don't depend on it; PLATELET_HASH_SEED fixes it for tests of that. */
static void draw_seed(void) {
    const char *fixed = getenv("PLATELET_HASH_SEED");
    if (fixed && *fixed) seed = strtoull(fixed, NULL, 10);
#ifdef _WIN32
    else if (BCryptGenRandom(NULL, (PUCHAR)&seed, sizeof seed, BCRYPT_USE_SYSTEM_PREFERRED_RNG)) seed = now() ^ TO(&seed) ^ ((uint64_t)GetCurrentProcessId() << 40);
#else
    else if (getentropy(&seed, sizeof seed)) seed = now() ^ TO(&seed) ^ ((uint64_t)getpid() << 40);
#endif
}

static int exec_module(PyObject *module) {
    if (!FrameType) draw_seed();
    if (!FrameType) FrameType = (PyTypeObject *)PyType_FromSpec(&frame_spec);
    if (!FrameType) return -1;
    return PyModule_AddType(module, FrameType);
}

/* --- The processor --- */

/* Blood compiles the engine for more than the oldest processor of its architecture, and on an older one the first such instruction would
 * end Python with "Illegal instruction". So the import asks first. Nothing that runs before has such an instruction: the C files are built
 * for the baseline, and the engine has no constructors. */
#if (defined(__linux__) && (defined(__x86_64__) || defined(__aarch64__))) || (defined(_WIN32) && defined(__x86_64__))
#define CHECKS_CPU
/* Adds `name` to the list if the processor lacks it. The names are those of /proc/cpuinfo. */
static void need(char *missing, int has, const char *name) {
    if (has) return;
    if (*missing) strcat(missing, ", ");
    strcat(missing, name);
}
#if defined(__x86_64__)
#include <cpuid.h>
#define NEEDS "an x86-64-v3 processor (Intel Haswell, AMD Excavator or newer)"
/* Rosetta, which runs x86-64 containers on a Mac, has AVX2 and BMI2 since macOS 15 but doesn't say so in CPUID. It says who it is in
 * the processor's name, and XCR0 says that it keeps the wide registers. */
static int is_rosetta(void) {
    unsigned a, b, c, d, name[4] = {0};
    if (!__get_cpuid(0x80000002, &a, &b, &c, &d)) return 0;
    name[0] = a, name[1] = b, name[2] = c;
    return !strncmp((const char *)name, "VirtualApple", 12);
}
/* All that x86-64-v3 adds to the baseline. */
static void find_missing(char *missing) {
    unsigned a = 0, b = 0, c1 = 0, b7 = 0, c81 = 0, d = 0, xcr0 = 0, high = 0;
    __get_cpuid(1, &a, &b, &c1, &d);
    __get_cpuid_count(7, 0, &a, &b7, &b, &d);
    __get_cpuid(0x80000001, &a, &b, &c81, &d);
    if (c1 >> 27 & 1) __asm__("xgetbv" : "=a"(xcr0), "=d"(high) : "c"(0)); /* does the system save the wide registers? */
    int hidden = (xcr0 & 6) == 6 && is_rosetta(); /* avx, avx2 and bmi2 are there, whatever CPUID says */
    need(missing, c1 & 1, "pni");
    need(missing, c1 >> 9 & 1, "ssse3");
    need(missing, c1 >> 13 & 1, "cx16");
    need(missing, c1 >> 19 & 1, "sse4_1");
    need(missing, c1 >> 20 & 1, "sse4_2");
    need(missing, c1 >> 23 & 1, "popcnt");
    need(missing, c81 & 1, "lahf_lm");
    need(missing, hidden || (c1 >> 28 & 1 && (xcr0 & 6) == 6), "avx");
    need(missing, hidden || (b7 >> 5 & 1), "avx2");
    need(missing, b7 >> 3 & 1, "bmi1");
    need(missing, hidden || (b7 >> 8 & 1), "bmi2");
    need(missing, c1 >> 12 & 1, "fma");
    need(missing, c1 >> 29 & 1, "f16c");
    need(missing, c81 >> 5 & 1, "abm");
    need(missing, c1 >> 22 & 1, "movbe");
    need(missing, c1 >> 27 & 1, "xsave");
}
#else
#include <sys/auxv.h>
#define NEEDS "an ARMv8.2 processor with dot product (Cortex-A55, Cortex-A75, Neoverse N1 or newer)"
static void find_missing(char *missing) {
    unsigned long has = getauxval(AT_HWCAP);
    need(missing, (has & HWCAP_ATOMICS) != 0, "atomics");
    need(missing, (has & HWCAP_ASIMDDP) != 0, "asimddp");
}
#endif
#endif

static PyModuleDef_Slot slots[] = {{Py_mod_exec, exec_module}, {0, NULL}};
static struct PyModuleDef module = {PyModuleDef_HEAD_INIT, .m_name = "_engine", .m_methods = methods, .m_slots = slots};
PyMODINIT_FUNC PyInit__engine(void) {
#ifdef CHECKS_CPU
    char missing[200] = "";
    find_missing(missing);
    if (*missing) {
        PyErr_Format(PyExc_ImportError, "platelet needs " NEEDS ". This one lacks: %s", missing);
        return NULL;
    }
#endif
    return PyModuleDef_Init(&module);
}
