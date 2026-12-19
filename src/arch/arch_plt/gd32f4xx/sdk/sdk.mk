SDK_DIR := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))

#头文件包含路径
SDK_INC_DIRS += -I$(SDK_DIR)
SDK_INC_DIRS += -I$(SDK_DIR)CMSIS
SDK_INC_DIRS += -I$(SDK_DIR)CMSIS/GD/GD32F4xx/Include
SDK_INC_DIRS += -I$(SDK_DIR)GD32F4xx_standard_peripheral/Include

#CMSIS-Core
SDK_SRCS += $(SDK_DIR)CMSIS/GD/GD32F4xx/Source/system_gd32f4xx.c

#GD32F4xx标准外设库
SDK_SRCS += $(wildcard $(SDK_DIR)GD32F4xx_standard_peripheral/Source/*.c)

# Platform sources are fixed; arch_cfg.h gates USB code in each translation unit.
SDK_USB_DIR := $(SDK_DIR)GD32F4xx_usb_library/
SDK_INC_DIRS += -I$(SRC_DIR)/bsp/usb/GD32F427/private
SDK_INC_DIRS += -I$(SDK_USB_DIR)driver/Include -I$(SDK_USB_DIR)device/core/Include
SDK_INC_DIRS += -I$(SDK_USB_DIR)ustd/common -I$(SDK_USB_DIR)ustd/class/hid
SDK_SRCS += $(wildcard $(SDK_USB_DIR)device/core/Source/*.c)
SDK_SRCS += $(SDK_USB_DIR)driver/Source/drv_usb_core.c
SDK_SRCS += $(SDK_USB_DIR)driver/Source/drv_usb_dev.c
SDK_SRCS += $(SDK_USB_DIR)driver/Source/drv_usbd_int.c
