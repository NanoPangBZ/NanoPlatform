#include "bsp/bsp_uart.h"
#include "bsp_cfg.h"

#ifdef BSP_UART_MAP_TABLE

#include "arch/arch_uart.h"
#include "framework/nano_ringbuf.h"
#include "framework/nano_list.h"
#include "framework/nano_function_gruop.h"
#include "framework/nano_heap.h"
#include "framework/nano_framework_core.h"
#include <string.h>

#define INFO_LOG( ... )
#define WARN_LOG( ... )
#define ERROR_LOG( ... )

typedef struct bsp_uart_map_t{
    const char* name;
    arch_uart_port_t arch_uart_port;
    uint32_t baud_rate;
    uint16_t send_buffer_size;
    uint16_t write_buffer_size;
    uint16_t read_buffer_size;
}bsp_uart_map_t;

static const bsp_uart_map_t g_bsp_uart_map[] = BSP_UART_MAP_TABLE;

typedef struct bsp_uart_t{
    const bsp_uart_map_t* map;
    uint8_t is_sending;
    uint8_t* send_buffer;
    uint8_t last_recv_byte;
    uint16_t send_buffer_size;
    uint16_t send_buffer_used;
    nano_ringbuf_handle_t write_ringbuf;
    nano_ringbuf_handle_t read_ringbuf;
    uint8_t open_cnt;
}bsp_uart_t;

static list_handle_t g_bsp_uart_ins_list = NULL;

/**
 * @brief 非阻塞接收回调函数
 * @param ctx 上下文指针
 * @param trans_buf 传输缓冲区
 * @param trans_len 传输长度
*/
static void arch_uart_receive_non_block_cb( void* ctx , uint8_t* trans_buf , uint32_t trans_len )
{
    bsp_uart_t* handle = (bsp_uart_t*)ctx;
    nano_ringbuf_write_from_isr( handle->read_ringbuf , trans_buf , trans_len );
    arch_uart_receive_non_block( handle->map->arch_uart_port , &handle->last_recv_byte , 1 , arch_uart_receive_non_block_cb , handle );
}

bsp_uart_handle_t bsp_uart_open( const char* name )
{
    if( name == NULL || g_bsp_uart_ins_list == NULL )
    {
        return NULL;
    }

    bsp_uart_t ins;

    foreach_list( g_bsp_uart_ins_list , ins , bsp_uart_t )
    {
        if( strcmp( ins->map->name , name ) == 0 )
        {
            if( ins->open_cnt == UINT8_MAX )
            {
                WARN_LOG( "uart %s open count overflow" , name );
                return NULL;
            }
            ins->open_cnt++;
            return ins;
        }
    }

    const bsp_uart_map_t* map = NULL;
    for( uint32_t i = 0; i < sizeof(g_bsp_uart_map) / sizeof(bsp_uart_map_t); i++ )
    {
        if( strcmp( g_bsp_uart_map[i].name , name ) == 0 )
        {
            map = &g_bsp_uart_map[i];
            break;
        }
    }

    if( map == NULL )
    {
        WARN_LOG( "uart %s not found" , name );
        return NULL;
    }

    memset( &ins , 0 , sizeof(bsp_uart_t) );
    ins.map = map;
    ins.send_buffer_size = map->send_buffer_size;
    ins.open_cnt = 1;

    ins.write_ringbuf = nano_ringbuf_create( map->write_buffer_size );
    ins.read_ringbuf = nano_ringbuf_create( map->read_buffer_size );
    ins.send_buffer = (uint8_t*)nano_heap_malloc( map->send_buffer_size , NANO_HEAP_ATTR_DEFAULT );
    if( ins.send_buffer == NULL || ins.write_ringbuf == NULL || ins.read_ringbuf == NULL )
    {
        ERROR_LOG( "malloc send buffer failed" );
        goto error_exit;
    }

    bsp_uart_handle_t handle = list_add_element( g_bsp_uart_ins_list , &ins );
    if( handle == NULL )
    {
        ERROR_LOG( "add uart %s failed" , name );
        goto error_exit;
    }

    arch_uart_init( map->arch_uart_port , map->baud_rate );

    // 启动非阻塞接收
    if( arch_uart_receive_non_block( map->arch_uart_port , &handle->last_recv_byte , 1 , arch_uart_receive_non_block_cb , handle ) != 1 )
    {
        ERROR_LOG( "start uart %s receive failed" , name );
        arch_uart_deinit( map->arch_uart_port );
        list_remove_element( g_bsp_uart_ins_list , handle );
        goto error_exit;
    }

    return handle;

error_exit:
    if( ins.send_buffer != NULL ) nano_heap_free( ins.send_buffer );
    if( ins.write_ringbuf != NULL ) nano_ringbuf_destroy( ins.write_ringbuf );
    if( ins.read_ringbuf != NULL ) nano_ringbuf_destroy( ins.read_ringbuf );

    return NULL;
}

