#include "bsp/bsp_uart.h"
#include "framework/nano_function_gruop.h"
#include "framework/nano_polling_pool.h"
#include <stddef.h>

#define TEST_BSP_UART_NAME      "dbg"
#define ECHO_BUFFER_SIZE        1024U
#define ECHO_FREQ_HZ            20U

static uint8_t echo_buffer[ECHO_BUFFER_SIZE];
static uint32_t pending_len;
static uint32_t pending_pos;

/**
 * @brief 以20Hz轮询UART，将收到的数据原样回显
 * @param ctx UART句柄
*/
static void bsp_uart_echo_polling_task( void* ctx )
{
    bsp_uart_handle_t handle = (bsp_uart_handle_t)ctx;

    // 上次数据全部提交后，再读取下一批数据
    if( pending_len == 0 )
    {
        pending_len = bsp_uart_read( handle , echo_buffer , sizeof(echo_buffer) );
        pending_pos = 0;
    }

    if( pending_len == 0 ) return;

    // 保留未写入的数据，下个轮询周期继续发送
    uint32_t write_len = bsp_uart_write( handle , echo_buffer + pending_pos , pending_len );
    pending_pos += write_len;
    pending_len -= write_len;
}

/**
 * @brief 初始化BSP UART回显测试
 * @param args 初始化参数
 * @return 成功返回0，失败返回-1
*/
static int bsp_uart_echo_test_init( void* args )
{
    (void)args;

    bsp_uart_handle_t handle = bsp_uart_open( TEST_BSP_UART_NAME );
    if( handle == NULL ) return -1;

    nano_polling_task_desc_t desc = {
        .name = "bsp_uart_echo",
        .user_ctx = handle,
        .polling_func = bsp_uart_echo_polling_task,
        .freq_hz = ECHO_FREQ_HZ,
        .start_before_create = 1,
        .attr = NANO_POLLING_TASK_ATTR_DEFAULT
    };
    if( nano_polling_task_create( &desc ) == NULL )
    {
        bsp_uart_close( handle );
        return -1;
    }

    return 0;
}

ADD_NANO_FUNCTION_ITEM( NANO_FUNCTION_GRUOP_APP_INIT , bsp_uart_echo_test_init , 0 );
