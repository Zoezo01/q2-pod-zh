#ifndef Q2_LIBRARY_SCOPE_H
#define Q2_LIBRARY_SCOPE_H

/* A SQL placeholder, expanded only by the shared library query wrappers. */
#define LIBRARY_SCOPE_TOKEN "/*q2-library-scope*/1"
const char *query_term(const char *sql, const char *term); /* outside quoted names */
char *library_scope_query(const char *sql); /* caller frees; NULL on allocation failure */
int library_scope_hidden(const char *path);
void library_scope_scan(void); /* stock's scan thread, before a library update */

#endif
