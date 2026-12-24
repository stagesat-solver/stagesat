#ifndef _XSAT_H_
#define _XSAT_H_
//MUST BE NEAGATIVE!!
#define EPSILON 0
#include <math.h>
#include <float.h>
#include <limits.h>
#include <stdint.h>
#include <inttypes.h>


double DLE(double x, double y);
double DLT(double x, double y);
double DGT(double x, double y);
double DGE(double x, double y);
double DEQ(double x, double y);
double DNE(double x, double y);

// Float32 functions
double DLE_f32(float x, float y);
double DLT_f32(float x, float y);
double DGT_f32(float x, float y);
double DGE_f32(float x, float y);
double DEQ_f32(float x, float y);
double DNE_f32(float x, float y);
double ulp_f32(float x, float y);

double  BAND(double x, double y);
double  BOR(double x, double y);
float TR32(double x);
double MAX(double a, double b);

static inline uint64_t ordered_bits(double d) {
  uint64_t u; memcpy(&u, &d, sizeof u);
  return (u & (1ULL<<63)) ? ~u : (u ^ (1ULL<<63));
}

double ulp(double x, double y) {
  if (!isfinite(x) || !isfinite(y)) return INFINITY;
  uint64_t a = ordered_bits(x), b = ordered_bits(y);
  uint64_t d = (a >= b) ? (a - b) : (b - a);
   return (double) d * d;
}

// ============= FLOAT32 SUPPORT =============
static inline uint32_t ordered_bits_f32(float f) {
  uint32_t u;
  memcpy(&u, &f, sizeof u);
  return (u & (1U<<31)) ? ~u : (u ^ (1U<<31));
}

// Float32 ULP distance
double ulp_f32(float x, float y) {
  if (!isfinite(x) || !isfinite(y)) return INFINITY;
  uint32_t a = ordered_bits_f32(x), b = ordered_bits_f32(y);
  uint32_t d = (a >= b) ? (a - b) : (b - a);
  return (double) d * d;  // Return as double for consistency
}

double DLE_f32(float x, float y) {
  return x <= y ? 0.0 : ulp_f32(x, y);
}

double DLT_f32(float x, float y) {
  return x < y ? 0.0 : ulp_f32(x, y) + 1;
}

double DGE_f32(float x, float y) {
  return DLE_f32(y, x);
}

double DGT_f32(float x, float y) {
  return DLT_f32(y, x);
}

static inline int smt_eq(double x, double y) {
  if (isnan(x) && isnan(y)) return 1;
  if (x == 0.0 && y == 0.0) return signbit(x) == signbit(y);
  return x == y;
}
static inline int smt_eq_f32(float x, float y) {
  if (isnan(x) && isnan(y)) return 1;
  if (x == 0.0f && y == 0.0f) return signbit(x) == signbit(y);
  return x == y;
}

double DEQ_f32(float x, float y) {
  return (x == y) ? 0.0 : ulp_f32(x, y);
}

double DNE_f32(float x, float y) {
  return (x == y) ? 1.0 : 0.0;
}

double DSMT_EQ_f32(float x, float y) {
  return smt_eq_f32(x, y) ? 0.0 : ulp_f32(x, y);
}

double DSMT_NE_f32(float x, float y) {
  return smt_eq_f32(x, y) ? 1.0 : 0.0;
}
double DNLE_f32(float x, float y) { return !(x <= y) ? 0.0 : ulp_f32(x, y) + 1.0; }
double DNLT_f32(float x, float y) { return !(x < y) ? 0.0 : ulp_f32(x, y); }
double DNGE_f32(float x, float y) { return DNLE_f32(y, x); }
double DNGT_f32(float x, float y) { return DNLT_f32(y, x); }

double DLE(double x, double y){
    return x <=y ? 0.0 : ulp(x, y);
}
double DLT(double x, double y){
  return x < y ? 0.0 : ulp(x, y) + 1;
}

