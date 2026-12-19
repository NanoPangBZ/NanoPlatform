#include "private/bsp_hid_internal.h"
#include "bsp_cfg.h"
#include "arch_cfg.h"
#include <stddef.h>

#if defined(BSP_USB_HID_MAP_TABLE) && defined(ARCH_USB_MAP_TABLE)
#if !defined(GD32F427)
#error "USB HID maps require a GD32F427 target"
#endif
#include "private/bsp_usb_device.h"
#include "private/bsp_hid_report.h"
#include "arch_usb_port.h"
#include "framework/nano_function_gruop.h"
#include "framework/nano_polling_pool.h"
#include "framework/nano_framework_core.h"
#include <string.h>

static const bsp_usb_hid_config_t configs[] = BSP_USB_HID_MAP_TABLE;
#define DEVICE_COUNT (sizeof(configs)/sizeof(configs[0]))
struct bsp_usb_hid_t {
    bsp_usb_device_t usb;
    bsp_hid_state_t state;
    uint8_t references;
    bool managed;
    nano_polling_task_handle_t poll_task;
    bsp_usb_hid_action_t pending[BSP_HID_QUEUE_MAX];
    uint8_t pending_head, pending_count;
    bool release_pending;
    uint32_t last_recover_ms;
    bsp_usb_hid_result_t last_result;
};
static struct bsp_usb_hid_t instances[DEVICE_COUNT];
static void hid_poll(void *ctx);
static int shutdown(void *args);
static bool initialized;

static bool valid_instance(bsp_usb_hid_handle_t h)
{
    for(uint32_t i=0;i<DEVICE_COUNT;++i) if(h==&instances[i]) return h->managed;
    return false;
}

static bool valid_handle(bsp_usb_hid_handle_t h)
{
    return valid_instance(h) && h->references!=0U;
}
static void state_reset(void *ctx)
{
    bsp_usb_hid_handle_t h=ctx;
    memset(&h->state,0,sizeof(h->state));
    h->pending_head=0; h->pending_count=0; h->release_pending=false;
}

static int initialize(void *args)
{
    (void)args;
    if(initialized) return 0;
    for(uint32_t i=0;i<DEVICE_COUNT;++i) {
        if(configs[i].name==NULL) return -1;
        for(uint32_t j=0;j<i;++j)
            if(strcmp(configs[i].name,configs[j].name)==0 || configs[i].arch_usb_port==configs[j].arch_usb_port)
                return -1;
        if(!bsp_usb_descriptors_build(&instances[i].usb.descriptors,&configs[i]))
            return -1;
    }
    for(uint32_t i=0;i<DEVICE_COUNT;++i) {
        bsp_usb_hid_handle_t h=&instances[i];
        memset(h,0,sizeof(*h));
        nano_polling_task_desc_t task_desc={ .name="bsp_usb_hid", .user_ctx=h,
            .polling_func=hid_poll, .freq_hz=1000, .start_before_create=0,
            .attr=NANO_POLLING_TASK_ATTR_DEFAULT };
        h->poll_task=nano_polling_task_create(&task_desc);
        if(!h->poll_task || !bsp_usb_device_start(&h->usb,&configs[i],state_reset,h)) {
            (void)shutdown(NULL); return -1;
        }
        h->managed=true;
        nano_polling_task_start(h->poll_task);
    }
    initialized=true;
    return 0;
}
ADD_NANO_FUNCTION_ITEM(NANO_FUNCTION_GRUOP_BSP_INIT,initialize,3);

