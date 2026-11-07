#pragma once
#include "_crtbase.h"
_CRT_BEGIN
void *malloc(size_t); void *calloc(size_t, size_t); void *realloc(void *, size_t); void free(void *);
void *_aligned_malloc(size_t, size_t); void _aligned_free(void *);
int atoi(const char *); long atol(const char *); double atof(const char *);
long strtol(const char *, char **, int); unsigned long strtoul(const char *, char **, int); double strtod(const char *, char **);
int rand(void); void srand(unsigned int);
void qsort(void *, size_t, size_t, int (*)(const void *, const void *));
void *bsearch(const void *, const void *, size_t, size_t, int (*)(const void *, const void *));
int abs(int); long labs(long);
void exit(int); void abort(void); int atexit(void (*)(void));
char *getenv(const char *);
char *_itoa(int, char *, int); char *itoa(int, char *, int); char *_ltoa(long, char *, int); char *_ultoa(unsigned long, char *, int);
size_t mbstowcs(wchar_t *, const char *, size_t); size_t wcstombs(char *, const wchar_t *, size_t);
void _splitpath(const char *, char *, char *, char *, char *); void _makepath(char *, const char *, const char *, const char *, const char *);
char *_fullpath(char *, const char *, size_t);
unsigned int _rotl(unsigned int, int); unsigned int _rotr(unsigned int, int); unsigned long _lrotl(unsigned long, int); unsigned long _lrotr(unsigned long, int);
_CRT_END
#include "_msvc.h"
#define RAND_MAX 0x7fff
#define _MAX_PATH 260
#define _MAX_DRIVE 3
#define _MAX_DIR 256
#define _MAX_FNAME 256
#define _MAX_EXT 256
#ifndef __cplusplus
#define min(a, b) (((a) < (b)) ? (a) : (b))
#define max(a, b) (((a) > (b)) ? (a) : (b))
#endif