double DGE(double x, double y)  {
   return DLE(y, x);
}
double  DGT(double x, double y)  {
  return DLT(y, x);
}
double DEQ(double x, double y){
  return (x == y) ? 0.0 : ulp(x, y);
}
double DNE(double x, double y) {
  return (x == y) ? 1.0 : 0.0;
}
double DSMT_EQ(double x, double y) {
  return smt_eq(x, y) ? 0.0 : ulp(x, y);
}
double DSMT_NE(double x, double y) {
  return smt_eq(x, y) ? 1.0 : 0.0;
}
double DNLE(double x, double y) { return !(x <= y) ? 0.0 : ulp(x, y) + 1.0; }
double DNLT(double x, double y) { return !(x < y) ? 0.0 : ulp(x, y); }
double DNGE(double x, double y) { return DNLE(y, x); }
double DNGT(double x, double y) { return DNLT(y, x); }

#define MIN(a, b) (((a) < (b)) ? (a) : (b))
double MAX(double a, double b) {
  if (!isfinite(a) || !isfinite(b)) return INFINITY;
  return (((a) > (b)) ? (a) : (b));
}
double  BAND(double x, double y) {return x + y;}
//double  BAND(double x,double y){return MAX(x,y);}
double  BOR(double x, double y) {return (x == 0.0 || y == 0.0) ? 0.0 : x * y;}

//#endif
float TR32(double x){
  return (float)x;
}

#define _STAGESAT_UNARY_PRED(SUF, T, ULPFN, ABSFN, MAXV) \
static inline double DIS_NORMAL##SUF(T x)    { return fpclassify(x) == FP_NORMAL ? 0.0 : (isfinite(x) ? 1.0 : 1e15); } \
static inline double DNIS_NORMAL##SUF(T x)   { return fpclassify(x) == FP_NORMAL ? 1.0 : 0.0; } \
static inline double DIS_SUBNORMAL##SUF(T x) { return fpclassify(x) == FP_SUBNORMAL ? 0.0 : (isfinite(x) ? 1.0 : 1e15); } \
static inline double DNIS_SUBNORMAL##SUF(T x){ return fpclassify(x) == FP_SUBNORMAL ? 1.0 : 0.0; } \
static inline double DIS_ZERO##SUF(T x)      { return fpclassify(x) == FP_ZERO ? 0.0 : (isfinite(x) ? ULPFN(x, (T)0.0) : 1e15); } \
static inline double DNIS_ZERO##SUF(T x)     { return fpclassify(x) == FP_ZERO ? 1.0 : 0.0; } \
static inline double DIS_INF##SUF(T x)       { return isinf(x) ? 0.0 : (isnan(x) ? 1.0 : ULPFN(ABSFN(x), (MAXV)) + 1.0); } \
static inline double DNIS_INF##SUF(T x)      { return isinf(x) ? 1.0 : 0.0; } \
static inline double DIS_NAN##SUF(T x)       { return isnan(x) ? 0.0 : 1.0; } \
static inline double DNIS_NAN##SUF(T x)      { return isnan(x) ? 1.0 : 0.0; } \
static inline double DIS_POS##SUF(T x)       { return (!isnan(x) && !signbit(x)) ? 0.0 : (isfinite(x) ? ULPFN(x, (T)0.0) + 1.0 : 1.0); } \
static inline double DNIS_POS##SUF(T x)      { return (!isnan(x) && !signbit(x)) ? (isfinite(x) ? ULPFN(x, (T)0.0) + 1.0 : 1.0) : 0.0; } \
static inline double DIS_NEG##SUF(T x)       { return (!isnan(x) && signbit(x)) ? 0.0 : (isfinite(x) ? ULPFN(x, (T)0.0) + 1.0 : 1.0); } \
static inline double DNIS_NEG##SUF(T x)      { return (!isnan(x) && signbit(x)) ? (isfinite(x) ? ULPFN(x, (T)0.0) + 1.0 : 1.0) : 0.0; }
_STAGESAT_UNARY_PRED(, double, ulp, fabs, DBL_MAX)
_STAGESAT_UNARY_PRED(_f32, float, ulp_f32, fabsf, FLT_MAX)
#endif
