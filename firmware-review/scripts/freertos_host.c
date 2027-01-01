/* Стенд для freertos_selftest.py: ядро FreeRTOS под Windows (порт MSVC-MingW), устройств нет.
 *   host claims - опыты с поведением ядра, строки PASS/FAIL, код выхода 0 или 1;
 *   host scene  - собирает задачи во всех состояниях, печатает эталон строками REF и встаёт в scene_ready().
 * Единица времени везде тик, configTICK_RATE_HZ = 1000. Тексты опытов латиницей: консоль gdb портит кириллицу. */
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "FreeRTOS.h"
#include "task.h"
#include "queue.h"
#include "semphr.h"
#include "timers.h"
#include "event_groups.h"

static int fails;
static volatile int overflow_hits, assert_hits, assert_line;
static const char * volatile assert_file;
static int scene;

#define CHECK( c, t ) do { int ok_ = ( c ); if( !ok_ ) fails++; printf( "%s %s\n", ok_ ? "PASS" : "FAIL", t ); fflush( stdout ); } while( 0 )

/* Вместо остановки запоминает место: опытам нужно, чтобы программа шла дальше после нарушения. */
void vAssert( const char * f, int l ) { assert_hits++; assert_line = l; assert_file = f; }
/* Считает срабатывания проверки стека. */
void vApplicationStackOverflowHook( TaskHandle_t t, char * n ) { ( void ) t; ( void ) n; overflow_hits++; }

/* Занять процессор на ms тиков, не блокируясь. */
static void burn( TickType_t ms ) { TickType_t s = xTaskGetTickCount(); while( ( TickType_t ) ( xTaskGetTickCount() - s ) < ms ) { } }

static SemaphoreHandle_t m1, m2, bin;
static volatile TickType_t t_got;
static volatile UBaseType_t prio_seen;
static QueueHandle_t q;
static volatile int cb_b;

/* Низкая задача: держит ресурс 60 тиков работы. */
static void low_mutex( void * p ) { SemaphoreHandle_t s = p; xSemaphoreTake( s, portMAX_DELAY ); burn( 60 ); xSemaphoreGive( s ); vTaskSuspend( NULL ); }
/* Средняя задача: ресурс ей не нужен, но она занимает процессор 300 тиков. */
static void mid_hog( void * p ) { ( void ) p; burn( 300 ); vTaskSuspend( NULL ); }
/* Высокая задача: записывает в t_got, сколько ждала ресурс. */
static void high_take( void * p ) { SemaphoreHandle_t s = p; TickType_t a = xTaskGetTickCount(); xSemaphoreTake( s, portMAX_DELAY ); t_got = xTaskGetTickCount() - a; vTaskSuspend( NULL ); }

/* Инверсия приоритетов: сколько тиков высокая задача ждала ресурс. */
static TickType_t inversion( SemaphoreHandle_t s, UBaseType_t * inherited )
{
    TaskHandle_t l, m, h;
    t_got = 0;
    xTaskCreate( low_mutex, "low", 256, s, 1, &l );
    vTaskDelay( 15 );
    xTaskCreate( high_take, "high", 256, s, 4, &h );
    xTaskCreate( mid_hog, "mid", 256, NULL, 3, &m );
    vTaskDelay( 15 );
    *inherited = uxTaskPriorityGet( l );
    vTaskDelay( 600 );
    vTaskDelete( l ); vTaskDelete( m ); vTaskDelete( h );
    return t_got;
}

