/* The CPython side of the engine: bytes in, bytes or a Frame out. Stable ABI, one binary for 3.10 on. */
#define Py_LIMITED_API 0x030a0000
#include <Python.h>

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

/* Raises platelet._errors.<class>. */
static void raise(const char *class, PyObject *text) {
    PyObject *errors = text ? PyImport_ImportModule("platelet._errors") : NULL;
    PyObject *type = errors ? PyObject_GetAttrString(errors, class) : NULL;
    if (type) PyErr_SetObject(type, text);
    Py_XDECREF(type);
    Py_XDECREF(errors);
    Py_XDECREF(text);
}

/* Raises what a failed call left behind: `Class\nmessage`, or the trap that stopped it. Call it on the
 * thread that made the call, before any other call into the engine. */
static PyObject *fail(Reply *r) {
    int trap = blood_last_trap_code();
    if (r->data && !trap) {
        char *text = strchr(r->data, '\n');
        if (text) {
            *text++ = 0;
            raise(r->data, PyUnicode_DecodeUTF8(text, (Py_ssize_t)(r->data + r->len - text), "replace"));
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

static PyObject *frame_stream(PyObject *self, PyObject *Py_UNUSED(none)) {
    struct ArrowArrayStream *s = calloc(1, sizeof *s);
    if (!s) return PyErr_NoMemory();
    if (plc_stream(((Frame *)self)->handle, s)) {
        free(s);
        raise("EngineError", PyUnicode_FromString("too many frames and exported batches are alive (65,535 at most)"));
        return NULL;
    }
    PyObject *capsule = PyCapsule_New(s, "arrow_array_stream", end_stream);
    if (!capsule) {
        s->release(s);
        free(s);
    }
    return capsule;
}

static PyMethodDef frame_methods[] = {{"stream", frame_stream, METH_NOARGS, "An Arrow C stream capsule over the frame's memory."}, {0}};
static PyType_Slot frame_slots[] = {
    {Py_tp_dealloc, frame_dealloc}, {Py_tp_methods, frame_methods}, {Py_sq_length, frame_len}, {0, NULL}};
static PyType_Spec frame_spec = {
    "platelet._engine.Frame", sizeof(Frame), 0, Py_TPFLAGS_DEFAULT | Py_TPFLAGS_DISALLOW_INSTANTIATION, frame_slots};

/* --- Module --- */

static PyObject *scan(PyObject *Py_UNUSED(module), PyObject *args) {
    PyObject *arg;
    if (!PyArg_ParseTuple(args, "S", &arg)) return NULL;
    Bytes path = view(arg);
    Reply r = {0};
    int status;
    Py_BEGIN_ALLOW_THREADS
    status = pl_scan(BYTES(path), TO(&r));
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

static PyObject *collect(PyObject *Py_UNUSED(module), PyObject *args) {
    PyObject *arg;
    if (!PyArg_ParseTuple(args, "S", &arg)) return NULL;
    Bytes plan = view(arg);
    Reply r = {0};
    uint64_t handle;
    Py_BEGIN_ALLOW_THREADS
    handle = pl_collect(BYTES(plan), TO(&r));
    Py_END_ALLOW_THREADS
    if (!handle) return fail(&r);
    Frame *f = PyObject_New(Frame, FrameType);
    if (!f) pl_frame_free(handle);
    else f->handle = handle;
    return (PyObject *)f;
}

static PyMethodDef methods[] = {
    {"scan", scan, METH_VARARGS, "scan(path) -> the schema of a Parquet file"},
    {"check", check, METH_VARARGS, "check(schema, step) -> the schema after the step"},
    {"collect", collect, METH_VARARGS, "collect(plan) -> Frame"},
    {0}};

static int exec_module(PyObject *module) {
    if (!FrameType) FrameType = (PyTypeObject *)PyType_FromSpec(&frame_spec);
    if (!FrameType) return -1;
    return PyModule_AddType(module, FrameType);
}

static PyModuleDef_Slot slots[] = {{Py_mod_exec, exec_module}, {0, NULL}};
static struct PyModuleDef module = {PyModuleDef_HEAD_INIT, .m_name = "_engine", .m_methods = methods, .m_slots = slots};
PyMODINIT_FUNC PyInit__engine(void) { return PyModuleDef_Init(&module); }
