import os
import sys
import time
import struct
import importlib
import warnings
import random
import numpy as np
cimport numpy as cnp
import scipy.optimize as op
import scipy.linalg as la
import multiprocessing as mp
import importlib.util
cimport cython
from libc.stdint cimport uint64_t, uint32_t, int64_t, int32_t, uint8_t
from libc.string cimport memcpy
from libc.stdlib cimport malloc, free
from libc.math cimport fabs, exp
from cpython.pycapsule cimport PyCapsule_GetPointer

cdef extern from "<math.h>":
    long long llround(double x) noexcept nogil
    bint isfinite(double x) noexcept nogil

# Type definitions
ctypedef cnp.float64_t DTYPE_t
ctypedef cnp.float32_t DTYPE32_t
ctypedef double (*R_c_fn)(const double*) noexcept nogil
ctypedef void (*R_vec_c_fn)(const double*, double*) noexcept nogil

warnings.filterwarnings('ignore', category=RuntimeWarning)

sys.path.insert(0, os.path.join(os.getcwd(), "build/R_ulp"))
import foo_ulp
importlib.reload(foo_ulp)
sys.path.insert(0, os.path.join(os.getcwd(), "build/R_square"))
import foo_square
importlib.reload(foo_square)


class _ZeroFound(Exception):
    """Raised immediately when an exact satisfying assignment (R_ulp == 0) is found."""
    def __init__(self, x):
        self.x = x


class _StopRequested(Exception):
    """Raised when another worker has already found a solution."""
    pass


class BasinHoppingCallback:
    """Callback class for basin hopping optimization."""
    def __init__(self, stop_event, double threshold=-1.0):
        self.stop_event = stop_event
        self.threshold = threshold

    def __call__(self, x, f, accepted):
        if self.stop_event.is_set():
            return True  # Stop the optimization
        if f == 0:
            return True  # Exact solution found
        if self.threshold > 0.0 and f < self.threshold:
            return True  # Promising continuous basin reached
        return False


def tr_help(cnp.ndarray X):
    if X.ndim == 0:
        return np.array([X], dtype=np.float64)
    else:
        return X


def noop_min(fun, x0, args, **options):
    return op.OptimizeResult(x=x0, fun=fun(x0), success=True, nfev=1)


cpdef cnp.ndarray scale(cnp.ndarray X, int i):
    return X ** (i + 1)


def R_quick(cnp.ndarray X, int i, f):
    return f(*scale(X, i))


def mcmc_bis(int i):
    print("*******value of i = ", i)


cdef inline double _pow_int(double v, int p) noexcept nogil:
    if p == 1:
        return v
    if p == 2:
        return v * v
    if p == 3:
        return v * v * v
    cdef double res = 1.0
    cdef double base = v
    cdef int e = p
    while e > 0:
        if e & 1:
            res *= base
        base *= base
        e >>= 1
    return res


cdef R_c_fn _get_R_c_fn(module):
    cap = getattr(module, "R_c_capsule", None)
    if cap is None:
        return NULL
    return <R_c_fn>PyCapsule_GetPointer(cap, "R_c")


cdef R_vec_c_fn _get_R_vec_c_fn(module):
    cap = getattr(module, "R_vec_c_capsule", None)
    if cap is None:
        return NULL
    return <R_vec_c_fn>PyCapsule_GetPointer(cap, "R_vec_c")


@cython.boundscheck(False)
@cython.wraparound(False)
cdef inline double _eval_c_arr(R_c_fn fn, cnp.ndarray X, int dim):
    cdef cnp.ndarray[cnp.float64_t, ndim=1] arr
    if isinstance(X, np.ndarray) and X.ndim == 1 and X.dtype == np.float64 and X.flags.c_contiguous:
        arr = X
    else:
        arr = np.ascontiguousarray(X, dtype=np.float64).ravel()
    cdef const double* ptr = <const double*>arr.data
    cdef double val
    with nogil:
        val = fn(ptr)
    return val


