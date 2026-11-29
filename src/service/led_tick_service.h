#pragma once

#include <stdint.h>

/* 指示灯状态 */
typedef enum led_tick_service_led_status_e{
    LED_TICK_SERVICE_LED_STATUS_NORMAL = 0,
    LED_TICK_SERVICE_LED_STATUS_LOW_POWER = 1,
    LED_TICK_SERVICE_LED_STATUS_EMPTY_POWER = 2,
    LED_TICK_SERVICE_LED_STATUS_WARNING = 3,
    LED_TICK_SERVICE_LED_STATUS_ERROR = 4,
}led_tick_service_led_status_e;
typedef uint8_t led_tick_service_led_status_t;

/* 指示灯通知 */
typedef enum led_tick_service_led_notify_e{
    LED_TICK_SERVICE_LED_NOTIFY_NONE = 0,
    LED_TICK_SERVICE_LED_NOTIFY_PLUG_IN = 1,
    LED_TICK_SERVICE_LED_NOTIFY_PLUG_OUT = 2,
    LED_TICK_SERVICE_LED_NOTIFY_READY_TO_SHUTDOWN = 3,
}led_tick_service_led_notify_e;
typedef uint8_t led_tick_service_led_notify_t;

#ifdef __cplusplus
extern "C"{
#endif

/**
 * @brief 使能Tick LED服务
 * @param enable 是否使能
*/
void led_tick_service_enable( uint8_t enable );

/**
 * @brief 获取Tick LED服务是否使能
 * @return 是否使能
*/
uint8_t led_tick_service_is_enable(void);

/**
 * @brief 设置指示灯状态
 * @param status 指示灯状态
 * @return 是否成功 0:失败 1:成功
*/
uint8_t led_tick_service_set_led_status( led_tick_service_led_status_t status );

/**
 * @brief 发送指示灯通知
 * @param notify 指示灯通知
*/
void led_tick_service_send_notify( led_tick_service_led_notify_t notify );

#ifdef __cplusplus
}
#endif

