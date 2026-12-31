#include "../core/stream.h"
static const char text[] = "one\ntwo\n";
static int check(size_t pos) { return pos < sizeof text - 1; }
static int mem_open(struct stream *s) { (void)s; return 0; }
static int mem_read(struct stream *s, char *buf, size_t n)
{
    size_t i = 0;
    while (i < n && check(s->pos))
        buf[i++] = text[s->pos++];
    return (int)i;
}
const struct dev_ops mem_ops = { .open = mem_open, .read = mem_read };
