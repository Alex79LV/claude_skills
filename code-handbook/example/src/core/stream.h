/* Учебный пример для навыка code-handbook: поток поверх сменного устройства. */
#ifndef STREAM_H
#define STREAM_H
#include <stddef.h>
#ifdef __cplusplus
extern "C" {
#endif
struct stream;
/* Операции устройства: поток не знает, что под ним — память или порт. */
struct dev_ops {
    int  (*open)(struct stream *s);
    int  (*read)(struct stream *s, char *buf,
                 size_t n);
    void (*close)(struct stream *s);
};
struct stream {
    const struct dev_ops *ops;      /* таблица устройства */
    unsigned opened : 1,
             eof    : 1;            /* поле из объявления на двух строках */
    size_t   pos;
};
typedef struct { struct stream *s; int lines; } reader_t;
int stream_open(struct stream *s, const struct dev_ops *ops);
int stream_read(struct stream *s, char *buf, size_t n);
int reader_count(reader_t *r);
extern const struct dev_ops mem_ops, port_ops;
#ifdef __cplusplus
}
#endif
#endif
