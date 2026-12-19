# Nano_GD32F427_Smart_Core

此目标按 `hd_layout/Nano_GD32F427_Smart_Core/` 下工程原理图配置，芯片为
**GD32F427VET6（LQFP100）**，不是 VKT6。调试器型号与链接器容量必须一起维护。

## 内存与时钟

| 项目 | 配置 |
| --- | --- |
| Flash | `0x08000000`，512 KiB |
| SRAM0 + SRAM1 + SRAM2 | `0x20000000`，192 KiB |
| TCMSRAM | `0x10000000`，64 KiB，不能作为 DMA 缓冲区 |
| 备份 SRAM | `0x40024000`，4 KiB，使用前需初始化备份域 |
| HXTAL / X1 | 25 MHz |
| 系统时钟 / AHB | 200 MHz |
| APB1 / APB2 | 50 MHz / 100 MHz |
| CK48M | PLLSAIP，48 MHz，用于后续 USBFS，也供 SDIO/TRNG 时钟选择使用 |

`target.mk` 明确指定 `HXTAL_VALUE=25000000U`；`cfg/arch_cfg.h` 用
`ARCH_SYSTEM_CLOCK_HZ` 选择 SDK 已有的 200 MHz/25 MHz 启动路径。
没有配置该宏的其它 target 保留原来的 SDK 时钟选择。

```text
main PLL: 25 MHz /25 ×400 /2 = 200 MHz
PLLSAI:  25 MHz /25 ×192 /4 =  48 MHz
```

主 PLLQ 为 400/9 MHz，不能用于 USB 48 MHz。
`arch_init()` 按配置启动 PLLSAI，等待稳定后选择 PLLSAIP → CK48M；不启用 USB 外设或 USB 中断。
初始化失败时停在错误分支，不继续使用错误的 CK48M。

上板验证应在 `arch_init()` 完成后检查：

- `SystemCoreClock = 200000000`，SysTick reload = 199999（1 ms）。
- `RCU_PLL` 的 PLLSEL=HXTAL、PSC=25、N=400、P=2；PLLSAI 的 N=192、P=4。
- `RCU_CTL.PLLSAISTB=1`，`RCU_ADDCTL` 的低两位为 `0b10`（PLLSAIP）。
- UART 115200 波特率和 LED 心跳正常；时钟测量与 USB 枚举仍需实板验证。

## 已启用的板级设备

| BSP 名称 | 硬件连接 |
| --- | --- |
| LED `tick` | LED1，PD10，高电平点亮 |
| UART `dbg` | USART1，PA2 TX / PA3 RX，AF7，115200 8N1；DBG_PORT 4/5 |
| UART TX DMA | DMA0、CH6、SUBPERI4 |

PA8 未连接灯条，因此本目标不定义 `BSP_RGB_LIGHT_BAR_MAP_TABLE` 或
`ARCH_ONE_WIRE_MAP_TABLE`。其它板载器件尚未接入的，不添加无消费者的配置表。

USB1 的 D−/D+ 分别连接 PA11/PA12；PA9（VBUS 检测）、PA10（ID）未连接，
后续 USBFS 驱动需固定 device mode 并关闭 VBUS 引脚检测。R13 的 `1.5kΩ/NC`
表示 D+ 外部上拉选装；实际装配仍需与默认内部上拉方案核对。

## 构建

```powershell
python script/build.py --target Nano_GD32F427_Smart_Core --config debug --ozone --no-pause
```

OZone 工程由构建脚本生成到 `build/Nano_GD32F427_Smart_Core/`，设备应为
`GD32F427VET6`；不要把旧构建目录里的 VKT6 调试工程当作当前配置。

参考：仓库 `doc/manufacturer reference/GD/` 中的 GD32F427 数据手册 Rev1.6
（存储器章节、订货表）和 GD32F4xx 用户手册 Rev3.3（RCU 时钟树、PLLSAI、DMA0 请求映射）。
