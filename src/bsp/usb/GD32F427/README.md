# GD32F427 USBFS HID

首阶段实现：GD32 USB 库接入、硬件适配、target 配置，以及可枚举的键盘/鼠标复合设备和基础动作队列。
硬件尚未进行主机枚举验证；不要把交叉编译或 mock 测试通过当作实板验证结果。

## 分层

| 位置 | 职责 |
| --- | --- |
| `bsp_usb_hid.c` | 设备公共接口、按名打开、动作缓冲、内部状态/重试 |
| `private/bsp_hid_report.c` | 物理键位校验、modifier 和 6KRO 状态 |
| `private/bsp_usb_descriptor.c` | 按配置生成 device/config/string/HID/report 描述符 |
| `private/bsp_usb_device.c` | 每设备独立 core、EP0/HID 请求、端点队列、idle、protocol、生命周期 |
| `arch_impl/arch_usb_port.c` | GPIO、RCU、IRQ 注册与资源释放、实际 CK48M 校验、PRIMASK、DWT 延时 |
| `sdk/GD32F4xx_usb_library/` | 固定版本的 GigaDevice device core / DCD，来源与本地改动见其中 README |

设备实例和缓冲区均静态分配。基础报告队列由 IN 完成和 SOF 回调推进；BSP 初始化时为每个配置设备创建内部轮询任务，处理重试和故障恢复，BSP 反初始化时销毁。
队列容量可配置为 2~64，每接口独立队列；固定存储按最大容量预留。发送中缓冲区直到完成或硬件取消后才复用。
USB IRQ 使用已有 `arch_irq_handler_register`，不重复定义 `USBFS_IRQHandler`，不改变全局 NVIC 优先级分组。
由于框架的临界区函数目前为空，本 backend 使用保存/恢复 PRIMASK 的局部临界区。

## 新 target 接入

1. 在 `arch_cfg.h` 定义 `ARCH_USB_MAP_TABLE`；结构见 `arch_usb_port.c`。
2. 在 `bsp_cfg.h` 定义 `BSP_USB_HID_MAP_TABLE`；字段见 `private/bsp_usb_descriptor.h`。
3. `.mk` 仅登记平台源文件，不需要 USB 使能变量或额外 `-D`；是否启用由 USB map 是否存在决定。
4. 填写分配给设备的 VID/PID、唯一 serial，明确供电属性；设备 map 不含独立的 enabled 字段。
5. 应用使用 `bsp_usb_hid_open()`、`bsp_usb_hid_action()`、`bsp_usb_hid_close()`；可通过 `bsp_usb_hid_is_connected()` 查询是否已连接且可发送输入。

只有 arch 和 BSP 的 USB map 都存在时，BSP 初始化组才启动 USB 并连接主机，无需应用 open 即可枚举。
当前 Smart Core 的两个 map 均已配置，普通固件也自动枚举；设备身份使用 target 中已有配置。
open 只按名称获取句柄，未完成枚举也能获取；没有 map 或 BSP 初始化失败时返回 NULL。
设备身份、队列或硬件配置无效时，初始化失败并回滚资源，不连接主机。
`src/bsp/bsp_usb_hid.h` 包含 `bsp_usb_hid_keys.h`，可直接使用其中的物理键位枚举；公共函数为 open/close/action/is_connected。

硬件层首版只接受 USBFS + 内部 FS PHY、PA11/PA12 AF10；不支持 USBHS/ULPI，不能任意重映射 USB 引脚。
`clock_source` 可选 `ARCH_USB_CLOCK_PLLQ` 或 `ARCH_USB_CLOCK_PLLSAIP`；启动前检查已稳定的 HXTAL、
实际 PLL 寄存器、CK48M 选择和精确的 48 MHz，失败不会自行修改系统时钟。
不同晶振的 target 应设置正确的 `HXTAL_VALUE` 并自行建立合法的系统/USB 时钟树。
重复名称/相同 port 索引拒绝配置；同一 USBFS 控制器不能通过不同索引同时打开。

Smart Core 的 `vbus_sensing=false` 对应 PA9 未连接；有 PA9 VBUS 连接的其它板可以设为 true。
接口固定 device mode，不使用 PA10/ID，也不占用 PA8/SOF 输出。
BSP 反初始化只释放 USB 专用引脚和时钟，保留共享 GPIOA 上的 UART/SWD。
PHY 延时使用 DWT cycle counter，不占用 TIMER2，不依赖 SysTick 中断能够执行。

## 首版功能与契约

