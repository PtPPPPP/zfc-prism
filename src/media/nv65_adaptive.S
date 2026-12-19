/* A second entry with the same ABI. The base loop remains available when
 * a shot has too few repeated chroma pairs to amortize an index lookup. */
#define nv65_pairs nv65_cached_pairs
.set NV65_ROW_INDEX, 1
#include "nv65.S"