/* Держит два мьютекса; записывает в prio_seen свой приоритет после отдачи того, которого ждут. */
static void two_mutex( void * p )
{
    ( void ) p;
    xSemaphoreTake( m1, portMAX_DELAY ); xSemaphoreTake( m2, portMAX_DELAY );
    vTaskDelay( 30 );               /* за это время высокая встаёт на m1 */
    xSemaphoreGive( m1 );           /* освободили то, чего ждали, но m2 ещё у нас */
    prio_seen = uxTaskPriorityGet( NULL );
    xSemaphoreGive( m2 );
    vTaskSuspend( NULL );
}
/* Обратный вызов таймера с ошибкой: блокирует задачу таймеров на 200 тиков. cbB считает свои вызовы. */
static void cbA( TimerHandle_t t ) { ( void ) t; vTaskDelay( 200 ); }
static void cbB( TimerHandle_t t ) { ( void ) t; cb_b++; }
/* Три уведомления подряд до того, как получатель успел проснуться. */
static void sender( void * p ) { ( void ) p; vTaskDelay( 5 ); xTaskNotifyGive( ( TaskHandle_t ) p ); xTaskNotifyGive( ( TaskHandle_t ) p ); xTaskNotifyGive( ( TaskHandle_t ) p ); vTaskSuspend( NULL ); }
/* Удаляет сама себя; hog не отдаёт процессор задаче idle; sleeper часто переключается (проверка стека). */
static void suicide( void * p ) { ( void ) p; vTaskDelete( NULL ); }
static void hog( void * p ) { ( void ) p; for( ; ; ) { } }
static void sleeper( void * p ) { ( void ) p; for( ; ; ) vTaskDelay( 3 ); }