void bsp_uart_close( bsp_uart_handle_t handle )
{
    if( handle == NULL || handle->open_cnt == 0 ) return;

    handle->open_cnt--;
    if( handle->open_cnt != 0 ) return;

    // 等待发送结束，避免异步传输继续访问已释放的缓冲区
    bsp_uart_flush( handle );

    nano_framework_enter_critical();
    arch_uart_deinit( handle->map->arch_uart_port );
    nano_ringbuf_destroy( handle->write_ringbuf );
    nano_ringbuf_destroy( handle->read_ringbuf );
    nano_heap_free( handle->send_buffer );
    list_remove_element( g_bsp_uart_ins_list , handle );
    nano_framework_exit_critical();
}

uint32_t bsp_uart_read( bsp_uart_handle_t handle , uint8_t* data , uint32_t len )
{
    if( handle == NULL || data == NULL || len == 0 ) return 0;

    int read_len = nano_ringbuf_read( handle->read_ringbuf , data , len );
    return read_len > 0 ? (uint32_t)read_len : 0;
}

/**
 * @brief 非阻塞发送回调函数
 * @param ctx 上下文指针
 * @param trans_buf 传输缓冲区
 * @param trans_len 传输长度
*/
static void arch_uart_send_non_block_cb( void* ctx , uint8_t* trans_buf , uint32_t trans_len );

/**
 * @brief 启动发送缓冲区中的数据
 * @param handle UART句柄
 * @return 启动成功返回1，失败返回0
 * @note 调用前须进入对应上下文的临界区，失败时保留待发送数据
*/
static uint8_t bsp_uart_start_send( bsp_uart_t* handle )
{
    if( handle->send_buffer_used == 0 ) return 0;

    handle->is_sending = 1;
    if( arch_uart_send_non_block( handle->map->arch_uart_port , handle->send_buffer , handle->send_buffer_used , arch_uart_send_non_block_cb , handle ) == 0 )
    {
        handle->is_sending = 0;
        return 0;
    }

    return 1;
}

/**
 * @brief 非阻塞发送回调函数
 * @param ctx 上下文指针
 * @param trans_buf 传输缓冲区
 * @param trans_len 传输长度
*/
static void arch_uart_send_non_block_cb( void* ctx , uint8_t* trans_buf , uint32_t trans_len )
{
    (void)trans_buf;
    bsp_uart_t* handle = (bsp_uart_t*)ctx;

    nano_framework_enter_critical_from_isr();

    // 部分发送完成时，先续传当前缓冲区的剩余数据
    if( trans_len < handle->send_buffer_used )
    {
        handle->send_buffer_used -= trans_len;
        memmove( handle->send_buffer , handle->send_buffer + trans_len , handle->send_buffer_used );
    }
    else
    {
        int read_len = nano_ringbuf_read_from_isr( handle->write_ringbuf , handle->send_buffer , handle->send_buffer_size );
        handle->send_buffer_used = read_len > 0 ? (uint16_t)read_len : 0;
    }

    handle->is_sending = 0;
    bsp_uart_start_send( handle );

    nano_framework_exit_critical_from_isr();
}