@cython.boundscheck(False)
@cython.wraparound(False)
cdef inline double nth_fp(long long n, double x) noexcept nogil:
    """
    Get the nth floating point number from x.
    """
    cdef uint64_t bits, sign_bit
    cdef int64_t m
    cdef double result
    if x < 0:
        return -nth_fp(-n, -x)
    memcpy(&bits, &x, sizeof(double))
    m = <int64_t> bits + n
    if m < 0:
        sign_bit = 0x8000000000000000ULL
        m = -m
    else:
        sign_bit = 0
    if m >= 0x7ff0000000000000LL:
        m = 0x7ff0000000000000LL
    bits = <uint64_t> m | sign_bit
    memcpy(&result, &bits, sizeof(double))
    return result


@cython.boundscheck(False)
@cython.wraparound(False)
cdef inline float nth_fp32(long n, float x) noexcept nogil:
    """
    Get the nth floating point number from x.
    """
    cdef uint32_t bits, sign_bit
    cdef int32_t m
    cdef float result
    if x < 0:
        return -nth_fp32(-n, -x)
    memcpy(&bits, &x, sizeof(float))
    m = <int32_t> bits + n
    if m < 0:
        sign_bit = 0x80000000U
        m = -m
    else:
        sign_bit = 0
    if m >= 0x7f800000:
        m = 0x7f800000
    bits = <uint32_t> m | sign_bit
    memcpy(&result, &bits, sizeof(float))
    return result


@cython.boundscheck(False)
@cython.wraparound(False)
@cython.cdivision(True)
cpdef cnp.ndarray transform_fp_separated(
        cnp.ndarray[cnp.float64_t, ndim=1] N,
        cnp.ndarray[cnp.float64_t, ndim=1] sp3,
        cnp.ndarray[cnp.int64_t, ndim=1] f32_positions,
        cnp.ndarray[cnp.int64_t, ndim=1] f64_positions):
    cdef Py_ssize_t i, idx
    cdef Py_ssize_t size = N.shape[0]
    cdef Py_ssize_t n_f32 = f32_positions.shape[0]
    cdef Py_ssize_t n_f64 = f64_positions.shape[0]
    cdef cnp.ndarray[cnp.float64_t, ndim=1] result = np.empty(size, dtype=np.float64)
    cdef long long n_val_i64
    cdef long n_val_i32
    for i in range(n_f32):
        idx = f32_positions[i]
        n_val_i32 = <long> llround(N[idx])
        result[idx] = nth_fp32(n_val_i32, <float> sp3[idx])
    for i in range(n_f64):
        idx = f64_positions[i]
        n_val_i64 = llround(N[idx])
        result[idx] = nth_fp(n_val_i64, sp3[idx])
    return result


cdef class _ScaledObj:
    """Zero-allocation C-pointer objective wrapper for Stage 1 / Stage 2."""
    cdef R_c_fn fn
    cdef R_c_fn ulp_fn
    cdef int dim
    cdef int power
    cdef double* buf
    cdef object stop_event
    cdef int check_counter
    cdef bint verify_ulp_on_zero

    def __cinit__(self, int dim, int power, stop_event, bint verify_ulp_on_zero=True):
        self.fn = NULL
        self.ulp_fn = NULL
        self.dim = dim
        self.power = power
        self.stop_event = stop_event
        self.check_counter = 0
        self.verify_ulp_on_zero = verify_ulp_on_zero
        self.buf = <double*>malloc((dim if dim > 0 else 1) * sizeof(double))
        if self.buf == NULL:
            raise MemoryError()

    def __dealloc__(self):
        if self.buf != NULL:
            free(self.buf)
            self.buf = NULL

    cdef void set_fns(self, R_c_fn fn, R_c_fn ulp_fn):
        self.fn = fn
        self.ulp_fn = ulp_fn

    @cython.boundscheck(False)
    @cython.wraparound(False)
    def __call__(self, X):
        cdef cnp.ndarray[cnp.float64_t, ndim=1] arr
        cdef const double* x_ptr
        cdef const double* eval_ptr
        cdef int k
        cdef int dim = self.dim
        cdef int power = self.power
        cdef double val, uval
        cdef cnp.ndarray[cnp.float64_t, ndim=1] sol

        self.check_counter += 1
        if (self.check_counter & 2047) == 0:
            if self.stop_event is not None and self.stop_event.is_set():
                raise _StopRequested()

        if isinstance(X, np.ndarray) and X.ndim == 1 and X.dtype == np.float64 and X.flags.c_contiguous:
            arr = X
        else:
            arr = np.ascontiguousarray(X, dtype=np.float64).ravel()
        x_ptr = <const double*>arr.data

        with nogil:
            if power == 1:
                eval_ptr = x_ptr
            else:
                for k in range(dim):
                    self.buf[k] = _pow_int(x_ptr[k], power)
                eval_ptr = self.buf
            val = self.fn(eval_ptr)
            if val == 0.0 and self.verify_ulp_on_zero and self.ulp_fn != NULL:
                uval = self.ulp_fn(eval_ptr)
            else:
                uval = val

        if val == 0.0 and uval == 0.0:
            sol = np.empty(dim, dtype=np.float64)
            memcpy(sol.data, eval_ptr, dim * sizeof(double))
            raise _ZeroFound(sol)
        return val


