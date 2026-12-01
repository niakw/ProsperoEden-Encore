// SPDX-License-Identifier: GPL-3.0-or-later
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#ifdef PS5_NATIVE
/*
 * malloc/calloc/posix_memalign are wrapped by the final PS5 link.  A foreign
 * libc/libpthread aligned_alloc call must not enter Eden's private mspaces via
 * this shim: calling __wrap_posix_memalign from here would hide the original
 * caller behind this application's own text address.
 */
extern const char __eden_text_start[];
extern const char __eden_text_end[];
int __real_posix_memalign(void **address, size_t alignment, size_t size);
int __wrap_posix_memalign(void **address, size_t alignment, size_t size);

static int eden_aligned_alloc_application_caller(const void *caller) {
    const uintptr_t address = (uintptr_t)caller;
    return address >= (uintptr_t)__eden_text_start &&
           address < (uintptr_t)__eden_text_end;
}

#define EDEN_ALIGNED_ALLOC_APPLICATION_CALLER() \
    eden_aligned_alloc_application_caller( \
        __builtin_extract_return_addr(__builtin_return_address(0)))
#endif

/* Use the native boilerplate's proven allocation/free pair. */
void *__wrap_aligned_alloc(size_t alignment, size_t size) {
    if (!alignment || (alignment & (alignment - 1)) || size % alignment) {
        errno = EINVAL;
        return NULL;
    }

    void *address = NULL;
    const size_t effective_alignment =
        alignment < sizeof(void *) ? sizeof(void *) : alignment;
#ifdef PS5_NATIVE
    const int result = EDEN_ALIGNED_ALLOC_APPLICATION_CALLER()
        ? __wrap_posix_memalign(&address, effective_alignment, size)
        : __real_posix_memalign(&address, effective_alignment, size);
#else
    const int result = posix_memalign(&address, effective_alignment, size);
#endif
    if (result) {
        errno = result;
        fprintf(stderr, "posix_memalign failed: size=%zu alignment=%zu error=%d\n",
                size, alignment, result);
    }
    return result ? NULL : address;
}