- 键盘：独立 HID interface、IN EP 0x81、8 字节输入、6KRO、8 个 modifier；LED output 由 EP0 SET_REPORT 接收并保存在内部状态中。
- 鼠标：独立 HID interface、IN EP 0x82、3 键、相对移动、滚轮；report protocol 4 字节，boot protocol 3 字节。boot 模式拒绝滚轮动作。
- 可以单独启用键盘或鼠标；interface 编号连续生成，端点地址保持稳定，不使用 Report ID。
- 支持 GET/SET_IDLE、GET/SET_PROTOCOL、GET_REPORT、键盘 LED SET_REPORT；未知控制请求 STALL。未宣告 remote wakeup，不进入 STOP 模式。
- key down/up、tap、release_all、mouse move/wheel/button/click 已实现。tap/click 整组接受，报告队列满时由 BSP 保存完整动作并内部重试。
- 键值直接采用 USB HID Usage Page 0x07 的 Usage ID，使用 `BSP_USB_HID_KEY_*`，不再接收 ASCII 或旧的 `0x200 | usage` 编码。枚举覆盖 0x04~0xA4、0xB0~0xDD 和左右 8 个 modifier；拒绝保留值及错误状态码。
- key up 使用与 down 相同的键位；A/a 是同一个 `BSP_USB_HID_KEY_A`，大写需显式按下 Shift。超过 6 个普通键时忽略额外按下，不发送错误的第七键。
- 鼠标 dx/dy 会拆成 -127~127 的报告；临时无空间时内部重试，单次分片数超过配置容量时忽略整个动作，不截断位移。大位移应由上层分批提交。
- 同名重复 open 共享一个句柄及输入状态；每次 open 对应一次 close。open/close 不启停 USB。不同业务输入源应在上层仲裁。
- API 用于单个前台执行上下文，不允许从 ISR 提交输入；RTOS 多线程调用需在上层串行化。IRQ 回调只推进有界报告，不做堆分配。
- 未枚举/挂起时忽略按键、鼠标动作，不积攒离线输入。
- 内部普通动作缓冲区上限 64 项；过载时丢弃完整待处理动作，安排键鼠中立报告，避免因丢失释放动作而粘键。内部结果只用于实现及调试，不对外增加 API。
- reset、重新配置和挂起清除待发普通动作；恢复时先取消旧端点传输、发送中立状态。恢复后由应用提交新的输入。
- 硬件端点取消失败会断开设备，BSP 每隔至少 1 秒尝试恢复；PHY 初始化延时期间不持续屏蔽中断。
- 最后一次 close 清除待发输入并安排键鼠中立报告，设备保持枚举且继续故障恢复。BSP 反初始化才停止轮询、断开设备并释放控制器。

`KEY_TEXT` 和 `key_text` 字符串负载已移除。字符到键位的映射、键盘布局和打字节奏属于应用层。
例如 Ctrl+C：DOWN(LEFT_CTRL) → TAP(C) → UP(LEFT_CTRL)，发送动作无需查询内部状态。
HelloWorld 测试使用显式键位与 Shift 动作，在应用层实现 100 ms 字符间隔和 500 ms 字符串间隔。
键盘报告描述符范围扩展至 0xDD；仍采用 6 个普通键槽及独立 modifier 位，实际功能由主机支持决定。
手柄 `GAMEPAD*` 暂忽略，也不出现在描述符中。
当前字符串描述符支持最多 31 个可打印 ASCII 字符并转换为 UTF-16LE；不接受截断或非 ASCII 字符串。

无 USB 配置的 target 仍有可链接的 disabled 公共实现。GD32 平台固定登记 USB 源文件，
禁用的翻译单元不生成 USB 实现代码，最终 ELF 不包含 USB 库符号或硬件初始化。
删除任意一层 USB map 即使用公共空实现：open 返回 NULL，is_connected 返回 0，action/close 为空操作。只有 arch map 时不自动启动 USB。

## 验证

在 Linux/WSL 仓库根目录运行：

```sh
python3 script/test_usb_hid.py
python3 script/test_usb_hid_builds.py
```

前者使用原生 GCC + ASan/UBSan 验证描述符、控制请求索引、6KRO/modifier、原子入队、缓冲区生命周期、
鼠标分片、reset/suspend/resume、无 open 枚举、close 后保持枚举、无句柄故障恢复、引用计数/失败回滚、缺失 map 的空实现及 FIFO 尾字节访问。
还验证所有键位范围/保留值、独立修饰键、扩展键位报告、内部重试和过载释放；应用测试覆盖 HelloWorld 的显式键位/Shift 序列、100/500 ms 节拍及计时回绕。
后者分别构建 Smart Core 普通/测试固件、禁用 USB 的 develop，以及通过 build 目录配置覆盖生成的另一组 GD32F427
启用配置（PLLQ、PA9 VBUS 检测、不同设备名称/供电策略/轮询间隔/队列容量），强制链接完整后端并检查唯一 USBFS IRQ。另构建分别缺少 arch/BSP map 的两个配置，检查仅使用空实现。
它也检查普通固件不包含 `hello_init`，`UNIT_TEST=1` 固件才包含 HelloWorld 测试。
完整后端对外导出的 `bsp_usb_hid_*` 函数为 open/close/action/is_connected。
`is_connected()` 在设备完成枚举、未挂起且无故障时返回 1；无效句柄、关闭或禁用时返回 0。
此状态表示 USB 输入可用；没有 VBUS 检测的硬件不能据此可靠判断物理线缆是否插入。
测试用 VID/PID 只在主机测试及 build 临时配置中使用；该配置用于链接验证，不能作为产品身份或刷机固件。

后续实板测试：填写合法身份并显式打开后，核对主机两接口枚举、键盘输入/LED、鼠标/滚轮、boot protocol、
复位、挂起恢复、重插和 Type-C 两个插入方向。无 VBUS 检测且外部供电时，不能仅凭挂起判断物理拔线。