static bsp_usb_hid_result_t hid_open_impl(const char *name,bsp_usb_hid_handle_t *out)
{
    if(out==NULL) return BSP_USB_HID_INVALID_ARG;
    *out=NULL;
    if(name==NULL || __get_IPSR()!=0U) return BSP_USB_HID_INVALID_ARG;
    for(uint32_t i=0;i<DEVICE_COUNT;++i) if(configs[i].name && strcmp(name,configs[i].name)==0) {
        bsp_usb_hid_handle_t h=&instances[i];
        if(!initialized || !h->managed) return BSP_USB_HID_NOT_READY;
        if(h->references==UINT8_MAX) return BSP_USB_HID_BUSY;
        ++h->references; *out=h; return BSP_USB_HID_OK;
    }
    return BSP_USB_HID_INVALID_ARG;
}
bsp_usb_hid_handle_t bsp_usb_hid_open(const char *name)
{
    bsp_usb_hid_handle_t out=NULL; (void)hid_open_impl(name,&out); return out;
}
void bsp_usb_hid_close(bsp_usb_hid_handle_t h)
{
    if(__get_IPSR()!=0U) return;
    uint32_t lock=arch_usb_port_lock();
    if(valid_handle(h) && --h->references==0U) {
        state_reset(h);
        memset(h->usb.queue,0,sizeof(h->usb.queue));
        h->release_pending=true;
    }
    arch_usb_port_unlock(lock);
}
static bool hid_is_ready(bsp_usb_hid_handle_t h)
{
    uint32_t lock=arch_usb_port_lock();
    bool ready=valid_handle(h) && bsp_usb_device_ready(&h->usb);
    arch_usb_port_unlock(lock); return ready;
}

uint8_t bsp_usb_hid_is_connected(bsp_usb_hid_handle_t h)
{
    return hid_is_ready(h) ? 1U : 0U;
}