uint32_t bsp_uart_write( bsp_uart_handle_t handle , const uint8_t* data , uint32_t len )
{
    if( handle == NULL || data == NULL || len == 0 ) return 0;

    nano_framework_enter_critical();

    // 重试上次未能启动的发送，保持数据顺序
    if( !handle->is_sending && handle->send_buffer_used != 0 )
    {
        if( !bsp_uart_start_send( handle ) )
        {
            nano_framework_exit_critical();
            return 0;
        }
    }

    // 正在发送，写入发送缓冲区
    if( handle->is_sending )
    {
        int write_len = nano_ringbuf_write( handle->write_ringbuf , data , len );
        nano_framework_exit_critical();
        return write_len > 0 ? (uint32_t)write_len : 0;
    }

    // 未在发送，启动一次发送，多余数据写入发送缓冲区
    uint32_t send_len = len < handle->send_buffer_size ? len : handle->send_buffer_size;
    memcpy( handle->send_buffer , data , send_len );
    handle->send_buffer_used = send_len;
    if( !bsp_uart_start_send( handle ) )
    {
        handle->send_buffer_used = 0;
        nano_framework_exit_critical();
        return 0;
    }

    uint32_t write_len = 0;
    if( len > send_len )
    {
        int ret = nano_ringbuf_write( handle->write_ringbuf , data + send_len , len - send_len );
        if( ret > 0 ) write_len = (uint32_t)ret;
    }

    nano_framework_exit_critical();
    return send_len + write_len;
}

void bsp_uart_flush( bsp_uart_handle_t handle )
{
    if( handle == NULL ) return;

    while( 1 )
    {
        nano_framework_enter_critical();

        // 回调续传启动失败时，由调用方重新启动
        if( !handle->is_sending )
        {
            if( handle->send_buffer_used == 0 )
            {
                int read_len = nano_ringbuf_read( handle->write_ringbuf , handle->send_buffer , handle->send_buffer_size );
                handle->send_buffer_used = read_len > 0 ? (uint16_t)read_len : 0;
            }

            if( handle->send_buffer_used == 0 )
            {
                nano_framework_exit_critical();
                return;
            }

            bsp_uart_start_send( handle );
        }

        nano_framework_exit_critical();
    }
}

/**
 * @brief 初始化UART组件
 * @param args 初始化参数
 * @return 成功返回0，失败返回-1
*/
static int bsp_uart_init( void* args )
{
    (void)args;
    if( g_bsp_uart_ins_list != NULL ) return 0;

    // 创建BSP_UART实例列表
    g_bsp_uart_ins_list = list_create( sizeof(bsp_uart_t) );
    if( g_bsp_uart_ins_list == NULL )
    {
        ERROR_LOG( "create uart instance list failed" );
        return -1;
    }

    return 0;
}

/**
 * @brief 反初始化UART组件
 * @param args 反初始化参数
 * @return 成功返回0
*/
static int bsp_uart_deinit( void* args )
{
    (void)args;
    if( g_bsp_uart_ins_list == NULL ) return 0;

    // 关闭所有UART，不受重复打开次数影响
    bsp_uart_t* handle;
    while( ( handle = (bsp_uart_t*)list_get_element( g_bsp_uart_ins_list , 0 ) ) != NULL )
    {
        handle->open_cnt = 1;
        bsp_uart_close( handle );
    }

    // 销毁BSP_UART实例列表
    list_destroy( g_bsp_uart_ins_list );
    g_bsp_uart_ins_list = NULL;

    return 0;
}

ADD_NANO_FUNCTION_ITEM( NANO_FUNCTION_GRUOP_BSP_INIT , bsp_uart_init , 0 );
ADD_NANO_FUNCTION_ITEM( NANO_FUNCTION_GRUOP_BSP_DEINIT , bsp_uart_deinit , 0 );

#endif
