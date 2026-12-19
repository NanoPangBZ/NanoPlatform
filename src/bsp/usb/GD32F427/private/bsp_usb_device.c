#include "bsp_cfg.h"
#include "arch_cfg.h"
#if defined(BSP_USB_HID_MAP_TABLE) && defined(ARCH_USB_MAP_TABLE)
#include "bsp_usb_device.h"
#include "arch_usb_port.h"
#include "drv_usb_hw.h"
#include "drv_usbd_int.h"
#include "usbd_enum.h"
#include <string.h>

static bsp_usb_device_t *device(usb_dev *core) { return core->dev.user_data; }
static uint8_t report_length(const bsp_usb_device_t *d, uint8_t f)
{ return f == BSP_HID_KEYBOARD ? 8U : (d->protocol[f] ? 4U : 3U); }

bool bsp_usb_device_ready(const bsp_usb_device_t *d)
{ return d->started && d->core.dev.cur_status == USBD_CONFIGURED && !d->suspended && !d->faulted; }
uint8_t bsp_usb_device_space(const bsp_usb_device_t *d, uint8_t f)
{ return (uint8_t)(d->config->queue_capacity - d->queue[f].count); }
void bsp_usb_device_put(bsp_usb_device_t *d, uint8_t f, const uint8_t report[8])
{
    bsp_usb_report_queue_t *q = &d->queue[f];
    uint8_t tail = (uint8_t)((q->head+q->count) % d->config->queue_capacity);
    memcpy(q->data[tail], report, 8); ++q->count;
}
void bsp_usb_device_kick(bsp_usb_device_t *d, uint8_t f)
{
    if(!bsp_usb_device_ready(d) || d->busy[f] ||
       d->descriptors.interface_id[f] == 0xffU) return;
    bsp_usb_report_queue_t *q = &d->queue[f];
    if(q->count) {
        memcpy(d->tx[f],q->data[q->head],8);
        q->head = (uint8_t)((q->head+1U) % d->config->queue_capacity); --q->count;
    } else if(d->idle[f] && (uint32_t)(d->frame-d->last_frame[f]) >= (uint32_t)d->idle[f]*4U) {
        memcpy(d->tx[f],d->last[f],8);
    } else return;
    d->busy[f] = true;
    (void)usbd_ep_send(&d->core,(uint8_t)(0x81U+f),d->tx[f],report_length(d,f));
}

static void clear_state(bsp_usb_device_t *d)
{
    memset(d->queue,0,sizeof(d->queue));
    memset(d->last,0,sizeof(d->last));
    d->busy[0]=d->busy[1]=false;
    d->leds=0;
    if(d->reset_state) d->reset_state(d->reset_ctx);
}
static void setup_endpoints(bsp_usb_device_t *d)
{
    clear_state(d);
    for(uint8_t f=0;f<2;++f) if(d->descriptors.interface_id[f]!=0xffU) {
        usb_desc_ep ep;
        /* Config records are packed byte streams, never cast unaligned data. */
        memcpy(&ep,d->descriptors.config+d->descriptors.ep_offset[f],sizeof(ep));
        (void)usbd_ep_setup(&d->core,&ep);
        bsp_usb_device_put(d,f,d->last[f]);
    }
}
static bool cancel_endpoints(bsp_usb_device_t *d)
{
    for(uint8_t f=0;f<2;++f) if(d->descriptors.interface_id[f]!=0xffU) {
        if(usbd_ep_clear(&d->core,(uint8_t)(0x81U+f))!=USB_OK) {
            d->faulted=true;
            usb_dev_disconnect(&d->core);
            clear_state(d);
            return false;
        }
    }
    return true;
}
static uint8_t class_init(usb_dev *core,uint8_t config)
{
    (void)config; bsp_usb_device_t *d=device(core);
    d->protocol[0]=d->protocol[1]=1; d->idle[0]=d->idle[1]=0;
    d->suspended=false; setup_endpoints(d); return USBD_OK;
}
static uint8_t class_deinit(usb_dev *core,uint8_t config)
{
    (void)config; bsp_usb_device_t *d=device(core);
    (void)cancel_endpoints(d);
    clear_state(d); return USBD_OK;
}
static uint8_t function_for_interface(const bsp_usb_device_t *d,uint16_t index)
{
    for(uint8_t f=0;f<2;++f)
        if(d->descriptors.interface_id[f]!=0xffU && index==d->descriptors.interface_id[f]) return f;
    return 0xffU;
}

