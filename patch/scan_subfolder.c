/* The library scan's step into a subfolder (tools/build.py SCAN_SUBFOLDER; docs/internals.md,
 * "Subfolders"). */
#include "navigation.h"

/* toolsLoadAllFile's call of itself for a subfolder, dir its path. Stock lists every folder into
 * one deque, so it listed the parent again after each subfolder; that call is now a nop. Here the
 * subfolder lists into a deque of its own and the parent's listing waits, as stock reads the
 * pointer afresh at each use. Scan thread only, and one scan at a time: the dialog joins the last
 * scan's thread before it starts another. ponytail: every listing on the path is held,
 * by estimate 250 bytes a song, at most what the same songs in one folder cost stock; and a card
 * pulled in a subfolder leaves every folder above's remaining entries to be added untagged, where
 * stock's second listing came back empty. */
void ringnav_scan_subfolder(const char *dir, const char *table, int check) {
    void *parent = P(SCAN_LISTING, 0), *own = song_list();
    P(SCAN_LISTING, 0) = own;
    toolsLoadAllFile(dir, table, check);
    P(SCAN_LISTING, 0) = parent;
    deque_destroy(own);
}
