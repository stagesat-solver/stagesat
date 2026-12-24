"""Search policy for single-threaded solving. The compiled problem supplies the objectives."""

import itertools
import random

import numpy as np
import scipy.optimize as op


class _ZeroFound(Exception):
    """An objective found an exact solution during a SciPy call."""

    def __init__(self, x):
        self.x = x


class BasinHoppingCallback:
    def __init__(self, threshold=-1.0):
        self.threshold = threshold

    def __call__(self, x, f, accepted):
        return f == 0 or (self.threshold > 0 and f < self.threshold)


def noop_min(fun, x0, args, **options):
    return op.OptimizeResult(x=x0, fun=fun(x0), success=True, nfev=1)


def _scaled_point(result, power, anchors):
    """Map SciPy's optimizer coordinates back to a one-dimensional assignment."""
    x = np.atleast_1d(result.x) ** power
    # Squared errors can underflow far from the exact ULP targets.
    for index, value in anchors.items():
        x[index] = value
    return x


def _inverse_scale(x, power):
    """Invert an odd power without losing the sign of negative coordinates."""
    if power == 1:
        return x.copy()
    if power == 3:
        return np.cbrt(x)
    return np.sign(x) * (np.abs(x) ** (1.0 / power))


_DEFAULT_POWERS = (1, 3, 5, 2, 7, 9, 11, 13)

_F32_BANK = np.array([
    0x00000000, 0x80000000, 0x00000001, 0x80000001, 0x007fffff, 0x807fffff,
    0x00800000, 0x80800000, 0x00800001, 0x80800001, 0x00ffffff, 0x80ffffff,
    0x3f800000, 0xbf800000, 0x7f7fffff, 0xff7fffff, 0x7f800000, 0xff800000,
    0x7fc00000,
], dtype=np.uint32).view(np.float32).astype(np.float64)

_F64_BANK = np.array([
    0x0000000000000000, 0x8000000000000000, 0x0000000000000001, 0x8000000000000001,
    0x000fffffffffffff, 0x800fffffffffffff, 0x0010000000000000, 0x8010000000000000,
    0x0010000000000001, 0x8010000000000001, 0x001fffffffffffff, 0x801fffffffffffff,
    0x3ff0000000000000, 0xbff0000000000000, 0x7fefffffffffffff, 0xffefffffffffffff,
    0x7ff0000000000000, 0xfff0000000000000, 0x7ff8000000000000,
], dtype=np.uint64).view(np.float64)


def _sample_fp_bits(rng, n_uni, n_edge, width, is_f32):
    if width == 0:
        return np.empty((n_uni + n_edge, 0), dtype=np.float64)
    if is_f32:
        uni = rng.integers(0, 0xffffffff, size=(n_uni, width), endpoint=True, dtype=np.uint32)
        u2 = rng.integers(0, 0xffffffff, size=(n_edge, width), endpoint=True, dtype=np.uint32)
        sgn = rng.integers(0, 2, size=(n_edge, width), dtype=np.uint32) << 31
        exp = rng.choice(np.array([0, 1, 2, 253, 254], dtype=np.uint32), size=(n_edge, width)) << 23
        man = rng.integers(0, 1 << 23, size=(n_edge, width), dtype=np.uint32)
        edge = sgn | exp | man
        half = n_edge // 2
        mixed = np.vstack([edge[:half], np.where(rng.random((n_edge - half, width)) < 0.5, edge[half:], u2[half:])])
        return np.vstack([uni, mixed]).view(np.float32).astype(np.float64)
    uni = rng.integers(0, 0xffffffffffffffff, size=(n_uni, width), endpoint=True, dtype=np.uint64)
    u2 = rng.integers(0, 0xffffffffffffffff, size=(n_edge, width), endpoint=True, dtype=np.uint64)
    sgn = rng.integers(0, 2, size=(n_edge, width), dtype=np.uint64) << np.uint64(63)
    exp = rng.choice(np.array([0, 1, 2, 2045, 2046], dtype=np.uint64), size=(n_edge, width)) << np.uint64(52)
    man = rng.integers(0, 1 << 52, size=(n_edge, width), dtype=np.uint64)
    edge = sgn | exp | man
    half = n_edge // 2
    mixed = np.vstack([edge[:half], np.where(rng.random((n_edge - half, width)) < 0.5, edge[half:], u2[half:])])
    return np.vstack([uni, mixed]).view(np.float64)


_SPECIAL_VALS = (-np.inf, np.inf, np.nan, 1.0, -1.0)