cdef class _UlpNearObj:
    """Zero-allocation C-pointer ULP-neighborhood objective wrapper for Stage 3."""
    cdef R_c_fn ulp_fn
    cdef int dim
    cdef double* buf
    cdef cnp.ndarray sp3_arr
    cdef cnp.ndarray f32_arr
    cdef cnp.ndarray f64_arr
    cdef const double* sp3_ptr
    cdef const int64_t* f32_ptr
    cdef const int64_t* f64_ptr
    cdef Py_ssize_t n_f32
    cdef Py_ssize_t n_f64
    cdef object stop_event
    cdef int check_counter

    def __cinit__(self, int dim, cnp.ndarray sp3, cnp.ndarray f32_pos, cnp.ndarray f64_pos, stop_event):
        self.ulp_fn = NULL
        self.dim = dim
        self.stop_event = stop_event
        self.check_counter = 0
        self.sp3_arr = np.ascontiguousarray(sp3, dtype=np.float64).ravel()
        self.f32_arr = np.ascontiguousarray(f32_pos, dtype=np.int64).ravel()
        self.f64_arr = np.ascontiguousarray(f64_pos, dtype=np.int64).ravel()
        self.sp3_ptr = <const double*>self.sp3_arr.data
        self.f32_ptr = <const int64_t*>self.f32_arr.data
        self.f64_ptr = <const int64_t*>self.f64_arr.data
        self.n_f32 = self.f32_arr.shape[0]
        self.n_f64 = self.f64_arr.shape[0]
        self.buf = <double*>malloc((dim if dim > 0 else 1) * sizeof(double))
        if self.buf == NULL:
            raise MemoryError()

    def __dealloc__(self):
        if self.buf != NULL:
            free(self.buf)
            self.buf = NULL

    cdef void set_fn(self, R_c_fn ulp_fn):
        self.ulp_fn = ulp_fn

    @cython.boundscheck(False)
    @cython.wraparound(False)
    def __call__(self, N):
        cdef cnp.ndarray[cnp.float64_t, ndim=1] arr
        cdef const double* n_ptr
        cdef Py_ssize_t k, idx
        cdef long n32
        cdef long long n64
        cdef double val
        cdef cnp.ndarray[cnp.float64_t, ndim=1] sol

        self.check_counter += 1
        if (self.check_counter & 2047) == 0:
            if self.stop_event is not None and self.stop_event.is_set():
                raise _StopRequested()

        if isinstance(N, np.ndarray) and N.ndim == 1 and N.dtype == np.float64 and N.flags.c_contiguous:
            arr = N
        else:
            arr = np.ascontiguousarray(N, dtype=np.float64).ravel()
        n_ptr = <const double*>arr.data

        with nogil:
            for k in range(self.n_f32):
                idx = self.f32_ptr[k]
                n32 = <long> llround(n_ptr[idx])
                self.buf[idx] = nth_fp32(n32, <float> self.sp3_ptr[idx])
            for k in range(self.n_f64):
                idx = self.f64_ptr[k]
                n64 = llround(n_ptr[idx])
                self.buf[idx] = nth_fp(n64, self.sp3_ptr[idx])
            val = self.ulp_fn(self.buf)

        if val == 0.0:
            sol = np.empty(self.dim, dtype=np.float64)
            memcpy(sol.data, self.buf, self.dim * sizeof(double))
            raise _ZeroFound(sol)
        return val


