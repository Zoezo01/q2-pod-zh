#ifndef Q2_CARD_SYNC_H
#define Q2_CARD_SYNC_H

/* On FAT a rename can dirty the file's entry again after the temporary file was
 * synced. Reopen the final name. A directory sync alone does not flush its files. */
static inline int sync_file(const char *path) {
    void *f = fopen(path, "r");
    if (!f) return 0;
    int ok = !fsync(fileno(f));
    return !fclose(f) && ok;
}

#endif
