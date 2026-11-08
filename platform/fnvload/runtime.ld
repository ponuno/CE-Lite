/* newlib's 3dsx.ld has no __data_start alias; the RTTI pointer guard needs the
 * actual writable image boundary, never a generated function trap. */
PROVIDE(__data_start = ADDR(.data));