@cython.boundscheck(False)
@cython.wraparound(False)
cdef void _z_to_x_c(
        const double* x0,
        const uint8_t* nz,
        const double* z,
        double* x_out,
        int dim) noexcept nogil:
    cdef int k
    cdef double z_c
    for k in range(dim):
        if nz[k]:
            z_c = z[k]
            if z_c > 30.0:
                z_c = 30.0
            elif z_c < -30.0:
                z_c = -30.0
            x_out[k] = x0[k] * exp(z_c)
        else:
            x_out[k] = x0[k] + z[k]


@cython.boundscheck(False)
@cython.wraparound(False)
@cython.cdivision(True)
cdef void _eval_jac_log_c(
        R_vec_c_fn fn,
        const double* x0,
        const uint8_t* nz,
        const double* z,
        const double* r0,
        double* x_buf,
        double* r_pert,
        double* J_out,
        int dim,
        int m,
        double eps) noexcept nogil:
    cdef int j, k
    cdef double z_j, old_xj, val
    cdef double inv_eps = 1.0 / eps

    _z_to_x_c(x0, nz, z, x_buf, dim)
    for j in range(dim):
        old_xj = x_buf[j]
        if nz[j]:
            z_j = z[j] + eps
            if z_j > 30.0:
                z_j = 30.0
            elif z_j < -30.0:
                z_j = -30.0
            x_buf[j] = x0[j] * exp(z_j)
        else:
            x_buf[j] = x0[j] + z[j] + eps
        fn(x_buf, r_pert)
        for k in range(m):
            val = (r_pert[k] - r0[k]) * inv_eps
            J_out[k * dim + j] = val if isfinite(val) else 0.0
        x_buf[j] = old_xj


