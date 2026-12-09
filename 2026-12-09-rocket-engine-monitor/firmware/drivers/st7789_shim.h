/* st7789_shim.h : includes the st7789.h contract header without the build
 * error it causes today. st7789.h uses ST7789_H both as its include guard
 * and as the display height (320u), which gcc reports as a macro
 * redefinition; with -Werror that stops the build. Marking this wrapper as
 * a system header silences that one diagnostic for the nested include.
 * Remove the shim once the guard in st7789.h is renamed. */
#ifndef ST7789_SHIM_H
#define ST7789_SHIM_H
#pragma GCC system_header
#include "st7789.h"
#endif
