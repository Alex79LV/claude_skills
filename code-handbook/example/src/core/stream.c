#include "stream.h"

static int check(const struct stream *s) { return s->ops != NULL && s->opened; }

int stream_open(struct stream *s, const struct dev_ops *ops)
{
    s->ops = ops;
    s->pos = 0;
    s->opened = s->ops->open(s) == 0;
    return s->opened ? 0 : -1;
}

__attribute__((noinline)) int stream_read(struct stream *s, char *buf, size_t n)
{
    int got;
    if (!check(s))
        return -1;
    got = s->ops->read(s, buf, n);
    if (got == 0)
        s->eof = 1;
    return got;
}

int reader_count(reader_t *r)
{
    char c;     // комментарий со скобкой } и словом stream_open(
    while (stream_read(r->s, &c, 1) == 1)
        if (c == '\n')
            r->lines++;
    return r->lines;
}
