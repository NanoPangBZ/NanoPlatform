#include "target_cfg.h"

#if TARGET_USB_HID_HELLO_TEST_ENABLE
#include <stdbool.h>
#include "bsp/bsp_usb_hid.h"
#include "framework/nano_function_gruop.h"
#include "framework/nano_framework_core.h"
#include "framework/nano_polling_pool.h"
#include <stddef.h>

static bsp_usb_hid_handle_t hid;
static nano_polling_task_handle_t task;
static uint32_t last_submit_ms;
static bool submitted;
static uint8_t position;
static const struct { bsp_usb_hid_key_t key; bool shift; } sequence[] = {
    {BSP_USB_HID_KEY_H,true}, {BSP_USB_HID_KEY_E,false},
    {BSP_USB_HID_KEY_L,false}, {BSP_USB_HID_KEY_L,false},
    {BSP_USB_HID_KEY_O,false}, {BSP_USB_HID_KEY_W,true},
    {BSP_USB_HID_KEY_O,false}, {BSP_USB_HID_KEY_R,false},
    {BSP_USB_HID_KEY_L,false}, {BSP_USB_HID_KEY_D,false},
    {BSP_USB_HID_KEY_1,true},
};

static void hello_poll(void *ctx)
{
    (void)ctx;
    uint32_t now = nano_framework_time_ms();
    uint32_t wait = position == 0 ? 500U : 100U;
    if(submitted && (uint32_t)(now - last_submit_ms) < wait) return;
    bsp_usb_hid_action_t action = {
        .action_type = BSP_HID_ACTIONKEY_DOWN,
        .action_data.key.key = BSP_USB_HID_KEY_LEFT_SHIFT,
    };
    if(sequence[position].shift) bsp_usb_hid_action(hid, &action);
    action.action_type = BSP_HID_ACTIONKEY_TAP;
    action.action_data.key.key = sequence[position].key;
    bsp_usb_hid_action(hid, &action);
    if(sequence[position].shift) {
        action.action_type = BSP_HID_ACTIONKEY_UP;
        action.action_data.key.key = BSP_USB_HID_KEY_LEFT_SHIFT;
        bsp_usb_hid_action(hid, &action);
    }
    position = (uint8_t)((position + 1U) % (sizeof(sequence)/sizeof(sequence[0])));
    last_submit_ms = now;
    submitted = true;
}

static int hello_init(void *ctx)
{
    (void)ctx;
    if(task != NULL) return 0;
    submitted = false;
    position = 0;
    hid = bsp_usb_hid_open(TARGET_USB_HID_HELLO_DEVICE_NAME);
    if(hid == NULL) return 0; /* Disabled/unavailable device: no typing task. */
    nano_polling_task_desc_t desc = {
        .name = "usb_hid_hello", .polling_func = hello_poll,
        .freq_hz = 100, .start_before_create = 1,
        .attr = NANO_POLLING_TASK_ATTR_DEFAULT,
    };
    task = nano_polling_task_create(&desc);
    if(task == NULL) {
        bsp_usb_hid_close(hid);
        hid = NULL;
        return -1;
    }
    return 0;
}

static int hello_deinit(void *ctx)
{
    (void)ctx;
    if(task != NULL) {
        nano_polling_task_stop(task);
        nano_polling_task_destroy(task);
        task = NULL;
    }
    if(hid != NULL) {
        bsp_usb_hid_close(hid);
        hid = NULL;
    }
    submitted = false;
    position = 0;
    return 0;
}

ADD_NANO_FUNCTION_ITEM(NANO_FUNCTION_GRUOP_APP_INIT, hello_init, 1);
ADD_NANO_FUNCTION_ITEM(NANO_FUNCTION_GRUOP_APP_DEINIT, hello_deinit, 0);
#endif