cdef cnp.ndarray _log_space_gauss_newton(
        cnp.ndarray xs0_in,
        R_vec_c_fn r_vec_fn,
        R_c_fn ulp_fn,
        int dim,
        int m,
        stop_event,
        int max_iters=150):
    """
    Stage 1.5 coupled-valley refinement via row-equilibrated SVD
    Levenberg-Marquardt with chord-Newton reuse in multiplicative (log) space.
    """
    cdef cnp.ndarray[cnp.float64_t, ndim=1] xs0 = np.ascontiguousarray(xs0_in, dtype=np.float64).ravel()
    cdef cnp.ndarray[cnp.uint8_t, ndim=1] nz = (np.abs(xs0) > 1e-30).astype(np.uint8)
    cdef cnp.ndarray[cnp.float64_t, ndim=1] z = np.zeros(dim, dtype=np.float64)
    cdef cnp.ndarray[cnp.float64_t, ndim=1] z_cur = np.empty(dim, dtype=np.float64)
    cdef cnp.ndarray[cnp.float64_t, ndim=1] z_try = np.empty(dim, dtype=np.float64)
    cdef cnp.ndarray[cnp.float64_t, ndim=1] x_cur = np.empty(dim, dtype=np.float64)
    cdef cnp.ndarray[cnp.float64_t, ndim=1] r = np.empty(m, dtype=np.float64)
    cdef cnp.ndarray[cnp.float64_t, ndim=1] r_new = np.empty(m, dtype=np.float64)
    cdef cnp.ndarray[cnp.float64_t, ndim=1] r_try = np.empty(m, dtype=np.float64)
    cdef cnp.ndarray[cnp.float64_t, ndim=1] r_pert = np.empty(m, dtype=np.float64)
    cdef cnp.ndarray[cnp.float64_t, ndim=2] J = np.empty((m, dim), dtype=np.float64)

    cdef const double* x0_ptr = <const double*>xs0.data
    cdef const uint8_t* nz_ptr = <const uint8_t*>nz.data
    cdef double* x_ptr = <double*>x_cur.data
    cdef double* r_ptr = <double*>r.data
    cdef double* r_new_ptr = <double*>r_new.data
    cdef double* r_try_ptr = <double*>r_try.data
    cdef double* r_pert_ptr = <double*>r_pert.data
    cdef double* J_ptr = <double*>J.data

    with nogil:
        _z_to_x_c(x0_ptr, nz_ptr, <const double*>z.data, x_ptr, dim)
        r_vec_fn(x_ptr, r_ptr)
    if not np.all(np.isfinite(r)):
        return xs0

    cdef int it, ls, c_it
    cdef double cur_merit, new_merit, try_merit, max_s, uval, smax, mu
    cdef double lam = 1e-6
    cdef bint accepted

    for it in range(max_iters):
        if stop_event is not None and stop_event.is_set():
            raise _StopRequested()

        with nogil:
            _eval_jac_log_c(
                r_vec_fn, x0_ptr, nz_ptr,
                <const double*>z.data, r_ptr,
                x_ptr, r_pert_ptr, J_ptr, dim, m, 1e-7
            )

        row_norms = np.linalg.norm(J, axis=1)
        active = (row_norms > 1e-30) | (np.abs(r) > 0.0)
        if not np.any(active):
            break
        cur_merit = 0.5 * float(np.dot(r, r))
        if not isfinite(cur_merit) or cur_merit < 1e-30:
            break

        rn = np.where(row_norms[active] > 1e-30, row_norms[active], 1.0)
        Jn = J[active] / rn[:, None]
        try:
            U, s, Vt = la.svd(Jn, full_matrices=False, check_finite=False)
        except Exception:
            break
        if s.size == 0 or not isfinite(s[0]) or s[0] == 0.0:
            break
        Utr = -(U.T @ (r[active] / rn))
        smax = float(s[0])
        accepted = False
        for ls in range(15):
            mu = lam * smax
            filt = s / (s * s + mu * mu)
            dz = Vt.T @ (filt * Utr)
            if not np.all(np.isfinite(dz)):
                lam *= 5.0
                continue
            max_s = float(np.max(np.abs(dz)))
            if max_s == 0.0:
                break
            if max_s > 3.0:
                dz = dz * (3.0 / max_s)
            z_cur = np.ascontiguousarray(z + dz, dtype=np.float64)
            with nogil:
                _z_to_x_c(x0_ptr, nz_ptr, <const double*>z_cur.data, x_ptr, dim)
                r_vec_fn(x_ptr, r_new_ptr)
            new_merit = 0.5 * float(np.dot(r_new, r_new))
            if isfinite(new_merit):
                for c_it in range(10):
                    dz2 = Vt.T @ (filt * (U.T @ (-r_new[active] / rn)))
                    if not np.all(np.isfinite(dz2)):
                        break
                    max_s = float(np.max(np.abs(dz2)))
                    if max_s == 0.0:
                        break
                    if max_s > 3.0:
                        dz2 = dz2 * (3.0 / max_s)
                    z_try = np.ascontiguousarray(z_cur + dz2, dtype=np.float64)
                    with nogil:
                        _z_to_x_c(x0_ptr, nz_ptr, <const double*>z_try.data, x_ptr, dim)
                        r_vec_fn(x_ptr, r_try_ptr)
                    try_merit = 0.5 * float(np.dot(r_try, r_try))
                    if isfinite(try_merit) and try_merit < new_merit:
                        z_cur = z_try
                        r_new, r_try = r_try, r_new
                        r_new_ptr = <double*>r_new.data
                        r_try_ptr = <double*>r_try.data
                        new_merit = try_merit
                    else:
                        break
            if isfinite(new_merit) and new_merit < cur_merit:
                z = z_cur
                r, r_new = r_new, r
                r_ptr = <double*>r.data
                r_new_ptr = <double*>r_new.data
                lam = max(1e-13, lam * 0.3)
                accepted = True
                break
            lam *= 3.0
            if lam > 1e4:
                break

        if not accepted:
            break

        if ulp_fn != NULL:
            with nogil:
                _z_to_x_c(x0_ptr, nz_ptr, <const double*>z.data, x_ptr, dim)
                uval = ulp_fn(x_ptr)
            if uval == 0.0:
                raise _ZeroFound(x_cur.copy())

        if (cur_merit - new_merit) < 1e-6 * cur_merit:
            break

    with nogil:
        _z_to_x_c(x0_ptr, nz_ptr, <const double*>z.data, x_ptr, dim)
    return x_cur.copy()