/* Validate all standard requests before upstream tables/endpoint arrays.
 * Vendor/unsupported descriptor requests are rejected, never reuse a previous EP0 buffer. */
int bsp_usb_setup_allowed(usb_dev *core,const usb_req *r)
{
    bsp_usb_device_t *d=device(core);
    uint8_t recipient=r->bmRequestType & 0x1fU;
    uint8_t type=r->bmRequestType & 0x60U;
    bool in=(r->bmRequestType & 0x80U)!=0;
    if(type==USB_REQTYPE_CLASS)
        return recipient==1U && function_for_interface(d,r->wIndex)!=0xffU;
    if(type!=USB_REQTYPE_STRD) return 0;
    if(recipient==1U && function_for_interface(d,r->wIndex)==0xffU) return 0;
    if(recipient==2U) {
        if((r->wIndex & 0xff70U)!=0U) return 0;
        uint8_t ep=(uint8_t)r->wIndex;
        if(ep!=0U && ep!=0x80U && ep!=0x81U && ep!=0x82U) return 0;
        if((ep==0x81U && d->descriptors.interface_id[0]==0xffU) ||
           (ep==0x82U && d->descriptors.interface_id[1]==0xffU)) return 0;
    }
    switch(r->bRequest) {
    case USB_GET_DESCRIPTOR:
        if(!in || (r->wValue & 0xffU)!=0U) {
            /* String descriptor index is the sole nonzero descriptor index. */
            if(!in || recipient!=0U || (r->wValue>>8)!=3U || (r->wValue&0xffU)>=4U) return 0;
        }
        if(recipient==1U) return (r->wValue>>8)==0x21U || (r->wValue>>8)==0x22U;
        if(recipient!=0U) return 0;
        if((r->wValue>>8)==3U) return (r->wValue&0xffU)<4U;
        return r->wIndex==0U && ((r->wValue>>8)==1U || (r->wValue>>8)==2U);
    case USB_GET_STATUS:
        return in && recipient<=2U && r->wValue==0U && r->wLength==2U && (recipient!=0U || r->wIndex==0U);
    case USB_SET_ADDRESS:
        return !in && recipient==0U && r->wIndex==0U && r->wLength==0U && r->wValue<=127U;
    case USB_GET_CONFIGURATION:
        return in && recipient==0U && r->wValue==0U && r->wIndex==0U && r->wLength==1U;
    case USB_SET_CONFIGURATION:
        return !in && recipient==0U && r->wIndex==0U && r->wLength==0U && r->wValue<=1U;
    case USB_GET_INTERFACE:
        return in && recipient==1U && r->wValue==0U && r->wLength==1U;
    case USB_SET_INTERFACE:
        return !in && recipient==1U && r->wValue==0U && r->wLength==0U;
    case USB_SET_FEATURE:
    case USB_CLEAR_FEATURE:
        /* Remote wakeup/test mode are not advertised. Only halt of a real IN EP. */
        return !in && recipient==2U && r->wValue==0U && r->wLength==0U && r->wIndex>=0x81U;
    default: return 0;
    }
}

