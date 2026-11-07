#pragma once
#include "_crtbase.h"
#define _CONST_RETURN
_CRT_BEGIN
void *memcpy(void *, const void *, size_t);
void *memmove(void *, const void *, size_t);
void *memset(void *, int, size_t);
int memcmp(const void *, const void *, size_t);
_CONST_RETURN void *memchr(const void *, int, size_t);
size_t strlen(const char *);
char *strcpy(char *, const char *);
char *strncpy(char *, const char *, size_t);
char *strcat(char *, const char *);
char *strncat(char *, const char *, size_t);
int strcmp(const char *, const char *);
int strncmp(const char *, const char *, size_t);
_CONST_RETURN char *strchr(const char *, int);
_CONST_RETURN char *strrchr(const char *, int);
_CONST_RETURN char *strstr(const char *, const char *);
char *strtok(char *, const char *);
_CONST_RETURN char *strpbrk(const char *, const char *);
size_t strspn(const char *, const char *);
size_t strcspn(const char *, const char *);
char *strdup(const char *);
char *_strdup(const char *);
int _stricmp(const char *, const char *);
int _strnicmp(const char *, const char *, size_t);
int stricmp(const char *, const char *);
int strnicmp(const char *, const char *, size_t);
char *_strlwr(char *);
char *_strupr(char *);
char *strlwr(char *);
char *strupr(char *);
int _memicmp(const void *, const void *, size_t);
int strcoll(const char *, const char *);
char *strerror(int);
int strcpy_s(char *, size_t, const char *); int strcat_s(char *, size_t, const char *); int strncpy_s(char *, size_t, const char *, size_t);
int strncat_s(char *, size_t, const char *, size_t); char *strtok_s(char *, const char *, char **); int memcpy_s(void *, size_t, const void *, size_t);
int memmove_s(void *, size_t, const void *, size_t); int _strlwr_s(char *, size_t); int _strupr_s(char *, size_t);
size_t wcslen(const wchar_t *); wchar_t *wcscpy(wchar_t *, const wchar_t *); int wcscmp(const wchar_t *, const wchar_t *);
_CRT_END
