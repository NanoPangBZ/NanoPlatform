#include "../nano_ringbuf.h"
#include "../nano_heap.h"
#include "framework/nano_framework_core.h"
#include <limits.h>
#include <stddef.h>
#include <string.h>

#define MALLOC(_size) nano_heap_malloc((_size), NANO_HEAP_ATTR_DEFAULT)
#define FREE(_ptr)    nano_heap_free((_ptr))

typedef struct nano_ringbuf_t
{
    uint8_t* buffer;
    uint32_t size;
    uint32_t head;
    uint32_t tail;
    uint32_t used;
} nano_ringbuf_t;

nano_ringbuf_handle_t nano_ringbuf_create(uint32_t size)
{
    if (size == 0)
    {
        return NULL;
    }

    nano_ringbuf_t* ringbuf = (nano_ringbuf_t*)MALLOC(sizeof(nano_ringbuf_t));
    if (ringbuf == NULL)
    {
        return NULL;
    }

    ringbuf->buffer = (uint8_t*)MALLOC(size);
    if (ringbuf->buffer == NULL)
    {
        FREE(ringbuf);
        return NULL;
    }

    ringbuf->size = size;
    ringbuf->head = 0;
    ringbuf->tail = 0;
    ringbuf->used = 0;
    return ringbuf;
}

void nano_ringbuf_destroy(nano_ringbuf_handle_t ringbuf)
{
    if (ringbuf == NULL)
    {
        return;
    }

    if (ringbuf->buffer != NULL)
    {
        FREE(ringbuf->buffer);
    }
    FREE(ringbuf);
}

/**
 * @brief 写入数据到环形缓冲区（可部分写入）
 * @param ringbuf 缓冲区句柄
 * @param data 输入数据
 * @param size 期望写入长度
 * @return 实际写入长度，缓冲区已满返回0
 * @note 调用前须校验参数并进入对应上下文的临界区
 */
static int ringbuf_write(nano_ringbuf_handle_t ringbuf, const uint8_t* data, uint32_t size)
{
    uint32_t free_size = ringbuf->size - ringbuf->used;
    uint32_t write_size = (size > free_size) ? free_size : size;
    if (write_size > INT_MAX)
    {
        write_size = INT_MAX;
    }
    if (write_size == 0)
    {
        return 0;
    }

    uint32_t first_size = ringbuf->size - ringbuf->head;
    if (first_size > write_size)
    {
        first_size = write_size;
    }
    memcpy(ringbuf->buffer + ringbuf->head, data, first_size);

    uint32_t second_size = write_size - first_size;
    if (second_size > 0)
    {
        memcpy(ringbuf->buffer, data + first_size, second_size);
    }

    // 避免容量接近UINT32_MAX时索引相加溢出
    if (write_size >= ringbuf->size - ringbuf->head)
    {
        ringbuf->head = second_size;
    }
    else
    {
        ringbuf->head += write_size;
    }
    ringbuf->used += write_size;
    return (int)write_size;
}

/**
 * @brief 从环形缓冲区读取数据（可部分读取）
 * @param ringbuf 缓冲区句柄
 * @param data 输出缓冲区
 * @param size 期望读取长度
 * @return 实际读取长度，缓冲区为空返回0
 * @note 调用前须校验参数并进入对应上下文的临界区
 */
static int ringbuf_read(nano_ringbuf_handle_t ringbuf, uint8_t* data, uint32_t size)
{
    uint32_t read_size = (size > ringbuf->used) ? ringbuf->used : size;
    if (read_size > INT_MAX)
    {
        read_size = INT_MAX;
    }
    if (read_size == 0)
    {
        return 0;
    }

    uint32_t first_size = ringbuf->size - ringbuf->tail;
    if (first_size > read_size)
    {
        first_size = read_size;
    }
    memcpy(data, ringbuf->buffer + ringbuf->tail, first_size);

    uint32_t second_size = read_size - first_size;
    if (second_size > 0)
    {
        memcpy(data + first_size, ringbuf->buffer, second_size);
    }

    if (read_size >= ringbuf->size - ringbuf->tail)
    {
        ringbuf->tail = second_size;
    }
    else
    {
        ringbuf->tail += read_size;
    }
    ringbuf->used -= read_size;
    return (int)read_size;
}

int nano_ringbuf_write(nano_ringbuf_handle_t ringbuf, const uint8_t* data, uint32_t size)
{
    if (ringbuf == NULL || data == NULL || size == 0)
    {
        return -1;
    }

    nano_framework_enter_critical();
    int written = ringbuf_write(ringbuf, data, size);
    nano_framework_exit_critical();
    return written;
}

int nano_ringbuf_write_from_isr(nano_ringbuf_handle_t ringbuf, const uint8_t* data, uint32_t size)
{
    if (ringbuf == NULL || data == NULL || size == 0)
    {
        return -1;
    }

    nano_framework_enter_critical_from_isr();
    int written = ringbuf_write(ringbuf, data, size);
    nano_framework_exit_critical_from_isr();
    return written;
}

int nano_ringbuf_read(nano_ringbuf_handle_t ringbuf, uint8_t* data, uint32_t size)
{
    if (ringbuf == NULL || data == NULL || size == 0)
    {
        return -1;
    }

    nano_framework_enter_critical();
    int received = ringbuf_read(ringbuf, data, size);
    nano_framework_exit_critical();
    return received;
}

int nano_ringbuf_read_from_isr(nano_ringbuf_handle_t ringbuf, uint8_t* data, uint32_t size)
{
    if (ringbuf == NULL || data == NULL || size == 0)
    {
        return -1;
    }

    nano_framework_enter_critical_from_isr();
    int received = ringbuf_read(ringbuf, data, size);
    nano_framework_exit_critical_from_isr();
    return received;
}

uint8_t nano_ringbuf_is_empty(nano_ringbuf_handle_t ringbuf)
{
    if (ringbuf == NULL)
    {
        return 1;
    }
    return (ringbuf->used == 0) ? 1 : 0;
}

uint8_t nano_ringbuf_is_full(nano_ringbuf_handle_t ringbuf)
{
    if (ringbuf == NULL)
    {
        return 0;
    }
    return (ringbuf->used == ringbuf->size) ? 1 : 0;
}

uint32_t nano_ringbuf_get_size(nano_ringbuf_handle_t ringbuf)
{
    if (ringbuf == NULL)
    {
        return 0;
    }
    return ringbuf->size;
}

uint32_t nano_ringbuf_get_used_size(nano_ringbuf_handle_t ringbuf)
{
    if (ringbuf == NULL)
    {
        return 0;
    }
    return ringbuf->used;
}

uint32_t nano_ringbuf_get_free_size(nano_ringbuf_handle_t ringbuf)
{
    if (ringbuf == NULL)
    {
        return 0;
    }
    return ringbuf->size - ringbuf->used;
}

void nano_ringbuf_clear(nano_ringbuf_handle_t ringbuf)
{
    if (ringbuf == NULL)
    {
        return;
    }
    nano_framework_enter_critical();
    ringbuf->head = 0;
    ringbuf->tail = 0;
    ringbuf->used = 0;
    nano_framework_exit_critical();
}
