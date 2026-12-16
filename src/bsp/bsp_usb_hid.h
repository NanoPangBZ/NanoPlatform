#pragma once

#include <stdint.h>

/* usb hid句柄 */
typedef struct bsp_usb_hid_t* bsp_usb_hid_handle_t;

/* usb hid鼠标按钮 */
typedef enum bsp_usb_hid_mouse_btn_e{
    BSP_USB_HID_MOUSE_BTN_LEFT = 0,
    BSP_USB_HID_MOUSE_BTN_RIGHT = 1,
    BSP_USB_HID_MOUSE_BTN_MIDDLE = 2,
}bsp_usb_hid_mouse_btn_e;
typedef uint16_t bsp_usb_hid_mouse_btn_t;

/* usb hid键盘键值 */
typedef enum bsp_usb_hid_key_e{
    BSP_USB_HID_KEY_ENTER = 0x100, BSP_USB_HID_KEY_ESC, BSP_USB_HID_KEY_BACKSPACE,
} bsp_usb_hid_key_e;
typedef uint16_t bsp_usb_hid_key_t;

/* ==================== 动作类型 ==================== */
typedef enum bsp_usb_hid_action_type_e{
    BSP_HID_ACTIONMOUSE_MOVE,        /* dx, dy */
    BSP_HID_ACTIONMOUSE_WHEEL,       /* delta */
    BSP_HID_ACTIONMOUSE_BUTTON,      /* btn, pressed */
    BSP_HID_ACTIONMOUSE_CLICK,       /* btn：按下+释放 */

    BSP_HID_ACTIONKEY_DOWN,          /* key */
    BSP_HID_ACTIONKEY_UP,            /* key */
    BSP_HID_ACTIONKEY_TAP,           /* key：按下+释放 */
    BSP_HID_ACTIONKEY_TEXT,          /* text：逐字打字 */
    BSP_HID_ACTIONKEY_RELEASE_ALL,

    BSP_HID_ACTIONGAMEPAD,           /* gamepad：整帧状态 */
    BSP_HID_ACTIONGAMEPAD_STICK,     /* right, x, y：增量 */
    BSP_HID_ACTIONGAMEPAD_TRIGGER,   /* right, value：增量 */
    BSP_HID_ACTIONGAMEPAD_BUTTON,    /* btn, pressed：增量 */
    BSP_HID_ACTIONGAMEPAD_DPAD,      /* mask：增量 */
    BSP_HID_ACTIONGAMEPAD_RESET,     /* 全部归中/松开 */
} bsp_usb_hid_action_type_e;
typedef uint16_t bsp_usb_hid_action_type_t;

/* usb hid动作结构体 */
typedef struct bsp_usb_hid_action_t{
    bsp_usb_hid_action_type_t action_type;
    union bsp_usb_hid_action_data_t{
        struct { int16_t dx, dy; }                          mouse_move;
        struct { int8_t  delta; }                           mouse_wheel;
        struct { bsp_usb_hid_mouse_btn_t btn; bool pressed; }   mouse_button;
        struct { bsp_usb_hid_mouse_btn_t btn; }                 mouse_click;

        struct { uint16_t key; }                            key;
        struct { const char* text; }                        key_text;
    } action_data;
} bsp_usb_hid_action_t;

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief 打开usb hid设备
 * @param name 设备名称
 * @return usb hid句柄
*/
bsp_usb_hid_handle_t bsp_usb_hid_open( const char* name );

/**
 * @brief 关闭usb hid设备
 * @param handle usb hid句柄
*/
void bsp_usb_hid_close( bsp_usb_hid_handle_t handle );

/**
 * @brief 执行动作
 * @param handle usb hid句柄
 * @param action 动作指针
*/
void bsp_usb_hid_action( bsp_usb_hid_handle_t handle, bsp_usb_hid_action_t* action );

#ifdef __cplusplus
}
#endif

