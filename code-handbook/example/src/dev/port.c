#include "../core/stream.h"
int port_unsupported(struct stream *s) { (void)s; return -1; }
static int port_read(struct stream *s, char *buf, size_t n) { (void)s; (void)buf; (void)n; return 0; }
static void port_close(struct stream *s) { s->opened = 0; }
const struct dev_ops port_ops = { port_unsupported, port_read, port_close };
