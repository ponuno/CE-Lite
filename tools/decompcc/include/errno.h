#pragma once
#include "_crtbase.h"
_CRT_BEGIN
int *_errno(void);
_CRT_END
#define errno (*_errno())
#define EINVAL 22
#define ERANGE 34
#define ENOENT 2
#define ENOMEM 12
