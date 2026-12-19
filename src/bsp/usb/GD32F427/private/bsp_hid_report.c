#include "bsp_cfg.h"
#include "arch_cfg.h"
#if defined(BSP_USB_HID_MAP_TABLE) && defined(ARCH_USB_MAP_TABLE)
#include "bsp_hid_report.h"
#include <string.h>

bool bsp_hid_key_decode(uint16_t key,uint8_t *usage,uint8_t *modifier)
{
    *usage=0; *modifier=0;
    if(key>=BSP_USB_HID_KEY_LEFT_CTRL && key<=BSP_USB_HID_KEY_RIGHT_GUI) {
        *modifier=(uint8_t)(1U<<(key-BSP_USB_HID_KEY_LEFT_CTRL)); return true;
    }
    if((key>=BSP_USB_HID_KEY_A && key<=BSP_USB_HID_KEY_EXSEL) ||
       (key>=BSP_USB_HID_KEY_KP_00 && key<=BSP_USB_HID_KEY_KP_HEXADECIMAL)) {
        *usage=(uint8_t)key; return true;
    }
    return false;
}

bsp_usb_hid_result_t bsp_hid_key_update(bsp_hid_state_t *s,uint16_t key,bool down)
{
    uint8_t usage,mod;
    if(!bsp_hid_key_decode(key,&usage,&mod)) return BSP_USB_HID_INVALID_ARG;
    if(!usage) {
        if(down) s->modifiers |= mod; else s->modifiers &= (uint8_t)~mod;
        return BSP_USB_HID_OK;
    }
    int free_slot=-1;
    for(uint8_t i=0;i<6;++i) {
        if(s->keys[i]==key) { if(!down) s->keys[i]=0; return BSP_USB_HID_OK; }
        if(s->keys[i]==0) free_slot=i;
    }
    if(!down) return BSP_USB_HID_OK;
    if(free_slot<0) return BSP_USB_HID_BUSY;
    s->keys[free_slot]=key; return BSP_USB_HID_OK;
}

void bsp_hid_keyboard_report(const bsp_hid_state_t *s,uint8_t report[8])
{
    memset(report,0,8); report[0]=s->modifiers;
    for(uint8_t i=0;i<6;++i) if(s->keys[i]) {
        uint8_t usage,mod; (void)bsp_hid_key_decode(s->keys[i],&usage,&mod);
        report[0] |= mod; report[2U+i]=usage;
    }
}
#endif /* BSP_USB_HID_MAP_TABLE && ARCH_USB_MAP_TABLE */
