# GigaDevice GD32F4xx USB device subset

Source: [GigaDevice-GD32-MCU/GD32F4xx_Firmware_Library](https://github.com/GigaDevice-GD32-MCU/GD32F4xx_Firmware_Library)
at commit `10d02f4c8a7e1d79da8b2a9ad67b534f187ec936`.
Files identify firmware version V3.3.3, 2026-02-05.

Imported from `Firmware/GD32F4xx_usb_library/`: device/core, device-side DCD/core,
driver headers, common chapter-9 and HID protocol headers. Host source, evaluation-board
code, sample classes, CDC/MSC/DFU and example application/config files are not compiled.
NanoPlatform owns `usb_conf.h`, `usbd_conf.h`, the composite HID class and hardware port.

Original file copyright/license notices are retained. The repository's `LICENSE`
is also included unchanged; retain both when redistributing this subset.
`UPSTREAM.json` records original file hashes for comparison with the pinned source.

Local adaptations (retain when updating upstream):

- All six C translation units include `arch_cfg.h` and generate code only when
  `ARCH_USB_MAP_TABLE` is defined. Makefiles register sources without choosing
  whether USB is enabled; no USB-specific compiler `-D` is required.

- `device/core/Source/usbd_transc.c`: clear EP0 transfer metadata for each SETUP;
  call `USBD_SETUP_FILTER` before upstream request-table dispatch. NanoPlatform
  rejects unsupported request numbers, descriptor types, strings and endpoint/interface indices.
- `device/core/Source/usbd_enum.c`: clear GET_STATUS response bytes per request
  so status from a previous endpoint/recipient is not reused.
- `device/core/Source/usbd_core.c`: propagate endpoint deactivation failure.
- `driver/Source/drv_usb_core.c`: keep D+ disconnected during PHY initialization;
  bounded reset/FIFO-flush waits; propagate reset
  failure; use exact-length memcpy for FIFO tails rather than reading/writing a
  padded word beyond a C buffer (including unaligned buffers).
- `driver/Source/drv_usb_dev.c`: propagate initialization FIFO-flush failure;
  disable an active IN endpoint, wait with a bound, stop its FIFO producer and
  flush pending data before allowing its buffer to be reused.

NanoPlatform's `bsp_usb_device_start()` explicitly performs the initialization
sequence with checked results rather than calling `usbd_init()`: this preserves
the configured serial descriptor and applies each port's VBUS policy before
connecting. It does not expose upstream demo VID/PID values or global class state.
