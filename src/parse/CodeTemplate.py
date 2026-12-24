class CodeTemplate:
    """Manages C code templates with hybrid objective support."""

    @staticmethod
    def get_template():
        return """#include <Python.h>
    #include "stagesat.h"
    #include <math.h>
    #include <fenv.h>

    %(matrix_functions)s

    static inline double stagesat_pow_int(double v, int p) {
      if (p == 1) return v;
      if (p == 2) return v * v;
      if (p == 3) return v * v * v;
      double res = 1.0;
      double base = v;
      int e = p;
      while (e > 0) {
        if (e & 1) res *= base;
        base *= base;
        e >>= 1;
      }
      return res;
    }

    static double R_c(const double* __stagesat_x) {
      %(array_loads)s
      %(x_body)s
      %(rm_restore)s

      %(objective_computation)s
      return %(x_expr)s;
    }

    static PyObject* R(PyObject* self, PyObject *args){
      %(var_declarations)s
      if (!PyArg_ParseTuple(args,"%(parse_formats)s", %(var_refs)s))
        return NULL;
      double __stagesat_arr[%(x_dim)s];
      %(pack_array)s
      return PyFloat_FromDouble(R_c(__stagesat_arr));
    }

    static PyObject* R_buf(PyObject* self, PyObject* arg) {
      Py_buffer view;
      if (PyObject_GetBuffer(arg, &view, PyBUF_CONTIG_RO) < 0)
        return NULL;
      if (view.len < (Py_ssize_t)(%(x_dim)s * sizeof(double))) {
        PyBuffer_Release(&view);
        PyErr_SetString(PyExc_ValueError, "Input buffer too small");
        return NULL;
      }
      double res = R_c((const double*)view.buf);
      PyBuffer_Release(&view);
      return PyFloat_FromDouble(res);
    }

    static PyObject* R_pow_buf(PyObject* self, PyObject* args) {
      PyObject* arr;
      int p;
      if (!PyArg_ParseTuple(args, "Oi", &arr, &p))
        return NULL;
      Py_buffer view;
      if (PyObject_GetBuffer(arr, &view, PyBUF_CONTIG_RO) < 0)
        return NULL;
      if (view.len < (Py_ssize_t)(%(x_dim)s * sizeof(double))) {
        PyBuffer_Release(&view);
        PyErr_SetString(PyExc_ValueError, "Input buffer too small");
        return NULL;
      }
      const double* raw = (const double*)view.buf;
      double res;
      if (p == 1) {
        res = R_c(raw);
      } else {
        double tmp[%(x_dim)s];
        for (int k = 0; k < %(x_dim)s; ++k) {
          tmp[k] = stagesat_pow_int(raw[k], p);
        }
        res = R_c(tmp);
      }
      PyBuffer_Release(&view);
      return PyFloat_FromDouble(res);
    }

    static inline double r_DEQ(double x, double y) { return (!isfinite(x) || !isfinite(y)) ? 1e30 : (x - y); }
    static inline double r_DLE(double x, double y) { return (!isfinite(x) || !isfinite(y)) ? 1e30 : (x <= y ? 0.0 : (x - y)); }
    static inline double r_DLT(double x, double y) { return (!isfinite(x) || !isfinite(y)) ? 1e30 : (x < y ? 0.0 : (x - y) + 1.0); }
    static inline double r_DGE(double x, double y) { return r_DLE(y, x); }
    static inline double r_DGT(double x, double y) { return r_DLT(y, x); }
    static inline double r_DNLE(double x, double y) { return !(x <= y) ? 0.0 : ((!isfinite(x) || !isfinite(y)) ? 1e30 : (y - x) + 1.0); }
    static inline double r_DNLT(double x, double y) { return !(x < y) ? 0.0 : ((!isfinite(x) || !isfinite(y)) ? 1e30 : (y - x)); }
    static inline double r_DNGE(double x, double y) { return r_DNLE(y, x); }
    static inline double r_DNGT(double x, double y) { return r_DNLT(y, x); }
    static inline double r_DNE(double x, double y) { return (!isfinite(x) || !isfinite(y)) ? 1e30 : ((x == y) ? 1.0 : 0.0); }
    static inline double r_BAND(double x, double y) { return hypot(x, y); }
    static inline double r_BOR(double x, double y) { return (x == 0.0 || y == 0.0) ? 0.0 : x * y; }
    static inline double r_DIS_NORMAL(double x)    { return fpclassify(x) == FP_NORMAL ? 0.0 : 1.0; }
    static inline double r_DNIS_NORMAL(double x)   { return fpclassify(x) == FP_NORMAL ? 1.0 : 0.0; }
    static inline double r_DIS_SUBNORMAL(double x) { return fpclassify(x) == FP_SUBNORMAL ? 0.0 : 1.0; }
    static inline double r_DNIS_SUBNORMAL(double x){ return fpclassify(x) == FP_SUBNORMAL ? 1.0 : 0.0; }
    static inline double r_DIS_ZERO(double x)      { return fpclassify(x) == FP_ZERO ? 0.0 : (isfinite(x) ? fmin(fabs(x), 1e50) : 1.0); }
    static inline double r_DNIS_ZERO(double x)     { return fpclassify(x) == FP_ZERO ? 1.0 : 0.0; }
    static inline double r_DIS_INF(double x)       { return isinf(x) ? 0.0 : (isnan(x) ? 1.0 : fmax(1025.0 - log2(fmax(fabs(x), 1e-323)), 1.0)); }
    static inline double r_DNIS_INF(double x)      { return isinf(x) ? 1.0 : 0.0; }
    static inline double r_DIS_NAN(double x)       { return isnan(x) ? 0.0 : 1.0; }
    static inline double r_DNIS_NAN(double x)      { return isnan(x) ? 1.0 : 0.0; }
    static inline double r_DIS_POS(double x)       { return (!isnan(x) && !signbit(x)) ? 0.0 : (isfinite(x) ? fmin(fabs(x), 1e50) + 1.0 : 1.0); }
    static inline double r_DNIS_POS(double x)      { return (!isnan(x) && !signbit(x)) ? (isfinite(x) ? fmin(fabs(x), 1e50) + 1.0 : 1.0) : 0.0; }
    static inline double r_DIS_NEG(double x)       { return (!isnan(x) && signbit(x)) ? 0.0 : (isfinite(x) ? fmin(fabs(x), 1e50) + 1.0 : 1.0); }
    static inline double r_DNIS_NEG(double x)      { return (!isnan(x) && signbit(x)) ? (isfinite(x) ? fmin(fabs(x), 1e50) + 1.0 : 1.0) : 0.0; }

    static void eval_res_relax(const double* __stagesat_x, double* __stagesat_out) {
      %(relax_array_loads)s
      %(relax_body)s
      %(relax_stores)s
      %(relax_rm_restore)s
    }

    static PyObject* R_vec(PyObject* self, PyObject* args) {
      PyObject *x_obj, *out_obj;
      if (!PyArg_ParseTuple(args, "OO", &x_obj, &out_obj))
        return NULL;
      Py_buffer xv, ov;
      if (PyObject_GetBuffer(x_obj, &xv, PyBUF_CONTIG_RO) < 0)
        return NULL;
      if (PyObject_GetBuffer(out_obj, &ov, PyBUF_WRITABLE) < 0) {
        PyBuffer_Release(&xv);
        return NULL;
      }
      if (xv.len < (Py_ssize_t)(%(x_dim)s * sizeof(double)) || ov.len < (Py_ssize_t)(%(n_res)s * sizeof(double))) {
        PyBuffer_Release(&xv);
        PyBuffer_Release(&ov);
        PyErr_SetString(PyExc_ValueError, "Buffer too small");
        return NULL;
      }
      eval_res_relax((const double*)xv.buf, (double*)ov.buf);
      PyBuffer_Release(&xv);
      PyBuffer_Release(&ov);
      Py_RETURN_NONE;
    }

    static PyMethodDef methods[] = {
      {"R", R, METH_VARARGS, NULL},
      {"R_buf", R_buf, METH_O, NULL},
      {"R_pow_buf", R_pow_buf, METH_VARARGS, NULL},
      {"R_vec", R_vec, METH_VARARGS, NULL},
      {NULL, NULL, 0, NULL}
    };

    static struct PyModuleDef moduledef = {
      PyModuleDef_HEAD_INIT,
      #ifdef MODULE_NAME
        MODULE_NAME,
      #else
        "foo",
      #endif
      NULL,
      -1,
      methods,
      NULL,
      NULL,
      NULL,
      NULL,
    };

    PyMODINIT_FUNC
    PyInit_foo(void)
    {
      PyObject* module = PyModule_Create(&moduledef);
      if (module == NULL)
        return NULL;

      PyModule_AddIntConstant(module, "dim", %(x_dim)s);
      PyModule_AddObject(module, "R_c_capsule", PyCapsule_New((void*)R_c, "R_c", NULL));
      PyModule_AddIntConstant(module, "n_res", %(n_res)s);
      PyModule_AddObject(module, "R_vec_c_capsule", PyCapsule_New((void*)eval_res_relax, "R_vec_c", NULL));
      return module;
    }

    """

    @staticmethod
    def get_template_ulp():
        """Return the C code template for Python C extension module."""
        return """#include <Python.h>
    #include "stagesat.h"
    #include <math.h>
    #include <fenv.h>

    %(ulp_projection)s
    %(ulp_f32_projection)s

    static inline double stagesat_pow_int(double v, int p) {
      if (p == 1) return v;
      if (p == 2) return v * v;
      if (p == 3) return v * v * v;
      double res = 1.0;
      double base = v;
      int e = p;
      while (e > 0) {
        if (e & 1) res *= base;
        base *= base;
        e >>= 1;
      }
      return res;
    }

    static double R_c_impl(const double* __stagesat_x, int __stagesat_exact, double* __stagesat_next) {
      %(array_loads)s
      %(x_body)s
      %(rm_restore)s
      if (__stagesat_next) {
        %(assignments)s
        return 0.0;
      }
      if (__stagesat_exact) {
        return %(exact_expr)s;
      }

      %(objective_computation)s
      return %(x_expr)s;
    }

    static double R_c(const double* __stagesat_x) {
      return R_c_impl(__stagesat_x, 0, NULL);
    }

    static double R_exact_c(const double* __stagesat_x) {
      return R_c_impl(__stagesat_x, 1, NULL);
    }

    static void project_c(const double* x, double* next) {
      R_c_impl(x, 0, next);
    }

    static PyObject* R(PyObject* self, PyObject *args){
      %(var_declarations)s
      if (!PyArg_ParseTuple(args,"%(parse_formats)s", %(var_refs)s))
        return NULL;
      double __stagesat_arr[%(x_dim)s];
      %(pack_array)s
      return PyFloat_FromDouble(R_c(__stagesat_arr));
    }

    static PyObject* R_buf(PyObject* self, PyObject* arg) {
      Py_buffer view;
      if (PyObject_GetBuffer(arg, &view, PyBUF_CONTIG_RO) < 0)
        return NULL;
      if (view.len < (Py_ssize_t)(%(x_dim)s * sizeof(double))) {
        PyBuffer_Release(&view);
        PyErr_SetString(PyExc_ValueError, "Input buffer too small");
        return NULL;
      }
      double res = R_c((const double*)view.buf);
      PyBuffer_Release(&view);
      return PyFloat_FromDouble(res);
    }

    static PyObject* R_pow_buf(PyObject* self, PyObject* args) {
      PyObject* arr;
      int p;
      if (!PyArg_ParseTuple(args, "Oi", &arr, &p))
        return NULL;
      Py_buffer view;
      if (PyObject_GetBuffer(arr, &view, PyBUF_CONTIG_RO) < 0)
        return NULL;
      if (view.len < (Py_ssize_t)(%(x_dim)s * sizeof(double))) {
        PyBuffer_Release(&view);
        PyErr_SetString(PyExc_ValueError, "Input buffer too small");
        return NULL;
      }
      const double* raw = (const double*)view.buf;
      double res;
      if (p == 1) {
        res = R_c(raw);
      } else {
        double tmp[%(x_dim)s];
        for (int k = 0; k < %(x_dim)s; ++k) {
          tmp[k] = stagesat_pow_int(raw[k], p);
        }
        res = R_c(tmp);
      }
      PyBuffer_Release(&view);
      return PyFloat_FromDouble(res);
    }

    static PyMethodDef methods[] = {
      {"R", R, METH_VARARGS, NULL},
      {"R_buf", R_buf, METH_O, NULL},
      {"R_pow_buf", R_pow_buf, METH_VARARGS, NULL},
      {NULL, NULL, 0, NULL}
    };

    static struct PyModuleDef moduledef = {
      PyModuleDef_HEAD_INIT,
      #ifdef MODULE_NAME
        MODULE_NAME,
      #else
        "foo",
      #endif
      NULL,            /* m_doc */
      -1,              /* m_size */
      methods,         /* m_methods */
      NULL,            /* m_reload */
      NULL,            /* m_traverse */
      NULL,            /* m_clear */
      NULL,            /* m_free */
    };

    PyMODINIT_FUNC
    PyInit_foo(void)
    {
      PyObject* module = PyModule_Create(&moduledef);
      if (module == NULL)
        return NULL;

      PyModule_AddIntConstant(module, "dim", %(x_dim)s);
      PyModule_AddIntConstant(module, "has_linear_proj", %(has_linear_proj)s);
      PyModule_AddObject(module, "anchors", Py_BuildValue("{%(anchor_format)s}"%(anchor_args)s));
      PyModule_AddObject(module, "R_c_capsule", PyCapsule_New((void*)R_c, "R_c", NULL));
      PyModule_AddObject(module, "R_exact_c_capsule", PyCapsule_New((void*)R_exact_c, "R_c", NULL));
      PyModule_AddObject(module, "project_c_capsule", PyCapsule_New((void*)project_c, "project_c", NULL));
      PyModule_AddObject(module, "defined", Py_BuildValue("(%(index_format)s)"%(index_args)s));
      return module;
    }
    """

    @staticmethod
    def get_empty_template(const_val=0.0):
        val = f"{float(const_val):.1f}"
        template = """#include <Python.h>
    #include "stagesat.h"
    #include <math.h>
    #include <fenv.h>

    static double R_c(const double* __stagesat_x) {
      return %(const_val)s;
    }

    static void eval_res_relax(const double* __stagesat_x, double* __stagesat_out) {
    }

    static PyObject* R(PyObject* self, PyObject *args){
      return PyFloat_FromDouble(%(const_val)s);
    }

    static PyObject* R_buf(PyObject* self, PyObject* arg) {
      return PyFloat_FromDouble(%(const_val)s);
    }

    static PyObject* R_pow_buf(PyObject* self, PyObject* args) {
      return PyFloat_FromDouble(%(const_val)s);
    }

    static PyMethodDef methods[] = {
      {"R", R, METH_VARARGS, NULL},
      {"R_buf", R_buf, METH_O, NULL},
      {"R_pow_buf", R_pow_buf, METH_VARARGS, NULL},
      {NULL, NULL, 0, NULL}
    };

    static struct PyModuleDef moduledef = {
      PyModuleDef_HEAD_INIT,
      #ifdef MODULE_NAME
        MODULE_NAME,
      #else
        "foo",
      #endif
      NULL,            /* m_doc */
      -1,              /* m_size */
      methods,         /* m_methods */
      NULL,            /* m_reload */
      NULL,            /* m_traverse */
      NULL,            /* m_clear */
      NULL,            /* m_free */
    };

    PyMODINIT_FUNC
    PyInit_foo(void)
    {
      PyObject* module = PyModule_Create(&moduledef);
      if (module == NULL)
        return NULL;

      PyModule_AddIntConstant(module, "dim", 0);
      PyModule_AddIntConstant(module, "n_res", 0);
      PyModule_AddIntConstant(module, "has_linear_proj", 0);
      PyModule_AddObject(module, "anchors", Py_BuildValue("{}"));
      PyModule_AddObject(module, "R_c_capsule", PyCapsule_New((void*)R_c, "R_c", NULL));
      PyModule_AddObject(module, "R_exact_c_capsule", PyCapsule_New((void*)R_c, "R_c", NULL));
      PyModule_AddObject(module, "R_vec_c_capsule", PyCapsule_New((void*)eval_res_relax, "R_vec_c", NULL));
      return module;
    }
    """ % {"const_val": val}
        return template