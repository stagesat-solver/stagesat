"""Search policy for one worker. The compiled problem supplies the objectives."""

import random

import numpy as np
import scipy.optimize as op


class _ZeroFound(Exception):
    """An objective found an exact solution during a SciPy call."""

    def __init__(self, x):
        self.x = x


class _StopRequested(Exception):
    """Another worker has already found a solution."""


class BasinHoppingCallback:
    def __init__(self, stop_event, threshold=-1.0):
        self.stop_event = stop_event
        self.threshold = threshold

    def __call__(self, x, f, accepted):
        return self.stop_event.is_set() or f == 0 or (self.threshold > 0 and f < self.threshold)


def noop_min(fun, x0, args, **options):
    return op.OptimizeResult(x=x0, fun=fun(x0), success=True, nfev=1)


def _scaled_point(result, power):
    """Map SciPy's optimizer coordinates back to a one-dimensional assignment."""
    return np.atleast_1d(result.x) ** power


def _inverse_scale(x, power):
    """Invert an odd power without losing the sign of negative coordinates."""
    if power == 1:
        return x.copy()
    if power == 3:
        return np.cbrt(x)
    return np.sign(x) * (np.abs(x) ** (1.0 / power))


_LARGE_STARTS = (0.8, 0.88, 0.90, 1.0, 0.75, 0.85, 0.70, 0.95, 0.60, 0.50)


def _starting_point(args, dim, worker_id, restart, default_power, early_exit):
    """Return a power and a starting point in the optimizer's coordinates."""
    power, base, noise = default_power, args.startPoint, 0.0
    if args.use_large:
        # Keep the first worker deterministic, then diversify powers and starts.
        power = (3, 3, 1, 3, 3, 5)[worker_id % 6]
        if worker_id or restart:
            base = _LARGE_STARTS[(worker_id + restart) % len(_LARGE_STARTS)]
        if restart or worker_id >= len(_LARGE_STARTS):
            noise = 0.05
    elif random.random() < 0.2:
        noise = 0.5
    elif restart and early_exit:
        noise = 0.1

    start = np.full(dim, base, dtype=np.float64)
    if noise:
        start += np.random.uniform(-noise, noise, dim)
    return power, start


class Search:
    """Track the best ULP score across restarts, independently of each stage's seed."""

    def __init__(self, problem, args, stop_event):
        self.problem = problem
        self.args = args
        self.stop_event = stop_event
        self.method = noop_min if args.method == 'noop_min' else args.method
        self.gate = args.round1_threshold
        if problem.can_refine:
            self.gate = max(self.gate, 1e-6)
        self.callback = BasinHoppingCallback(stop_event)
        self.square_callback = BasinHoppingCallback(stop_event, self.gate)
        self.best_x = np.zeros(problem.dim)
        self.best_ulp = float('inf')
        self.early_exit = False
        self.reached_neighbors = False

    def run(self, worker_id, default_power):
        try:
            for restart in range(self.args.nStartOver):
                self._check_stop()
                np.random.seed()
                power, start = _starting_point(
                    self.args, self.problem.dim, worker_id, restart, default_power, self.early_exit
                )
                self._restart(power, start, restart / self.args.nStartOver)
        except _ZeroFound as solution:
            return solution.x, 0.0
        except _StopRequested:
            pass
        return self.best_x, self.best_ulp

    def _check_stop(self):
        if self.stop_event.is_set():
            raise _StopRequested()

    def _record(self, x, ulp, stage=None, square_loss=None):
        if ulp == 0:
            raise _ZeroFound(x)
        if ulp < self.best_ulp:
            self.best_x, self.best_ulp = x, ulp
            if stage and self.args.showResult:
                print(f"{stage} improved best ULP to {ulp} (round 1 loss {square_loss})")

    def _restart(self, power, start, progress):
        args = self.args
        # Decide before round 1, using only the results of earlier restarts.
        retry_ulp = progress >= args.round2_activate and self.best_ulp > args.round2_threshold
        x, loss = self._continuous_search(start, power, retry_ulp)
        ulp = self.problem.ulp(x)
        self._record(x, ulp)

        force = progress > args.round1_force and not self.reached_neighbors
        if loss >= self.gate and not force:
            return
        if retry_ulp:
            x, ulp = self._refine_ulp(x, ulp, power, loss)

        self.reached_neighbors = True
        if ulp <= 1e4 and args.method == 'powell':
            # This probe can improve the worker's record, but doesn't reseed Newton.
            self._local_neighbors(x, budget=60)
        if self.problem.can_refine and not self.stop_event.is_set():
            x = self._refine_and_snap(x, ulp, power)
        self._hop_neighbors(x, loss)

    def _continuous_search(self, start, power, retry_ulp):
        """Minimize squared distance, skipping basin hopping near the gate."""
        args = self.args
        objective = self.problem.square_objective(power)
        result = op.minimize(objective, start, method=self.method)
        needs_hopping = result.fun >= self.gate and args.niter > 0
        self.early_exit = not needs_hopping
        if needs_hopping:
            result = op.basinhopping(
                objective, np.atleast_1d(result.x), niter=args.niter,
                stepsize=1 if retry_ulp else args.stepSize,
                minimizer_kwargs=dict(method=self.method), callback=self.square_callback,
            )
        if args.showResult:
            print(f"result (round 1) with i = {power - 1}:\n{result.fun}\n")
        return _scaled_point(result, power), result.fun

    def _refine_ulp(self, x, ulp, power, loss):
        """Try a scaled ULP objective when previous restarts made little progress."""
        if self.args.showTime:
            print("[stagesat] round 2")
        self._check_stop()
        result = op.basinhopping(
            self.problem.ulp_objective(power), x, niter=self.args.round2_niter,
            stepsize=self.args.round2_stepsize,
            minimizer_kwargs=dict(method=self.method), callback=self.callback,
        )
        self._check_stop()
        if result.fun < ulp:
            x, ulp = _scaled_point(result, power), result.fun
            self._record(x, ulp, "R2", loss)
        return x, ulp

    def _refine_and_snap(self, x, ulp, power):
        """Refine coupled variables, then snap back to the square objective."""
        refined = self.problem.gauss_newton(x)
        # An even power cannot represent negative coordinates.
        power = power if power % 2 else 1
        result = op.minimize(
            self.problem.square_objective(power), _inverse_scale(refined, power),
            method=self.method,
        )
        snapped = _scaled_point(result, power)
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
        self._check_stop()
        objective = self.problem.neighborhood(center)
        result = op.basinhopping(
            objective, np.zeros(self.problem.dim), niter=self.args.round3_niter,
            stepsize=self.args.round3_stepsize,
            minimizer_kwargs=dict(method=self.method), callback=self.callback,
        )
        self._record(objective.point(result.x), result.fun, "R3", loss)
