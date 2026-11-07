#pragma once
#include "_crtbase.h"
_CRT_BEGIN
double sqrt(double); double sin(double); double cos(double); double tan(double);
double asin(double); double acos(double); double atan(double); double atan2(double, double);
double exp(double); double log(double); double log10(double); double pow(double, double);
double floor(double); double ceil(double); double fabs(double); double fmod(double, double);
double modf(double, double *); double ldexp(double, int); double frexp(double, int *);
double sinh(double); double cosh(double); double tanh(double);
float sqrtf(float); float sinf(float); float cosf(float); float tanf(float);
float asinf(float); float acosf(float); float atanf(float); float atan2f(float, float);
float expf(float); float logf(float); float log10f(float); float powf(float, float);
float floorf(float); float ceilf(float); float fabsf(float); float fmodf(float, float);
int abs(int); long labs(long);
double _hypot(double, double); double hypot(double, double);
int _finite(double); int _isnan(double);
_CRT_END
#ifndef HUGE_VAL
#define HUGE_VAL __builtin_huge_val()
#endif
#define M_PI 3.14159265358979323846