/* Все опыты подряд; завершает процесс кодом 0 или 1. */
static void claims( void * p )
{
    UBaseType_t inh; TickType_t w; TaskHandle_t h, h2; uint32_t v; size_t a, b, c; BaseType_t r, r2, r3; int i;
    TimerHandle_t ta, tb; uint32_t * st; TaskStatus_t ts;
    ( void ) p;
    printf( "kernel %s\n", tskKERNEL_VERSION_NUMBER );

    w = pdMS_TO_TICKS( 5000000UL ); printf( "pdMS_TO_TICKS(5000000) = %lu\n", ( unsigned long ) w );
#if tskKERNEL_VERSION_MAJOR < 11
    CHECK( w == ( TickType_t ) ( ( uint32_t ) ( 5000000UL * 1000UL ) / 1000UL ) && w != 5000000UL, "V10: pdMS_TO_TICKS 32-bit wraps" );
#else
    CHECK( w == 5000000UL, "V11: pdMS_TO_TICKS 64-bit ok" );
#endif

    m1 = xSemaphoreCreateMutex(); m2 = xSemaphoreCreateMutex(); bin = xSemaphoreCreateBinary(); xSemaphoreGive( bin );
    w = inversion( m1, &inh ); printf( "mutex: high waited %lu, low prio %lu\n", ( unsigned long ) w, ( unsigned long ) inh );
    CHECK( inh == 4 && w < 150, "mutex inherits priority" );
    w = inversion( bin, &inh ); printf( "binary: high waited %lu, low prio %lu\n", ( unsigned long ) w, ( unsigned long ) inh );
    CHECK( inh == 1 && w > 250, "binary semaphore: no inheritance, inversion" );

    vSemaphoreDelete( m1 ); m1 = xSemaphoreCreateMutex();
    xTaskCreate( two_mutex, "two", 256, NULL, 1, &h ); vTaskDelay( 10 );
    xTaskCreate( high_take, "high", 256, m1, 4, &h2 ); vTaskDelay( 100 );
    printf( "prio after giving awaited mutex while holding another: %lu, finally %lu\n", ( unsigned long ) prio_seen, ( unsigned long ) uxTaskPriorityGet( h ) );
    CHECK( prio_seen == 4 && uxTaskPriorityGet( h ) == 1, "inherited priority is kept until the last mutex" );
    vTaskDelete( h ); vTaskDelete( h2 );

    vSemaphoreDelete( m1 ); m1 = xSemaphoreCreateMutex();
    xSemaphoreTake( m1, 0 ); CHECK( xSemaphoreTake( m1, 20 ) == pdFALSE, "plain mutex taken twice by owner: blocks (self deadlock)" ); xSemaphoreGive( m1 );

    /* отдача мьютекса не держателем */
    assert_hits = 0; xTaskCreate( low_mutex, "low", 256, m1, 1, &h ); vTaskDelay( 10 );
    xSemaphoreGive( m1 ); CHECK( assert_hits > 0 && strstr( assert_file, "tasks.c" ), "mutex given by non-owner: configASSERT in tasks.c" );
    printf( "assert %s:%d\n", assert_file, assert_line ); vTaskDelete( h );
    assert_hits = 0; xSemaphoreGiveFromISR( bin, NULL ); CHECK( assert_hits == 0, "binary FromISR ok" );
    xSemaphoreTake( m2, 0 ); xSemaphoreGiveFromISR( m2, NULL ); CHECK( assert_hits > 0, "mutex FromISR: configASSERT" ); printf( "assert %s:%d\n", assert_file, assert_line );

    /* уведомления и бинарный семафор теряют события */
    xTaskNotifyStateClear( NULL ); ulTaskNotifyTake( pdTRUE, 0 );
    xTaskNotify( xTaskGetCurrentTaskHandle(), 11, eSetValueWithOverwrite ); xTaskNotify( xTaskGetCurrentTaskHandle(), 22, eSetValueWithOverwrite );
    xTaskNotifyWait( 0, 0xffffffff, &v, 0 ); r = xTaskNotifyWait( 0, 0, NULL, 0 ); CHECK( v == 22 && r == pdFALSE, "overwrite notification loses the first value silently" );
    r = xTaskNotify( xTaskGetCurrentTaskHandle(), 11, eSetValueWithoutOverwrite ); r2 = xTaskNotify( xTaskGetCurrentTaskHandle(), 22, eSetValueWithoutOverwrite );
    xTaskNotifyWait( 0, 0xffffffff, &v, 0 ); CHECK( r == pdPASS && r2 == pdFAIL && v == 11, "without overwrite: second returns pdFAIL" );
    ulTaskNotifyTake( pdTRUE, 0 );
    xTaskCreate( sender, "snd", 256, xTaskGetCurrentTaskHandle(), 7, &h );
    v = ulTaskNotifyTake( pdTRUE, 100 ); r = ulTaskNotifyTake( pdTRUE, 20 ); printf( "3 gives, take(pdTRUE) = %lu then %ld\n", ( unsigned long ) v, ( long ) r );
    CHECK( v == 3 && r == 0, "ulTaskNotifyTake(pdTRUE) collapses 3 events into one wakeup, count in return value" ); vTaskDelete( h );
    xSemaphoreTake( bin, 0 ); r = xSemaphoreGive( bin ); r2 = xSemaphoreGive( bin ); r3 = xSemaphoreTake( bin, 0 ); i = xSemaphoreTake( bin, 0 );
    CHECK( r == pdTRUE && r2 == pdFALSE && r3 == pdTRUE && i == pdFALSE, "binary semaphore: second give lost" );

    /* блокировка в обратном вызове таймера */
    ta = xTimerCreate( "A", 20, pdFALSE, NULL, cbA ); tb = xTimerCreate( "B", 10, pdTRUE, NULL, cbB );
    xTimerStart( tb, 10 ); vTaskDelay( 105 ); i = cb_b; xTimerStart( ta, 10 ); vTaskDelay( 30 ); cb_b = 0; vTaskDelay( 150 );
    printf( "timer B: %d calls in 105 ticks alone, %d in 150 ticks while A blocks\n", i, cb_b );
    CHECK( i >= 8 && cb_b == 0, "blocking timer callback stops all timers" );
    vTaskDelay( 150 ); printf( "timer B after A returned: %d calls\n", cb_b ); xTimerDelete( ta, 10 ); xTimerDelete( tb, 10 );

    /* период vTaskDelay против xTaskDelayUntil */
    { TickType_t s = xTaskGetTickCount(), lw; for( i = 0; i < 10; i++ ) { burn( 5 ); vTaskDelay( 10 ); } w = xTaskGetTickCount() - s;
      s = lw = xTaskGetTickCount(); for( i = 0; i < 10; i++ ) { burn( 5 ); vTaskDelayUntil( &lw, 10 ); }
      printf( "10 periods of 10 with 5 of work: vTaskDelay %lu, DelayUntil %lu\n", ( unsigned long ) w, ( unsigned long ) ( xTaskGetTickCount() - s ) );
      CHECK( w >= 145 && ( xTaskGetTickCount() - s ) <= 105, "vTaskDelay period = work + delay" );
      lw = xTaskGetTickCount(); burn( 35 ); r = xTaskDelayUntil( &lw, 10 ); r2 = xTaskDelayUntil( &lw, 10 ); r3 = xTaskDelayUntil( &lw, 10 ); i = xTaskDelayUntil( &lw, 10 );
      printf( "late: %ld %ld %ld then %d\n", ( long ) r, ( long ) r2, ( long ) r3, i );
      CHECK( !r && !r2 && !r3 && i, "missed periods run back to back, xTaskDelayUntil returns pdFALSE" ); }

    /* удаление: память возвращает idle */
    vTaskDelay( 30 ); a = xPortGetFreeHeapSize();
    xTaskCreate( hog, "hog", 256, NULL, 1, &h2 );
    xTaskCreate( suicide, "die", 256, NULL, 2, NULL ); vTaskDelay( 50 ); b = xPortGetFreeHeapSize();
    vTaskDelete( h2 ); vTaskDelay( 50 ); c = xPortGetFreeHeapSize();
    printf( "heap before %u, idle starved %u, after idle %u\n", ( unsigned ) a, ( unsigned ) b, ( unsigned ) c );
    CHECK( c == a && ( a - b ) > 256 * sizeof( StackType_t ) * 2, "self-deleted task memory is not freed while idle starves" );

    /* заливка стека: метод 2 и перепрыгивание */
    xTaskCreate( sleeper, "slp", 200, NULL, 2, &h ); vTaskDelay( 10 );
    vTaskGetInfo( h, &ts, pdTRUE, eInvalid ); st = ( uint32_t * ) ts.pxStackBase;
    i = ( int ) uxTaskGetStackHighWaterMark( h ); printf( "high water mark of 200-word stack: %d (StackType_t = %u bytes)\n", i, ( unsigned ) sizeof( StackType_t ) );
    CHECK( i > 100 && i < 200, "high water mark is in StackType_t units" );
    st[ 50 ] = 0; i = ( int ) uxTaskGetStackHighWaterMark( h ); CHECK( i == 50, "mark counts untouched fill from the bottom" );
    st[ 50 ] = 0xa5a5a5a5; i = ( int ) uxTaskGetStackHighWaterMark( h ); CHECK( i > 50, "data equal to the fill is not seen" );
    overflow_hits = 0; st[ 4 ] = 0; vTaskDelay( 20 ); CHECK( overflow_hits == 0, "method 2: word 4 from the bottom is not checked (16 bytes only)" );
    { uint32_t sv = st[ -3 ]; overflow_hits = 0; st[ -3 ] = ~sv; vTaskDelay( 20 ); st[ -3 ] = sv; CHECK( overflow_hits == 0, "method 2: write below the stack with intact canary is missed" ); }
    st[ 3 ] = 0; vTaskDelay( 20 ); i = overflow_hits; CHECK( i > 0, "method 2: canary word 3 changed -> hook" ); st[ 3 ] = 0xa5a5a5a5;
    vTaskDelete( h );

    printf( "%s: %d failed\n", fails ? "RESULT FAIL" : "RESULT OK", fails ); fflush( stdout );
    exit( fails ? 1 : 0 );
}

