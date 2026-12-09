/*
 * syscalls.c : the one newlib hook that needs board knowledge.
 *
 * _sbrk grows the heap from the end of .noinit (linker symbol _heap_start)
 * up to _heap_limit, which keeps the reserved main stack area free. Other
 * system calls come from libnosys (--specs=nosys.specs) and fail cleanly.
 */
#include <errno.h>
#include <stddef.h>
#include <stdint.h>

extern uint8_t _heap_start;
extern uint8_t _heap_limit;

void *_sbrk(ptrdiff_t incr);

void *_sbrk(ptrdiff_t incr)
{
    static uint8_t *brk = &_heap_start;
    uint8_t *prev = brk;
    if ((incr > 0 && incr > (&_heap_limit - brk)) ||
        (incr < 0 && -incr > (brk - &_heap_start))) {
        errno = ENOMEM;
        return (void *)-1;
    }
    brk += incr;
    return prev;
}
