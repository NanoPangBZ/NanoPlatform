#pragma once

#include <stdint.h>
#include <stdbool.h>
#include "bsp_usb_hid_keys.h"

/* USB HID 设备句柄 */
typedef struct bsp_usb_hid_t* bsp_usb_hid_handle_t;

/* USB HID 鼠标按钮 */
typedef enum bsp_usb_hid_mouse_btn_e{
    BSP_USB_HID_MOUSE_BTN_LEFT = 0,
    BSP_USB_HID_MOUSE_BTN_RIGHT = 1,
    BSP_USB_HID_MOUSE_BTN_MIDDLE = 2,
}bsp_usb_hid_mouse_btn_e;
typedef uint16_t bsp_usb_hid_mouse_btn_t;

/* USB HID 动作类型 */
typedef enum bsp_usb_hid_action_type_e{
    BSP_HID_ACTIONMOUSE_MOVE,        /* 鼠标相对移动 */
    BSP_HID_ACTIONMOUSE_WHEEL,       /* 鼠标滚轮滚动 */
    BSP_HID_ACTIONMOUSE_BUTTON,      /* 鼠标按钮按下或抬起 */
    BSP_HID_ACTIONMOUSE_CLICK,       /* 单击鼠标按钮 */

    BSP_HID_ACTIONKEY_DOWN,          /* 按下指定键位 */
    BSP_HID_ACTIONKEY_UP,            /* 抬起指定键位 */
    BSP_HID_ACTIONKEY_TAP,           /* 点击指定键位 */
    BSP_HID_ACTIONKEY_RELEASE_ALL = 8, /* 释放全部键盘按键 */

    BSP_HID_ACTIONGAMEPAD,           /* 设置手柄完整状态（预留） */
    BSP_HID_ACTIONGAMEPAD_STICK,     /* 设置手柄摇杆位置（预留） */
    BSP_HID_ACTIONGAMEPAD_TRIGGER,   /* 设置手柄扳机值（预留） */
    BSP_HID_ACTIONGAMEPAD_BUTTON,    /* 设置手柄按钮状态（预留） */
    BSP_HID_ACTIONGAMEPAD_DPAD,      /* 设置手柄方向键状态（预留） */
    BSP_HID_ACTIONGAMEPAD_RESET,     /* 复位手柄状态（预留） */
} bsp_usb_hid_action_type_e;
typedef uint16_t bsp_usb_hid_action_type_t;

/* USB HID 动作及参数 */
typedef struct bsp_usb_hid_action_t{
    bsp_usb_hid_action_type_t action_type;
    union bsp_usb_hid_action_data_t{
        struct { int16_t dx, dy; }                          mouse_move;
        struct { int8_t  delta; }                           mouse_wheel;
        struct { bsp_usb_hid_mouse_btn_t btn; bool pressed; }   mouse_button;
        struct { bsp_usb_hid_mouse_btn_t btn; }                 mouse_click;

        struct { bsp_usb_hid_key_t key; }                     key;
    } action_data;
} bsp_usb_hid_action_t;

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief 打开指定名称的 USB HID 设备
 * @param name 设备名称
 * @return 设备句柄，打开失败时返回 NULL
*/
bsp_usb_hid_handle_t bsp_usb_hid_open( const char* name );

/**
 * @brief 关闭 USB HID 设备
 * @param handle USB HID 设备句柄
*/
void bsp_usb_hid_close( bsp_usb_hid_handle_t handle );

/**
 * @brief 查询 USB HID 设备连接状态
 * @param handle USB HID 设备句柄
 * @return 0：未连接；1：已连接
*/
uint8_t bsp_usb_hid_is_connected( bsp_usb_hid_handle_t handle );

/**
 * @brief 执行 USB HID 动作
 * @param handle USB HID 设备句柄
 * @param action 动作类型及参数
*/
void bsp_usb_hid_action( bsp_usb_hid_handle_t handle, bsp_usb_hid_action_t* action );

#ifdef __cplusplus
}
#endif