static uint8_t class_request(usb_dev *core,usb_req *r)
{
    bsp_usb_device_t *d=device(core);
    if(r->bmRequestType==0x02U && r->bRequest==USB_CLEAR_FEATURE &&
       r->wValue==0U && (r->wIndex==0x81U || r->wIndex==0x82U)) {
        uint8_t endpoint_function=(uint8_t)(r->wIndex-0x81U);
        (void)usbd_fifo_flush(core,(uint8_t)r->wIndex);
        /* Retry the interrupted report after the host clears endpoint halt. */
        if(d->busy[endpoint_function])
            (void)usbd_ep_send(core,(uint8_t)r->wIndex,d->tx[endpoint_function],report_length(d,endpoint_function));
        return REQ_SUPP;
    }
    uint8_t f=function_for_interface(d,r->wIndex);
    if(f==0xffU) return REQ_NOTSUPP;
    uint8_t *buf=d->ep0; uint16_t length=0;
    bool in=(r->bmRequestType & 0x80U)!=0;
    if((r->bmRequestType & 0x60U)==USB_REQTYPE_STRD) {
        if(r->bRequest!=USB_GET_DESCRIPTOR || !in) return REQ_NOTSUPP;
        if((r->wValue>>8)==0x22U) {
            const uint8_t *report=bsp_usb_report_descriptor(f,&length);
            core->dev.transc_in[0].xfer_buf=(uint8_t *)report;
        } else if((r->wValue>>8)==0x21U) {
            length=9; core->dev.transc_in[0].xfer_buf=d->descriptors.config+d->descriptors.hid_offset[f];
        } else return REQ_NOTSUPP;
        core->dev.transc_in[0].remain_len=USB_MIN(length,r->wLength); return REQ_SUPP;
    }
    if(core->dev.cur_status!=USBD_CONFIGURED) return REQ_NOTSUPP;
    switch(r->bRequest) {
    case 0x01: /* GET_REPORT, report ID zero */
        if(!in || (r->wValue & 0xffU)!=0U || r->wLength==0U) return REQ_NOTSUPP;
        if((r->wValue>>8)==1U) { length=report_length(d,f); memcpy(buf,d->last[f],length); }
        else if((r->wValue>>8)==2U && f==0U) { length=1; buf[0]=d->leds; }
        else return REQ_NOTSUPP;
        break;
    case 0x02: /* GET_IDLE */
        if(!in || r->wValue!=0U || r->wLength!=1U) return REQ_NOTSUPP;
        buf[0]=d->idle[f]; length=1; break;
    case 0x03: /* GET_PROTOCOL */
        if(!in || r->wValue!=0U || r->wLength!=1U) return REQ_NOTSUPP;
        buf[0]=d->protocol[f]; length=1; break;
    case 0x09: /* SET_REPORT: keyboard LED output, one byte */
        if(in || f!=0U || r->wValue!=0x0200U || r->wLength!=1U) return REQ_NOTSUPP;
        core->dev.transc_out[0].xfer_buf=buf; core->dev.transc_out[0].remain_len=1; return REQ_SUPP;
    case 0x0a: /* SET_IDLE */
        if(in || (r->wValue&0xffU)!=0U || r->wLength!=0U) return REQ_NOTSUPP;
        d->idle[f]=(uint8_t)(r->wValue>>8); d->last_frame[f]=d->frame; return REQ_SUPP;
    case 0x0b: /* SET_PROTOCOL */
        if(in || r->wValue>1U || r->wLength!=0U) return REQ_NOTSUPP;
        /* Discard old-format queued/in-flight reports before switching formats. */
        if(!cancel_endpoints(d)) return REQ_NOTSUPP;
        d->protocol[f]=(uint8_t)r->wValue; setup_endpoints(d); return REQ_SUPP;
    default: return REQ_NOTSUPP;
    }
    core->dev.transc_in[0].xfer_buf=buf;
    core->dev.transc_in[0].remain_len=USB_MIN(length,r->wLength);
    return REQ_SUPP;
}
static uint8_t set_interface(usb_dev *core,usb_req *r)
{ (void)core; (void)r; return REQ_SUPP; }
static uint8_t control_out(usb_dev *core)
{
    bsp_usb_device_t *d=device(core); usb_req *r=&core->dev.control.req;
    if(r->bmRequestType==0x21U && r->bRequest==0x09U && r->wValue==0x0200U &&
       function_for_interface(d,r->wIndex)==0U && usbd_rxcount_get(core,0)==1U) d->leds=d->ep0[0]&0x1fU;
    return USBD_OK;
}
static uint8_t data_in(usb_dev *core,uint8_t ep)
{
    bsp_usb_device_t *d=device(core);
    if(ep<1U || ep>2U) return USBD_FAIL;
    uint8_t f=ep-1U;
    memcpy(d->last[f],d->tx[f],8);
    if(f==1U) memset(d->last[f]+1,0,7); /* Never repeat relative motion on idle. */
    d->last_frame[f]=d->frame; d->busy[f]=false;
    bsp_usb_device_kick(d,f); return USBD_OK;
}
static uint8_t sof(usb_dev *core)
{
    bsp_usb_device_t *d=device(core); ++d->frame;
    bsp_usb_device_kick(d,0); bsp_usb_device_kick(d,1); return USBD_OK;
}
static void interrupt(void *ctx)
{
    bsp_usb_device_t *d=ctx;
    uint32_t flags=usb_coreintr_get(&d->core.regs);
    if(flags & GINTF_RST) { clear_state(d); d->suspended=false; }
    if(flags & GINTF_SP) { clear_state(d); d->suspended=true; }
    /* A resumed endpoint may still hold a pre-suspend buffer. Cancel it before
     * sending neutral state; the driver itself handles the resume status. */
    if((flags & GINTF_WKUPIF) && d->suspended) {
        d->suspended=false;
        if(cancel_endpoints(d)) setup_endpoints(d);
    }
    usbd_isr(&d->core);
}

