#include "bsp_cfg.h"
#include "arch_cfg.h"
#if defined(BSP_USB_HID_MAP_TABLE) && defined(ARCH_USB_MAP_TABLE)
#include "bsp_usb_descriptor.h"
#include <string.h>

/* Separate boot-capable interfaces; there are no Report IDs. */
static const uint8_t keyboard_report[] = {
    0x05,0x01,0x09,0x06,0xa1,0x01,0x05,0x07,
    0x19,0xe0,0x29,0xe7,0x15,0x00,0x25,0x01,
    0x75,0x01,0x95,0x08,0x81,0x02,
    0x95,0x01,0x75,0x08,0x81,0x01,
    0x95,0x05,0x75,0x01,0x05,0x08,0x19,0x01,0x29,0x05,0x91,0x02,
    0x95,0x01,0x75,0x03,0x91,0x01,
    0x95,0x06,0x75,0x08,0x15,0x00,0x26,0xdd,0x00,
    0x05,0x07,0x19,0x00,0x29,0xdd,0x81,0x00,0xc0
};
static const uint8_t mouse_report[] = {
    0x05,0x01,0x09,0x02,0xa1,0x01,0x09,0x01,0xa1,0x00,
    0x05,0x09,0x19,0x01,0x29,0x03,0x15,0x00,0x25,0x01,
    0x95,0x03,0x75,0x01,0x81,0x02,
    0x95,0x01,0x75,0x05,0x81,0x01,
    0x05,0x01,0x09,0x30,0x09,0x31,0x09,0x38,
    0x15,0x81,0x25,0x7f,0x75,0x08,0x95,0x03,0x81,0x06,0xc0,0xc0
};

const uint8_t *bsp_usb_report_descriptor(uint8_t function, uint16_t *length)
{
    if(function == BSP_HID_KEYBOARD) { *length = sizeof(keyboard_report); return keyboard_report; }
    if(function == BSP_HID_MOUSE) { *length = sizeof(mouse_report); return mouse_report; }
    *length = 0; return NULL;
}

static void le16(uint8_t *p, uint16_t v) { p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); }

/* First version intentionally accepts printable ASCII strings only, then encodes
 * them as UTF-16LE. Reject rather than truncate or emit malformed descriptors. */
static bool make_string(uint8_t *dest, const char *text)
{
    if(text == NULL) return false;
    uint32_t i;
    for(i = 0; i < 32U; ++i) {
        uint8_t ch = (uint8_t)text[i];
        if(ch == 0U) break;
        if(i == 31U || ch < 0x20U || ch > 0x7eU) return false;
        dest[2U + 2U*i] = ch;
    }
    dest[0] = (uint8_t)(2U + 2U*i); dest[1] = 3U;
    return true;
}

bool bsp_usb_descriptors_build(bsp_usb_descriptors_t *d, const bsp_usb_hid_config_t *c)
{
    if(d == NULL || c == NULL || c->name == NULL || c->name[0] == '\0' ||
       c->vid == 0U || c->pid == 0U || (!c->keyboard_enabled && !c->mouse_enabled) ||
       c->report_interval_ms == 0U || c->max_power_ma > 500U ||
       c->queue_capacity < 2U || c->queue_capacity > BSP_HID_QUEUE_MAX) return false;
    memset(d, 0, sizeof(*d));
    d->interface_id[0] = d->interface_id[1] = 0xffU;
    const uint8_t dev[] = {18,1,0,2,0,0,0,64,0,0,0,0,0,0,1,2,3,1};
    memcpy(d->device, dev, sizeof(dev));
    le16(d->device+8, c->vid); le16(d->device+10,c->pid); le16(d->device+12,c->bcd_device);
    const uint8_t config[] = {9,2,0,0,0,1,0,0x80,0};
    memcpy(d->config, config, sizeof(config));
    d->config[7] |= c->self_powered ? 0x40U : 0U;
    d->config[8] = (uint8_t)((c->max_power_ma + 1U) / 2U);
    uint8_t offset = 9;
    for(uint8_t f = 0; f < 2; ++f) {
        if(!(f == 0 ? c->keyboard_enabled : c->mouse_enabled)) continue;
        uint8_t id = d->interface_count++;
        d->interface_id[f] = id;
        const uint8_t itf[] = {9,4,id,0,1,3,1,(uint8_t)(f+1U),0};
        memcpy(d->config+offset,itf,sizeof(itf)); offset += sizeof(itf);
        d->hid_offset[f] = offset;
        uint16_t len;
        (void)bsp_usb_report_descriptor(f,&len);
        uint8_t hid[] = {9,0x21,0x11,0x01,0,1,0x22,0,0};
        le16(hid+7,len); memcpy(d->config+offset,hid,sizeof(hid)); offset += sizeof(hid);
        d->ep_offset[f] = offset;
        const uint8_t ep[] = {7,5,(uint8_t)(0x81U+f),3,8,0,c->report_interval_ms};
        memcpy(d->config+offset,ep,sizeof(ep)); offset += sizeof(ep);
    }
    le16(d->config+2,offset); d->config[4] = d->interface_count;
    d->strings[0][0]=4; d->strings[0][1]=3; d->strings[0][2]=9; d->strings[0][3]=4;
    return make_string(d->strings[1],c->manufacturer) && make_string(d->strings[2],c->product) &&
           make_string(d->strings[3],c->serial);
}
#endif /* BSP_USB_HID_MAP_TABLE && ARCH_USB_MAP_TABLE */