def _probe_candidates(dim, f32, f64, anchors):
    """Build boundary, bit-uniform, and mixed boundary-exponent IEEE-754 probe points."""
    rng = np.random.default_rng(0)
    n_bank = len(_F32_BANK)
    n_mix = 256
    free = [i for i in range(dim) if i not in anchors]
    grid = None
    if 1 <= len(free) <= 4:
        vals = _SPECIAL_VALS if len(free) <= 3 else _SPECIAL_VALS[:4]
        grid = np.array(list(itertools.product(vals, repeat=len(free))), dtype=np.float64)
    n_grid = 0 if grid is None else len(grid)
    n_uni = max(256, min(1024, 50000 // max(1, dim)))
    n_edge = n_uni // 2
    bit_start = n_bank + n_mix + n_grid
    total = bit_start + n_uni + n_edge
    out = np.empty((total, dim), dtype=np.float64)
    for cols, bank, is_f32 in ((f32, _F32_BANK, True), (f64, _F64_BANK, False)):
        if len(cols) == 0:
            continue
        out[:n_bank, cols] = bank[:, None]
        out[n_bank:n_bank + n_mix, cols] = bank[rng.integers(0, n_bank, size=(n_mix, len(cols)))]
        out[bit_start:, cols] = _sample_fp_bits(rng, n_uni, n_edge, len(cols), is_f32)
    if grid is not None:
        out[n_bank + n_mix:bit_start, free] = grid
    for idx, val in anchors.items():
        out[:, idx] = val
    return out, bit_start


def _starting_point(args, dim, restart):
    """Return a power and a starting point in the optimizer's coordinates."""
    power = _DEFAULT_POWERS[restart % len(_DEFAULT_POWERS)]
    if restart >= len(_DEFAULT_POWERS) and restart % 4 == 3:
        return 1, np.random.uniform(-4.0, 4.0, dim)

    start = np.full(dim, args.startPoint, dtype=np.float64)
    if restart >= len(_DEFAULT_POWERS):
        noise = 0.5 if random.random() < 0.2 else 0.1
        start += np.random.uniform(-noise, noise, dim)
        if restart % 4 == 1:
            if power % 2 == 0:
                power = 1
            start *= np.random.choice((-1.0, 1.0), dim)
    return power, start


class Search:
    """Track the best ULP score across restarts, independently of each stage's seed."""

    def __init__(self, problem, args):
        self.problem = problem
        self.args = args
        self.method = noop_min if args.method == 'noop_min' else args.method
        self.gate = args.round1_threshold
        if problem.can_refine:
            self.gate = max(self.gate, 1e-6)
        self.callback = BasinHoppingCallback()
        self.square_callback = BasinHoppingCallback(self.gate)
        self.best_x = np.zeros(problem.dim)
        self.best_ulp = float('inf')
        self.reached_neighbors = False
        self.special_sweeps = 0
        self.best_projection = float('inf')

    def run(self):
        cands, bit_start = _probe_candidates(
            self.problem.dim, self.problem.f32, self.problem.f64, self.problem.anchors)
        hit, scores = self.problem.probe(cands)
        if hit is not None:
            return hit, 0.0
        try:
            if self.problem.dim <= 32:
                bit_cands, bit_scores = cands[bit_start:], scores[bit_start:]
                finite_mask = np.isfinite(bit_scores) & np.all(np.isfinite(bit_cands), axis=1)
                f_idx = np.flatnonzero(finite_mask)
                if len(f_idx):
                    order = f_idx[np.argsort(bit_scores[f_idx])]
                    abs_c = np.abs(bit_cands[order])
                    bal = order[abs_c.min(axis=1) > 0.1 * abs_c.max(axis=1)]
                    for idx in dict.fromkeys([*order[:4], *bal[:4]]):
                        self._local_neighbors(bit_cands[idx], budget=40)
            for restart in range(self.args.nStartOver):
                np.random.seed()
                power, start = _starting_point(self.args, self.problem.dim, restart)
                self._restart(power, start, restart / self.args.nStartOver)
        except _ZeroFound as solution:
            return solution.x, 0.0
        return self.best_x, self.best_ulp

    def _polish_exact(self, center):
        """Polish a rounded linear-projection hit using the exact DEQ ULP objective."""
        objective = self.problem.exact_neighborhood(center)
        options = None
        if self.args.method == 'powell':
            options = {'maxfev': 200 * min(500, max(50, self.problem.dim))}
        result = op.minimize(
            objective, np.zeros(self.problem.dim), method=self.method, options=options,
        )
        return objective.point(result.x), result.fun

    def _record(self, x, ulp, stage=None, square_loss=None):
        if ulp == 0:
            if self.problem.verify(x) == 0.0:
                raise _ZeroFound(x)
            if self.problem.has_linear_proj:
                x, ulp = self._polish_exact(x)
                if ulp == 0 and self.problem.verify(x) == 0.0:
                    raise _ZeroFound(x)
            if ulp == 0:
                ulp = max(self.problem.exact_ulp(x), 1.0)
        if ulp < self.best_ulp:
            self.best_x, self.best_ulp = x, ulp
            if stage and self.args.showResult:
                print(f"{stage} improved best ULP to {ulp} (round 1 loss {square_loss})")

    def _probe_special_coords(self, x, loss):
        """Try replacing each single unanchored coordinate with NaN / +/-inf."""
        free = [i for i in range(self.problem.dim) if i not in self.problem.anchors]
        if not free or len(free) > 64:
            return None, loss
        cands = np.repeat(x[None, :], 3 * len(free), axis=0)
        for k, idx in enumerate(free):
            cands[3 * k, idx] = np.nan
            cands[3 * k + 1, idx] = np.inf
            cands[3 * k + 2, idx] = -np.inf
        hit, _ = self.problem.probe(cands)
        if hit is not None:
            raise _ZeroFound(hit)
        sq = self.problem.square_objective(1)
        best_x, best_loss = None, loss
        for row in cands:
            val = sq(row)
            if val < best_loss:
                best_x, best_loss = row, val
        return best_x, best_loss

    def _probe_definitions(self, center):
        """Vary independent inputs and recompute dependent FP values together."""
        problem = self.problem
        if not problem.defined:
            return
        point = problem.project(center)
        if problem.verify(point) == 0:
            raise _ZeroFound(point)
        score = problem.exact_ulp(point)
        # Spend a coordinate sweep only when the projected seed improves.
        if not score < self.best_projection:
            return
        self.best_projection = score
        fixed = set(problem.defined).union(problem.anchors)
        free = [i for i in range(problem.dim) if i not in fixed]
        # Bound the sweep and spread probes across the full coordinate range.
        if len(free) > 256:
            free = [free[j] for j in np.linspace(0, len(free) - 1, 256, dtype=int)]
        for i in free:
            value = point[i]
            for trial in (1.0, -1.0, -value, value * 0.5, value * 2.0):
                candidate = point.copy()
                candidate[i] = trial
                candidate = problem.project(candidate)
                if problem.verify(candidate) == 0:
                    raise _ZeroFound(candidate)
                cost = problem.exact_ulp(candidate)
                if cost < score:
                    point, score = candidate, cost
        self._record(point, problem.ulp(point))

    def _restart(self, power, start, progress):
        args = self.args
        # Enable large round-1 steps in late restarts regardless of spurious low-ULP basins.
        large_step = progress >= args.round2_activate
        x, loss = self._continuous_search(start, power, large_step)
        if loss >= self.gate and self.special_sweeps < 3:
            self.special_sweeps += 1
            x_sp, loss_sp = self._probe_special_coords(x, loss)
            if x_sp is not None:
                x, loss = x_sp, loss_sp
        ulp = self.problem.ulp(x)
        self._record(x, ulp)

        force = progress > args.round1_force and not self.reached_neighbors
        if loss >= self.gate and not force:
            return

        self.reached_neighbors = True
        self._probe_definitions(x)
        if self.problem.can_refine and np.all(np.isfinite(x)):
            x = self._refine_and_snap(x, ulp, power)
            self._probe_definitions(x)
        self._hop_neighbors(x, loss)

    def _continuous_search(self, start, power, large_step):
        """Minimize squared distance, skipping basin hopping near the gate."""
        args = self.args
        objective = self.problem.square_objective(power)
        result = op.minimize(objective, start, method=self.method)
        if (result.fun >= self.gate or (large_step and self.reached_neighbors)) and args.niter > 0:
            result = op.basinhopping(
                objective, np.atleast_1d(result.x), niter=args.niter,
                stepsize=1 if large_step else args.stepSize,
                minimizer_kwargs=dict(method=self.method), callback=self.square_callback,
            )
        if args.showResult:
            print(f"result (round 1) with i = {power - 1}:\n{result.fun}\n")
        return _scaled_point(result, power, self.problem.anchors), result.fun

    def _refine_and_snap(self, x, ulp, power):
        """Refine coupled variables, then snap back to the square objective."""
        refined = self.problem.gauss_newton(x)
        self._probe_definitions(refined)
        # An even power cannot represent negative coordinates.
        power = power if power % 2 else 1
        result = op.minimize(
            self.problem.square_objective(power), _inverse_scale(refined, power),
            method=self.method,
        )
        snapped = _scaled_point(result, power, self.problem.anchors)
        snap_ulp = self.problem.ulp(snapped)
        self._record(snapped, snap_ulp)

        neighbor, neighbor_ulp = self._local_neighbors(snapped, budget=100)
        if neighbor_ulp < ulp:
            return neighbor
        return snapped if snap_ulp < ulp else x

    def _local_neighbors(self, center, budget):
        """Probe integer ULP offsets with a bounded Powell evaluation budget."""
        objective = self.problem.neighborhood(center)
        options = None
        if self.args.method == 'powell':
            options = {'maxfev': budget * min(500, max(50, self.problem.dim))}
        result = op.minimize(
            objective, np.zeros(self.problem.dim), method=self.method, options=options,
        )
        x = objective.point(result.x)
        self._record(x, result.fun)
        return x, result.fun

    def _hop_neighbors(self, center, loss):
        if self.args.showTime:
            print("[stagesat] round 3")
        objective = self.problem.neighborhood(center)
        result = op.basinhopping(
            objective, np.zeros(self.problem.dim), niter=self.args.round3_niter,
            stepsize=self.args.round3_stepsize,
            minimizer_kwargs=dict(method=self.method), callback=self.callback,
        )
        self._record(objective.point(result.x), result.fun, "R3", loss)