/* ---- сцена для gdb ---- */
static EventGroupHandle_t eg;
static QueueHandle_t qfull;
/* Задачи сцены: MutA и MutB берут два мьютекса в разном порядке, Third ждёт за ними, остальные - по одному виду ожидания. */
static void t_mutA( void * p ) { ( void ) p; xSemaphoreTake( m1, portMAX_DELAY ); vTaskDelay( 10 ); xSemaphoreTake( m2, portMAX_DELAY ); for( ; ; ) { } }
static void t_mutB( void * p ) { ( void ) p; xSemaphoreTake( m2, portMAX_DELAY ); vTaskDelay( 10 ); xSemaphoreTake( m1, portMAX_DELAY ); for( ; ; ) { } }
static void t_third( void * p ) { ( void ) p; vTaskDelay( 20 ); xSemaphoreTake( m1, 100000 ); for( ; ; ) { } }
static void t_q( void * p ) { char c; ( void ) p; xQueueReceive( q, &c, 100000 ); for( ; ; ) { } }
static void t_qs( void * p ) { char c = 1; ( void ) p; xQueueSend( qfull, &c, portMAX_DELAY ); xQueueSend( qfull, &c, portMAX_DELAY ); for( ; ; ) { } }
static void t_notif( void * p ) { ( void ) p; ulTaskNotifyTakeIndexed( 2, pdTRUE, portMAX_DELAY ); for( ; ; ) { } }
static void t_eg( void * p ) { ( void ) p; xEventGroupWaitBits( eg, 1, pdTRUE, pdTRUE, portMAX_DELAY ); for( ; ; ) { } }
static void t_susp( void * p ) { ( void ) p; vTaskSuspend( NULL ); for( ; ; ) { } }
static void t_pend( void * p ) { ( void ) p; xSemaphoreTake( bin, portMAX_DELAY ); for( ; ; ) { } }
static void t_delay( void * p ) { ( void ) p; for( ; ; ) vTaskDelay( 100000 ); }

