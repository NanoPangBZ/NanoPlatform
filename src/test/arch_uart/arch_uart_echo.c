#include "arch/arch_uart.h"
#include "framework/nano_function_gruop.h"
#include "framework/nano_polling_pool.h"
#include <stddef.h>
#include <stdatomic.h>

#define TEST_ARCH_UART_PORT     0
#define TEST_ARCH_UART_BAUDRATE 115200
#define ECHO_QUEUE_SIZE         1024U
#define ECHO_SEND_SIZE          256U

static uint8_t receive_byte;
static uint8_t receive_queue[ECHO_QUEUE_SIZE];
static uint8_t send_buffer[ECHO_SEND_SIZE];
/* The RX interrupt produces bytes and the polling task consumes them. */
static _Atomic uint32_t receive_head;
static _Atomic uint32_t receive_tail;
static _Atomic uint8_t send_busy;
static uint32_t pending_send_len;
/* The caller controls queue capacity. A full queue drops new bytes. */
static volatile uint32_t dropped_bytes;

static void uart_echo_receive_callback( void* ctx , uint8_t* trans_buf , uint32_t trans_len )
{
    (void)ctx;
    for( uint32_t i = 0; i < trans_len; i++ )
    {
        uint32_t head = atomic_load_explicit( &receive_head , memory_order_relaxed );
        uint32_t next = (head + 1U) % ECHO_QUEUE_SIZE;
        if( next == atomic_load_explicit( &receive_tail , memory_order_acquire ) )
        {
            dropped_bytes++;
            continue;
        }
        receive_queue[head] = trans_buf[i];
        atomic_store_explicit( &receive_head , next , memory_order_release );
    }
    arch_uart_receive_non_block( TEST_ARCH_UART_PORT , &receive_byte , 1 , uart_echo_receive_callback , NULL );
}

static void uart_echo_send_callback( void* ctx , uint8_t* trans_buf , uint32_t trans_len )
{
    (void)ctx;
    (void)trans_buf;
    (void)trans_len;
    atomic_store_explicit( &send_busy , 0 , memory_order_release );
}

static void uart_echo_polling_task( void* ctx )
{
    (void)ctx;
    if( atomic_load_explicit( &send_busy , memory_order_acquire ) )
    {
        return;
    }
    if( pending_send_len == 0U )
    {
        uint32_t tail = atomic_load_explicit( &receive_tail , memory_order_relaxed );
        uint32_t head = atomic_load_explicit( &receive_head , memory_order_acquire );
        while( tail != head && pending_send_len < sizeof(send_buffer) )
        {
            send_buffer[pending_send_len++] = receive_queue[tail];
            tail = (tail + 1U) % ECHO_QUEUE_SIZE;
        }
        atomic_store_explicit( &receive_tail , tail , memory_order_release );
    }
    if( pending_send_len != 0U )
    {
        /* Keep the DMA buffer unchanged until the send callback completes. */
        atomic_store_explicit( &send_busy , 1 , memory_order_release );
        if( arch_uart_send_non_block( TEST_ARCH_UART_PORT , send_buffer , pending_send_len , uart_echo_send_callback , NULL ) == pending_send_len )
        {
            pending_send_len = 0U;
        }
        else
        {
            atomic_store_explicit( &send_busy , 0 , memory_order_release );
        }
    }
}

static int uart_echo_init( void* args )
{
    (void)args;
    nano_polling_task_desc_t desc = {
        .name = "uart_echo",
        .user_ctx = NULL,
        .polling_func = uart_echo_polling_task,
        .freq_hz = 100,
        .start_before_create = 1,
        .attr = NANO_POLLING_TASK_ATTR_DEFAULT
    };
    if( nano_polling_task_create( &desc ) == NULL )
    {
        return -1;
    }
    arch_uart_init( TEST_ARCH_UART_PORT , TEST_ARCH_UART_BAUDRATE );
    return arch_uart_receive_non_block( TEST_ARCH_UART_PORT , &receive_byte , 1 , uart_echo_receive_callback , NULL ) == 1U ? 0 : -1;
}
ADD_NANO_FUNCTION_ITEM( NANO_FUNCTION_GRUOP_APP_INIT , uart_echo_init , 0 );