bool bsp_usb_device_start(bsp_usb_device_t *d,const bsp_usb_hid_config_t *c,
                          void (*reset)(void *),void *ctx)
{
    memset(d,0,sizeof(*d));
    if(!bsp_usb_descriptors_build(&d->descriptors,c)) return false;
    d->config=c; d->reset_state=reset; d->reset_ctx=ctx;
    d->callbacks=(usb_class_core){ .init=class_init,.deinit=class_deinit,.req_proc=class_request,
        .set_intf=set_interface,.ctlx_out=control_out,.data_in=data_in,.SOF=sof };
    for(uint8_t i=0;i<4;++i) d->strings[i]=d->descriptors.strings[i];
    d->descriptor=(usb_desc){ .dev_desc=d->descriptors.device,.config_desc=d->descriptors.config,
        .strings=d->strings };
    d->core.dev.desc=&d->descriptor; d->core.dev.class_core=&d->callbacks; d->core.dev.user_data=d;
    if(!arch_usb_port_open(c->arch_usb_port,interrupt,d)) return false;
    /* Explicit init preserves configured serial strings and lets us set runtime
     * VBUS policy before connecting; upstream usbd_init connects automatically. */
    if(usb_basic_init(&d->core.bp,&d->core.regs,USB_CORE_ENUM_FS)!=USB_OK) goto fail;
    usb_globalint_disable(&d->core.regs);
    if(usb_core_init(d->core.bp,&d->core.regs)!=USB_OK) goto fail;
    usbd_disconnect(&d->core); usb_mdelay(3);
    if(arch_usb_port_vbus_sensing(c->arch_usb_port)) d->core.regs.gr->GCCFG &= ~GCCFG_VBUSIG;
    else d->core.regs.gr->GCCFG |= GCCFG_VBUSIG;
    usb_curmode_set(&d->core.regs,DEVICE_MODE);
    if(usb_devcore_init(&d->core)!=USB_OK) goto fail;
    d->core.dev.pm.power_mode=c->self_powered;
    d->core.dev.cur_status=USBD_DEFAULT;
    d->started=true;
    usb_globalint_enable(&d->core.regs);
    arch_usb_port_irq_enable(c->arch_usb_port);
    usbd_connect(&d->core);
    return true;
fail:
    arch_usb_port_close(c->arch_usb_port); return false;
}
void bsp_usb_device_stop(bsp_usb_device_t *d)
{
    if(!d->started) return;
    uint32_t lock=arch_usb_port_lock();
    d->started=false;
    usb_dev_disconnect(&d->core); usb_globalint_disable(&d->core.regs);
    arch_usb_port_close(d->config->arch_usb_port); clear_state(d);
    arch_usb_port_unlock(lock);
    usb_mdelay(3U);
}
#endif /* BSP_USB_HID_MAP_TABLE && ARCH_USB_MAP_TABLE */