/* Точка останова отладчика. */
void __attribute__( ( noinline ) ) scene_ready( void ) { __asm__ volatile ( "" ); }

/* Строит сцену при остановленном планировщике, чтобы эталон и снимок gdb относились к одному моменту. */
static void scene_task( void * p )
{
    static TaskStatus_t s[ 32 ]; UBaseType_t n, i; TaskHandle_t h, pend;
    ( void ) p;
    bin = xSemaphoreCreateBinary(); m1 = xSemaphoreCreateMutex(); m2 = xSemaphoreCreateMutex(); q = xQueueCreate( 4, 1 ); qfull = xQueueCreate( 1, 1 ); eg = xEventGroupCreate();
    xTaskCreate( t_mutA, "MutA", 200, NULL, 2, NULL ); xTaskCreate( t_mutB, "MutB", 210, NULL, 3, NULL );
    xTaskCreate( t_third, "Third", 220, NULL, 4, NULL );
    xTaskCreate( t_q, "QRecv", 230, NULL, 2, NULL ); xTaskCreate( t_qs, "QSend", 240, NULL, 2, NULL );
    xTaskCreate( t_notif, "Notif", 250, NULL, 2, NULL ); xTaskCreate( t_eg, "Evt", 260, NULL, 2, NULL );
    xTaskCreate( t_susp, "Susp", 270, NULL, 2, NULL ); xTaskCreate( t_delay, "Delay", 280, NULL, 2, &h );
    xTaskCreate( t_pend, "Pend", 285, NULL, 2, &pend );
    vTaskDelay( 60 );
    xTaskCreate( hog, "Hog", 300, NULL, 1, NULL );
    xTaskCreate( suicide, "Dead", 290, NULL, 5, NULL );
    vTaskDelay( 30 );
    /* след глубокого вызова: три байта выше слова 40, проверка побайтного хвоста */
    vTaskGetInfo( h, s, pdTRUE, eInvalid ); ( ( unsigned char * ) s[ 0 ].pxStackBase )[ 163 ] = 0;
    vTaskSuspendAll();
    /* Pend разбужена при остановленном планировщике и попадает в xPendingReadyList. Её состояние берём из eTaskGetState():
     * в V11 она смотрит этот список; V10 отвечает «ждёт». */
    xSemaphoreGiveFromISR( bin, NULL );
    n = uxTaskGetSystemState( s, 32, NULL );
    for( i = 0; i < n; i++ ) if( s[ i ].xHandle == pend ) s[ i ].eCurrentState = eTaskGetState( pend );
    for( i = 0; i < n; i++ )
        printf( "REF %s %d %lu %lu %lu\n", s[ i ].pcTaskName, ( int ) s[ i ].eCurrentState, ( unsigned long ) s[ i ].uxCurrentPriority, ( unsigned long ) s[ i ].uxBasePriority, ( unsigned long ) ( s[ i ].usStackHighWaterMark * sizeof( StackType_t ) ) );
    fflush( stdout );
    scene_ready();
    exit( 0 );
}

/* Ещё одна точка: до запуска планировщика. */
void __attribute__( ( noinline ) ) before_start( void ) { __asm__ volatile ( "" ); }

/* Разбирает режим, создаёт первую задачу и запускает планировщик; код 3 - планировщик вернул управление. */
int main( int argc, char ** argv )
{
    scene = argc > 1 && !strcmp( argv[ 1 ], "scene" );
    setvbuf( stdout, NULL, _IONBF, 0 );
    before_start();
    xTaskCreate( scene ? scene_task : claims, scene ? "Scene" : "Claims", 1024, NULL, 5, NULL );
    vTaskStartScheduler();
    return 3;
}