static bsp_usb_hid_result_t keyboard_action(bsp_usb_hid_handle_t h,const bsp_usb_hid_action_t *a)
{
    if(!h->usb.config->keyboard_enabled) return BSP_USB_HID_UNSUPPORTED;
    uint8_t reports[2][8]; uint8_t count=1;
    bsp_hid_state_t next=h->state;
    bsp_usb_hid_result_t result=BSP_USB_HID_OK;
    switch(a->action_type) {
    case BSP_HID_ACTIONKEY_DOWN: result=bsp_hid_key_update(&next,a->action_data.key.key,true); break;
    case BSP_HID_ACTIONKEY_UP: result=bsp_hid_key_update(&next,a->action_data.key.key,false); break;
    case BSP_HID_ACTIONKEY_TAP:
        result=bsp_hid_key_update(&next,a->action_data.key.key,true);
        if(result!=BSP_USB_HID_OK) return result;
        bsp_hid_keyboard_report(&next,reports[0]);
        bsp_hid_keyboard_report(&h->state,reports[1]);
        if(memcmp(reports[0],reports[1],8)==0) return BSP_USB_HID_BUSY;
        next=h->state; count=2; break;
    case BSP_HID_ACTIONKEY_RELEASE_ALL: memset(next.keys,0,sizeof(next.keys)); next.modifiers=0; break;
    default: return BSP_USB_HID_UNSUPPORTED;
    }
    if(result!=BSP_USB_HID_OK) return result;
    if(count==1) bsp_hid_keyboard_report(&next,reports[0]);
    if(bsp_usb_device_space(&h->usb,0)<count) return BSP_USB_HID_RETRY;
    for(uint8_t i=0;i<count;++i) bsp_usb_device_put(&h->usb,0,reports[i]);
    h->state=next; bsp_usb_device_kick(&h->usb,0); return BSP_USB_HID_OK;
}
static int16_t segment(int16_t v) { return v>127 ? 127 : (v< -127 ? -127 : v); }
static bsp_usb_hid_result_t mouse_action(bsp_usb_hid_handle_t h,const bsp_usb_hid_action_t *a)
{
    if(!h->usb.config->mouse_enabled) return BSP_USB_HID_UNSUPPORTED;
    uint8_t buttons=h->state.buttons, count=1;
    int16_t dx=0,dy=0,wheel=0; bool click=false;
    switch(a->action_type) {
    case BSP_HID_ACTIONMOUSE_MOVE: dx=a->action_data.mouse_move.dx; dy=a->action_data.mouse_move.dy; break;
    case BSP_HID_ACTIONMOUSE_WHEEL:
        if(h->usb.protocol[1]==0) return BSP_USB_HID_UNSUPPORTED;
        wheel=a->action_data.mouse_wheel.delta; break;
    case BSP_HID_ACTIONMOUSE_BUTTON:
        if(a->action_data.mouse_button.btn>2U) return BSP_USB_HID_INVALID_ARG;
        if(a->action_data.mouse_button.pressed) buttons |= (uint8_t)(1U<<a->action_data.mouse_button.btn);
        else buttons &= (uint8_t)~(1U<<a->action_data.mouse_button.btn);
        break;
    case BSP_HID_ACTIONMOUSE_CLICK:
        if(a->action_data.mouse_click.btn>2U) return BSP_USB_HID_INVALID_ARG;
        if(buttons & (1U<<a->action_data.mouse_click.btn)) return BSP_USB_HID_BUSY;
        buttons |= (uint8_t)(1U<<a->action_data.mouse_click.btn); click=true; count=2; break;
    default: return BSP_USB_HID_UNSUPPORTED;
    }
    int32_t max=dx<0 ? -(int32_t)dx : dx;
    int32_t y=dy<0 ? -(int32_t)dy : dy;
    int32_t w=wheel<0 ? -(int32_t)wheel : wheel;
    if(y>max) max=y;
    if(w>max) max=w;
    uint32_t parts=max ? (uint32_t)(max+126)/127U : count;
    if(parts>h->usb.config->queue_capacity) return BSP_USB_HID_INVALID_ARG;
    if(parts>bsp_usb_device_space(&h->usb,1)) return BSP_USB_HID_RETRY;
    for(uint32_t i=0;i<parts;++i) {
        int16_t xpart=segment(dx),ypart=segment(dy),wpart=segment(wheel);
        uint8_t report[8]={buttons,(uint8_t)xpart,(uint8_t)ypart,(uint8_t)wpart,0,0,0,0};
        if(click && i==1U) report[0]=h->state.buttons;
        bsp_usb_device_put(&h->usb,1,report); dx-=xpart; dy-=ypart; wheel-=wpart;
    }
    if(!click) h->state.buttons=buttons;
    bsp_usb_device_kick(&h->usb,1); return BSP_USB_HID_OK;
}
static bsp_usb_hid_result_t hid_try_action(bsp_usb_hid_handle_t h,const bsp_usb_hid_action_t *a)
{
    if(a==NULL || __get_IPSR()!=0U) return BSP_USB_HID_INVALID_ARG;
    uint32_t lock=arch_usb_port_lock();
    bsp_usb_hid_result_t result;
    if(!valid_handle(h)) result=BSP_USB_HID_INVALID_ARG;
    else if(!bsp_usb_device_ready(&h->usb)) result=BSP_USB_HID_NOT_READY;
    else if(a->action_type<=BSP_HID_ACTIONMOUSE_CLICK) result=mouse_action(h,a);
    else if(a->action_type<=BSP_HID_ACTIONKEY_RELEASE_ALL) result=keyboard_action(h,a);
    else result=BSP_USB_HID_UNSUPPORTED;
    arch_usb_port_unlock(lock); return result;
}

static bool send_neutral(bsp_usb_hid_handle_t h)
{
    for(uint8_t f=0;f<2;++f)
        if(h->usb.descriptors.interface_id[f]!=0xffU && !bsp_usb_device_space(&h->usb,f)) return false;
    uint8_t neutral[8]={0};
    memset(&h->state,0,sizeof(h->state));
    for(uint8_t f=0;f<2;++f) if(h->usb.descriptors.interface_id[f]!=0xffU) {
        bsp_usb_device_put(&h->usb,f,neutral); bsp_usb_device_kick(&h->usb,f);
    }
    h->release_pending=false; return true;
}