cdef cnp.ndarray _inv_scale_odd(cnp.ndarray x_arr, int p):
    if p == 1:
        return x_arr.copy()
    if p == 3:
        return np.cbrt(x_arr)
    return np.sign(x_arr) * (np.abs(x_arr) ** (1.0 / p))


def mcmc(args, int i, stop_event, int worker_id=0):
    cdef double start_time = time.process_time()
    cdef int dim = foo_square.dim
    # Load float32 mask to determine which variables are float32
    cdef cnp.ndarray f32_mask
    with open("build/f32_mask.npy", "rb") as f:
        f32_mask = np.load(f)
    cdef cnp.ndarray f32_positions = np.where(f32_mask)[0].astype(np.int64)
    cdef cnp.ndarray f64_positions = np.where(~f32_mask)[0].astype(np.int64)
    cdef cnp.ndarray best_X_star = np.zeros(dim, dtype=np.float64)
    cdef double best_R_star = float('inf')
    cdef bint r3_triggered = False
    cdef bint prev_r1_early_exit = False

    cdef R_c_fn R_sq_fn = _get_R_c_fn(foo_square)
    cdef R_c_fn R_ulp_fn = _get_R_c_fn(foo_ulp)
    cdef R_vec_c_fn R_vec_fn = _get_R_vec_c_fn(foo_square)
    cdef int n_res = getattr(foo_square, "n_res", 0)

    cdef int round_num, i_eff, p_snap
    cdef cnp.ndarray sp, sp2, sp3, X_star, x_gn, x_snap, x_snap_init, x_r3
    cdef double R_star, rec, cur_ulp, u_snap, u_r3, r1_gate
    r1_gate = max(args.round1_threshold, 1e-6) if (R_vec_fn != NULL and n_res > 0 and dim >= 2) else args.round1_threshold
    callback = BasinHoppingCallback(stop_event)
    r1_callback = BasinHoppingCallback(stop_event, r1_gate)
    cdef double noise_range, sp_base
    cdef dict _minimizer_kwargs
    cdef _ScaledObj r1_obj, r2_obj, snap_obj
    cdef _UlpNearObj r3_obj
    large_start_pts = (0.8, 0.88, 0.90, 1.0, 0.75, 0.85, 0.70, 0.95, 0.60, 0.50)

    # Main optimization loop
    for round_num in range(args.nStartOver):
        if stop_event.is_set():
            break
        np.random.seed()
        _minimizer_kwargs = dict(method=noop_min) if args.method == 'noop_min' else dict(method=args.method)

        # Diversify workers and subsequent restarts so cores never duplicate identical deterministic trajectories
        if args.use_large:
            if worker_id == 0 and round_num == 0:
                i_eff = 2
                sp_base = args.startPoint
                noise_range = 0.0
            else:
                i_eff = 2 if (worker_id % 3 != 2) else (0 if (worker_id % 6 == 2) else 4)
                sp_base = large_start_pts[(worker_id + round_num) % len(large_start_pts)]
                noise_range = 0.0 if (round_num == 0 and worker_id < len(large_start_pts)) else 0.05
        else:
            i_eff = i
            sp_base = args.startPoint
            noise_range = 0.5 if random.random() < 0.2 else 0.0
            if round_num > 0 and prev_r1_early_exit and noise_range == 0.0:
                noise_range = 0.1

        if noise_range > 0.0:
            sp = np.full(dim, sp_base, dtype=np.float64) + np.random.uniform(-noise_range, noise_range, dim)
        else:
            sp = np.full(dim, sp_base, dtype=np.float64)

        is_r1_bad = (round_num / args.nStartOver) >= args.round2_activate and best_R_star > args.round2_threshold

        try:
            ####################################################################
            # Round 1: Continuous squared-distance optimization (C pointer)
            ####################################################################
            r1_obj = _ScaledObj(dim, i_eff + 1, stop_event, True)
            r1_obj.set_fns(R_sq_fn, R_ulp_fn)

            # Run initial local minimization directly so we stop immediately if < r1_gate
            res = op.minimize(r1_obj, sp, **_minimizer_kwargs)
            if res.fun >= r1_gate and args.niter > 0:
                prev_r1_early_exit = False
                res = op.basinhopping(
                    r1_obj,
                    tr_help(res.x),
                    niter=args.niter,
                    stepsize=1 if is_r1_bad else args.stepSize,
                    minimizer_kwargs=_minimizer_kwargs,
                    callback=r1_callback
                )
            else:
                prev_r1_early_exit = True

            if args.showResult:
                print("result (round 1) with i = ", i_eff, ":")
                print(f"{res.fun}")
                print()

            X_star = scale(tr_help(res.x), i_eff)
            cur_ulp = _eval_c_arr(R_ulp_fn, X_star, dim)
            if cur_ulp < best_R_star:
                best_R_star = cur_ulp
                best_X_star = X_star
            if best_R_star == 0.0:
                break

            # Skip if result is too poor
            if res.fun >= r1_gate:
                force_proceed = (round_num / args.nStartOver) > args.round1_force and not r3_triggered
                if not force_proceed:
                    continue

            ####################################################################
            # Optional Round 2: ULP-based refinement when round 1 is not good enough
            ####################################################################
            if is_r1_bad:
                if args.showTime:
                    print("[stagesat] round2_move!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!")
                if stop_event.is_set():
                    break
                rec = _eval_c_arr(R_ulp_fn, X_star, dim)
                sp2 = np.array([X_star + 0], dtype=np.float64) if X_star.ndim == 0 else X_star
                r2_obj = _ScaledObj(dim, i_eff + 1, stop_event, False)
                r2_obj.set_fns(R_ulp_fn, NULL)
                res_round2 = op.basinhopping(
                    r2_obj,
                    sp2,
                    niter=args.round2_niter,
                    stepsize=args.round2_stepsize,
                    minimizer_kwargs=_minimizer_kwargs,
                    callback=callback
                )
                if stop_event.is_set():
                    break
                if res_round2.fun < rec:
                    R_star = res_round2.fun
                    X_star = scale(tr_help(res_round2.x), i_eff)
                    cur_ulp = R_star
                else:
                    R_star = rec
                if R_star < best_R_star:
                    best_R_star = R_star
                    best_X_star = X_star
                    if args.showResult:
                        print(f"//////////////////////////////R2 found a best_R_star: {best_R_star} + R1: {res.fun}")
                if best_R_star == 0.0:
                    break

            ####################################################################
            # Quick Stage 3 local pass before GN when already close in ULP
            ####################################################################
            r3_triggered = True
            sp3 = np.array([X_star + 0], dtype=np.float64) if X_star.ndim == 0 else X_star
            if cur_ulp <= 1e4 and args.method == 'powell':
                r3_obj = _UlpNearObj(dim, sp3, f32_positions, f64_positions, stop_event)
                r3_obj.set_fn(R_ulp_fn)
                r3_quick = op.minimize(
                    r3_obj,
                    np.zeros(dim, dtype=np.float64),
                    method='powell',
                    options={'maxfev': min(30000, max(3000, dim * 60))}
                )
                x_r3 = transform_fp_separated(
                    np.ascontiguousarray(tr_help(r3_quick.x), dtype=np.float64),
                    np.ascontiguousarray(sp3, dtype=np.float64),
                    f32_positions,
                    f64_positions
                )
                u_r3 = r3_quick.fun
                if u_r3 < best_R_star:
                    best_R_star = u_r3
                    best_X_star = x_r3
                if best_R_star == 0.0:
                    break

            ####################################################################
            # Stage 1.5: Log-Space Gauss-Newton coupled-valley refinement
            #            followed by exact Stage 1 snap + quick Stage 3
            ####################################################################
            if R_vec_fn != NULL and n_res > 0 and dim >= 2 and not stop_event.is_set():
                x_gn = _log_space_gauss_newton(X_star, R_vec_fn, R_ulp_fn, dim, n_res, stop_event, 150)
                p_snap = (i_eff + 1) if ((i_eff + 1) % 2 == 1) else 1
                x_snap_init = _inv_scale_odd(x_gn, p_snap)
                snap_obj = _ScaledObj(dim, p_snap, stop_event, True)
                snap_obj.set_fns(R_sq_fn, R_ulp_fn)
                res_snap = op.minimize(snap_obj, x_snap_init, **_minimizer_kwargs)
                x_snap = scale(tr_help(res_snap.x), p_snap - 1) if p_snap > 1 else tr_help(res_snap.x)
                u_snap = _eval_c_arr(R_ulp_fn, x_snap, dim)
                if u_snap < best_R_star:
                    best_R_star = u_snap
                    best_X_star = x_snap
                if best_R_star == 0.0:
                    break

                # Quick ULP local search from snapped point
                r3_obj = _UlpNearObj(dim, x_snap, f32_positions, f64_positions, stop_event)
                r3_obj.set_fn(R_ulp_fn)
                r3_snap = op.minimize(
                    r3_obj,
                    np.zeros(dim, dtype=np.float64),
                    method=args.method if args.method != 'noop_min' else noop_min,
                    options={'maxfev': min(50000, max(5000, dim * 100))} if args.method == 'powell' else None
                )
                x_r3 = transform_fp_separated(
                    np.ascontiguousarray(tr_help(r3_snap.x), dtype=np.float64),
                    np.ascontiguousarray(x_snap, dtype=np.float64),
                    f32_positions,
                    f64_positions
                )
                u_r3 = r3_snap.fun
                if u_r3 < best_R_star:
                    best_R_star = u_r3
                    best_X_star = x_r3
                if best_R_star == 0.0:
                    break
                if u_r3 < cur_ulp:
                    X_star = x_r3
                    cur_ulp = u_r3
                    sp3 = X_star
                elif u_snap < cur_ulp:
                    X_star = x_snap
                    cur_ulp = u_snap
                    sp3 = X_star

            ####################################################################
            # Round 3: Floating point neighborhood basin-hopping search
            ####################################################################
            if args.showTime:
                print("[stagesat] round3_move!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!")
            if stop_event.is_set():
                break
            r3_obj = _UlpNearObj(dim, sp3, f32_positions, f64_positions, stop_event)
            r3_obj.set_fn(R_ulp_fn)
            res_round3 = op.basinhopping(
                r3_obj,
                np.zeros(dim, dtype=np.float64),
                niter=args.round3_niter,
                stepsize=args.round3_stepsize,
                minimizer_kwargs=_minimizer_kwargs,
                callback=callback
            )
            R_star = res_round3.fun
            X_star = transform_fp_separated(
                np.ascontiguousarray(tr_help(res_round3.x), dtype=np.float64),
                np.ascontiguousarray(sp3, dtype=np.float64),
                f32_positions,
                f64_positions
            )
            if R_star < best_R_star:
                best_R_star = R_star
                best_X_star = X_star
                if args.showResult:
                    print(f"//////////////////////////////R3 found a best_R_star: {best_R_star} + R1: {res.fun}")
            if best_R_star == 0.0:
                break

        except _ZeroFound as zf:
            best_X_star = zf.x
            best_R_star = 0.0
            break
        except _StopRequested:
            break

    cdef double elapsed_time = time.process_time() - start_time
    return best_X_star, best_R_star, elapsed_time
