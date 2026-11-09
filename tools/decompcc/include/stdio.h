#pragma once
#include "_crtbase.h"
#include <stdarg.h>
_CRT_BEGIN
typedef struct _iobuf FILE;
FILE *fopen(const char *, const char *); int fclose(FILE *); size_t fread(void *, size_t, size_t, FILE *);
size_t fwrite(const void *, size_t, size_t, FILE *); int fseek(FILE *, long, int); long ftell(FILE *); int fflush(FILE *);
int fprintf(FILE *, const char *, ...); int printf(const char *, ...); int sprintf(char *, const char *, ...);
int _snprintf(char *, size_t, const char *, ...); int snprintf(char *, size_t, const char *, ...);
int vsprintf(char *, const char *, va_list); int _vsnprintf(char *, size_t, const char *, va_list); int vsnprintf(char *, size_t, const char *, va_list);
int vfprintf(FILE *, const char *, va_list);
int sscanf(const char *, const char *, ...); int fscanf(FILE *, const char *, ...);
char *fgets(char *, int, FILE *); int fputs(const char *, FILE *); int fgetc(FILE *); int fputc(int, FILE *);
int _vscprintf(const char *, va_list); int remove(const char *); int rename(const char *, const char *);
int feof(FILE *); int _fclose_nolock(FILE *);
/* MSVC's fopen_s: 0 on success, an errno value on failure, *pFile set to NULL on failure. */
__forceinline int fopen_s(FILE **pFile, const char *name, const char *mode)
{
    FILE *f = fopen(name, mode);
    if (pFile) *pFile = f;
    return f ? 0 : 1;
}
int sprintf_s(char *, size_t, const char *, ...); int vsprintf_s(char *, size_t, const char *, va_list);
int _snprintf_s(char *, size_t, size_t, const char *, ...); int _vsnprintf_s(char *, size_t, size_t, const char *, va_list);
extern FILE *__fnv_stdout, *__fnv_stderr;
_CRT_END
#define stdout __fnv_stdout
#define stderr __fnv_stderr
#define SEEK_SET 0
#define SEEK_CUR 1
#define SEEK_END 2
#define EOF (-1)