static void hid_poll(void *ctx)
{
    bsp_usb_hid_handle_t h=ctx;
    uint32_t lock=arch_usb_port_lock();
    if(!valid_instance(h)) { arch_usb_port_unlock(lock); return; }
    if(!h->usb.started || h->usb.faulted) {
        uint32_t now=nano_framework_time_ms();
        if((uint32_t)(now-h->last_recover_ms)>=1000U) {
            const bsp_usb_hid_config_t *config=h->usb.config;
            h->last_recover_ms=now;
            arch_usb_port_unlock(lock);
            /* Hardware recovery can delay for PHY stabilization: never keep
             * interrupts masked throughout it. Application API stays unchanged. */
            bsp_usb_device_stop(&h->usb);
            (void)bsp_usb_device_start(&h->usb,config,state_reset,h);
            return;
        }
        arch_usb_port_unlock(lock); return;
    }
    if(!bsp_usb_device_ready(&h->usb)) {
        state_reset(h); arch_usb_port_unlock(lock); return;
    }
    if(h->release_pending && !send_neutral(h)) { arch_usb_port_unlock(lock); return; }
    if(h->pending_count) {
        bsp_usb_hid_result_t result=hid_try_action(h,&h->pending[h->pending_head]);
        h->last_result=result;
        if(result==BSP_USB_HID_RETRY) { arch_usb_port_unlock(lock); return; }
        h->pending_head=(uint8_t)((h->pending_head+1U)%BSP_HID_QUEUE_MAX); --h->pending_count;
    }

    arch_usb_port_unlock(lock);
}

void bsp_usb_hid_action(bsp_usb_hid_handle_t h,bsp_usb_hid_action_t *a)
{
    if(a==NULL || __get_IPSR()!=0U) return;
    uint32_t lock=arch_usb_port_lock();
    if(!valid_handle(h)) { arch_usb_port_unlock(lock); return; }
    if(!hid_is_ready(h) || h->release_pending) { arch_usb_port_unlock(lock); return; }
    bsp_usb_hid_result_t result=h->pending_count ? BSP_USB_HID_RETRY : hid_try_action(h,a);
    h->last_result=result;
    if(result==BSP_USB_HID_RETRY) {
        if(h->pending_count==BSP_HID_QUEUE_MAX) {
            /* A bounded void API cannot accept unbounded input. Drop complete
             * waiting actions and restore neutral state instead of losing a key-up. */
            h->pending_count=0; h->pending_head=0; h->release_pending=true;
        } else {
            uint8_t tail=(uint8_t)((h->pending_head+h->pending_count)%BSP_HID_QUEUE_MAX);
            h->pending[tail]=*a; ++h->pending_count;
        }
    }
    arch_usb_port_unlock(lock);
}
static int shutdown(void *args)
{
    (void)args;
    for(uint32_t i=0;i<DEVICE_COUNT;++i) {
        bsp_usb_hid_handle_t h=&instances[i];
        if(h->poll_task) {
            nano_polling_task_stop(h->poll_task);
            nano_polling_task_destroy(h->poll_task);
        }
        bsp_usb_device_stop(&h->usb);
        memset(h,0,sizeof(*h));
    }
    initialized=false;
    return 0;
}
ADD_NANO_FUNCTION_ITEM(NANO_FUNCTION_GRUOP_BSP_DEINIT,shutdown,0);
#else
bsp_usb_hid_handle_t bsp_usb_hid_open(const char *name) { (void)name; return NULL; }
void bsp_usb_hid_close(bsp_usb_hid_handle_t h) { (void)h; }
uint8_t bsp_usb_hid_is_connected(bsp_usb_hid_handle_t h) { (void)h; return 0U; }
void bsp_usb_hid_action(bsp_usb_hid_handle_t h,bsp_usb_hid_action_t *a) { (void)h; (void)a; }
#endif
