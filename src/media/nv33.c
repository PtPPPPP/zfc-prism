/* Instantiate the same checked, single-owner job contract for the smaller table. */
#include "nv65.h"
#undef TABLE_BYTES
#define TABLE_BYTES (4096u + 33u*33u*33u*4u)
#define nv65_run nv33_run
#define nv65_pairs nv33_pairs
#include "nv65.c"
