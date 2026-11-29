#pragma once

#include <stdint.h>

/* 对象 */
typedef void* nano_gui_service_obj_t;

/* 页面类型 */
typedef enum nano_gui_service_page_type_e{
    NANO_GUI_SERVICE_PAGE_TYPE_MAIN = 0,
    NANO_GUI_SERVICE_PAGE_TYPE_SETTING = 1,
    NANO_GUI_SERVICE_PAGE_TYPE_ABOUT = 2,
    NANO_GUI_SERVICE_PAGE_TYPE_HELP = 3,
    NANO_GUI_SERVICE_PAGE_TYPE_MONOTOR = 4,
    NANO_GUI_SERVICE_PAGE_TYPE_MAX = 5,
}nano_gui_service_page_type_e;
typedef uint8_t nano_gui_service_page_type_t;

#ifdef __cplusplus
extern "C"
{
#endif

/**
 * @brief 启用nano gui服务
 * @param enable 1:启用 0:禁用
*/
void nano_gui_service_enable( uint8_t enable );

/**
 * @brief 获取nano gui服务是否启用
 * @return 1:启用 0:禁用
*/
uint8_t nano_gui_service_is_enable( void );

/**
 * @brief 创建页面
 * @param page_type 页面类型
 * @return 页面对象
*/
nano_gui_service_obj_t nano_gui_service_create_page( nano_gui_service_page_type_t page_type );

/**
 * @brief 销毁对象
 * @param obj 对象
*/
void nano_gui_service_destroy_obj( nano_gui_service_obj_t obj );

#ifdef __cplusplus
}
#endif

