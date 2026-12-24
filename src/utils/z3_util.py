import z3
import sys

def is_fpNeg(a):
    return a.decl().kind() == z3.Z3_OP_FPA_NEG

def is_fpDiv(a):
    return a.decl().kind() == z3.Z3_OP_FPA_DIV

def is_fpMul(a):
    return a.decl().kind() == z3.Z3_OP_FPA_MUL

def is_RNE(a):
    return a.decl().kind() == z3.Z3_OP_FPA_RM_NEAREST_TIES_TO_EVEN

def get_rounding_mode_c_constant(a):
    """Return the C <fenv.h> rounding constant for a Z3 rounding mode expression.
    Exits if RNA (roundNearestTiesToAway) is encountered — no standard C equivalent."""
    kind = a.decl().kind()
    if kind == z3.Z3_OP_FPA_RM_NEAREST_TIES_TO_AWAY:
        raise SystemExit(
            "[stagesat] ERROR: Rounding mode RNA (roundNearestTiesToAway) "
            "has no C equivalent and is not supported.")
    mapping = {
        z3.Z3_OP_FPA_RM_NEAREST_TIES_TO_EVEN: "FE_TONEAREST",
        z3.Z3_OP_FPA_RM_TOWARD_POSITIVE:       "FE_UPWARD",
        z3.Z3_OP_FPA_RM_TOWARD_NEGATIVE:       "FE_DOWNWARD",
        z3.Z3_OP_FPA_RM_TOWARD_ZERO:           "FE_TOWARDZERO",
    }
    return mapping.get(kind, None)

def is_rounding_mode(a):
    return isinstance(a.sort(), z3.FPRMSortRef)

def is_uninterpreted_rounding_mode(a):
    """True only for free (uninterpreted) RoundingMode variables."""
    return isinstance(a.sort(), z3.FPRMSortRef) and is_variable(a)

def is_fpAdd(a):
    return a.decl().kind() == z3.Z3_OP_FPA_ADD

def is_lt(a):
    return a.decl().kind() == z3.Z3_OP_LT or a.decl().kind() == z3.Z3_OP_FPA_LT

def is_le(a):
    return a.decl().kind() == z3.Z3_OP_LE or a.decl().kind() == z3.Z3_OP_FPA_LE

def is_ge(a):
    return a.decl().kind() == z3.Z3_OP_GE or a.decl().kind() == z3.Z3_OP_FPA_GE

def is_smt_eq(a):
    return a.decl().kind() == z3.Z3_OP_EQ

def is_fp_eq(a):
    return a.decl().kind() == z3.Z3_OP_FPA_EQ

def is_eq(a):
    return is_smt_eq(a) or is_fp_eq(a)

def is_distinct(a):
    return a.decl().kind()==z3.Z3_OP_DISTINCT # no FPA_DISTINCT

def is_gt(a):
    return a.decl().kind()==z3.Z3_OP_GT or a.decl().kind()==z3.Z3_OP_FPA_GT

def is_true(a):
    return a.decl().kind()==z3.Z3_OP_TRUE

def is_false(a):
    return a.decl().kind()==z3.Z3_OP_FALSE

def is_ite(a):
    return a.decl().kind() == z3.Z3_OP_ITE

def is_fpFP(a):
    return a.decl().kind() == z3.Z3_OP_FPA_TO_FP

def is_variable(a):
    return z3.is_const(a) and a.decl().kind() == z3.Z3_OP_UNINTERPRETED

def is_value(a):
    return z3.is_const(a) and a.decl().kind() != z3.Z3_OP_UNINTERPRETED

def is_finite_linear_const(a):
    if not is_value(a):
        return False
    if isinstance(a, z3.FPNumRef):
        return not (a.isNaN() or a.isInf() or (a.isZero() and bool(a.sign())))
    return True

UNARY_FP_PRED_MAP = {
    z3.Z3_OP_FPA_IS_NORMAL:    ("DIS_NORMAL",    "DNIS_NORMAL"),
    z3.Z3_OP_FPA_IS_SUBNORMAL: ("DIS_SUBNORMAL", "DNIS_SUBNORMAL"),
    z3.Z3_OP_FPA_IS_ZERO:      ("DIS_ZERO",      "DNIS_ZERO"),
    z3.Z3_OP_FPA_IS_INF:       ("DIS_INF",       "DNIS_INF"),
    z3.Z3_OP_FPA_IS_NAN:       ("DIS_NAN",       "DNIS_NAN"),
    z3.Z3_OP_FPA_IS_POSITIVE:  ("DIS_POS",       "DNIS_POS"),
    z3.Z3_OP_FPA_IS_NEGATIVE:  ("DIS_NEG",       "DNIS_NEG"),
}

FP_MATH_OPS = {
    z3.Z3_OP_FPA_MIN:               ("fmin",      False),
    z3.Z3_OP_FPA_MAX:               ("fmax",      False),
    z3.Z3_OP_FPA_REM:               ("remainder", False),
    z3.Z3_OP_FPA_FMA:               ("fma",       True),
    z3.Z3_OP_FPA_ROUND_TO_INTEGRAL: ("nearbyint", True),
}

_FINITE_PREDS = frozenset({z3.Z3_OP_FPA_IS_NORMAL, z3.Z3_OP_FPA_IS_SUBNORMAL, z3.Z3_OP_FPA_IS_ZERO})

def normalize_fp_predicates(expr):
    """Rewrite negated isFinite(x) -> (isInf(x) | isNaN(x)) and push unary FP preds into ITE."""
    memo = {}
    def _rw(e):
        eid = e.get_id()
        if eid in memo:
            return memo[eid]
        if z3.is_not(e) and z3.is_or(e.arg(0)):
            disj = e.arg(0)
            by_arg = {}
            for i in range(disj.num_args()):
                a = disj.arg(i)
                if a.decl().kind() in _FINITE_PREDS:
                    by_arg.setdefault(a.arg(0).get_id(), (a.arg(0), set()))[1].add(a.decl().kind())
            full = {aid for aid, (_, ks) in by_arg.items() if ks == _FINITE_PREDS}
            if full:
                kept = [z3.Not(_rw(disj.arg(i))) for i in range(disj.num_args())
                        if not (disj.arg(i).decl().kind() in _FINITE_PREDS and disj.arg(i).arg(0).get_id() in full)]
                for aid in full:
                    x = _rw(by_arg[aid][0])
                    kept.append(_rw(z3.Or(z3.fpIsInf(x), z3.fpIsNaN(x))))
                res = kept[0] if len(kept) == 1 else z3.And(*kept)
                memo[eid] = res
                return res
        if e.decl().kind() in UNARY_FP_PRED_MAP and is_ite(e.arg(0)):
            ite, decl = e.arg(0), e.decl()
            res = z3.If(_rw(ite.arg(0)), _rw(decl(ite.arg(1))), _rw(decl(ite.arg(2))))
            memo[eid] = res
            return res
        n = e.num_args()
        if n == 0:
            memo[eid] = e
            return e
        children = [_rw(e.arg(i)) for i in range(n)]
        res = e.decl()(*children) if any(c.get_id() != e.arg(i).get_id() for i, c in enumerate(children)) else e
        memo[eid] = res
        return res
    out = _rw(expr)
    return z3.simplify(out, arith_lhs=False, hoist_cmul=False) if out.get_id() != expr.get_id() else expr