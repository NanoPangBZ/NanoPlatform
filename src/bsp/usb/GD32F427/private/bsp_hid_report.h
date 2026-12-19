#pragma once
#include "bsp_hid_internal.h"
typedef struct {
    uint16_t keys[6];
    uint8_t modifiers, buttons;
} bsp_hid_state_t;
bool bsp_hid_key_decode(uint16_t token, uint8_t *usage, uint8_t *modifier);
bsp_usb_hid_result_t bsp_hid_key_update(bsp_hid_state_t *, uint16_t key, bool down);
void bsp_hid_keyboard_report(const bsp_hid_state_t *, uint8_t report[8]);
