# GD32F427 USB HID 阅读记录与实现方案

状态：已完成原理图读取、target 配置校准及第一阶段库/硬件/配置接入；键盘和鼠标的描述符、基础动作及报告队列已实现并完成主机测试与跨配置构建，尚未实板验证。新增物理键位枚举头文件，键盘动作只接收 Usage ID；字符映射及 HelloWorld 节拍放在应用层，移除 KEY_TEXT。手柄仍留待后续阶段，公共函数为 open/close/action/is_connected。BSP 自动初始化并连接配置设备，open/close 仅管理句柄。
首版功能：键盘 + 鼠标；预留通用 HID 手柄，不在首版宣告未实现的手柄接口。

## 1. 原理图读取依据

- 工程：`hd_layout/Nano_GD32F427_Smart_Core/Nano_GD32F427_Smart_Core.eprj2`。
- 原工程 SHA-256：`2324a3a5078094665f69392c66e22f50b7a78a64398ec6a4304a3ee3f1c03167`。
- 使用 `easyeda-cli` skill，客户端为 `E:/Program Files (x86)/lceda-pro/lceda-pro.exe`，版本 `4.1.128.eafc08c8`；编辑器运行时 `4.1.128`。
- `doctor`：connected=true、versionMatch=true；运行模式 `HALF_OFFLINE`。
- 复制工程到临时目录后，以 `open --path <副本> --headless true` 打开。读取的是 `Board1 / Nano_GD32F427_Smart_Core / P1`，此工程只有一张原理图页。
- 打开图页并通过 `waitForDocumentReady` 和 `sch_Document.waitForAllDocsConsistent` 后，用 `sch_Netlist.getNetlist('JLCEDA')` 获取连接关系；用 `sch_ManufactureData.getPngFile` 导出并查看原理图。
- 未使用 Source API，未调用原理图修改/保存 API。本次创建的 CLI session 已 `close --destroy`；用户 session 未关闭。
- 原始网表、读取响应和图片位于忽略目录 `build/usb_hid_reading/`，不作为正式驱动依赖。

### USB 连接关系

| 项目 | 原理图事实 | 软件含义 |
| --- | --- | --- |
| U1 | GD32F427VET6，LQFP100 | GD32F427 backend；实物型号仍需核对 |
| USB1 | TYPE-C 16PIN 2MD(073) | USB device，USBFS 内置 PHY |
| D− | USB1 A7/Dn1、B7/Dn2 → `USBFS_DM` → U1 PA11/70 | USBFS DM 固定功能引脚 |
| D+ | USB1 A6/Dp1、B6/Dp2 → `USBFS_DP` → U1 PA12/71 | USBFS DP 固定功能引脚 |
| CC1 | USB1 A5 → R7 5.1 kΩ → GND | 硬件下拉，不需要固件 CC 协商 |
| CC2 | USB1 B5 → R12 5.1 kΩ → GND | 两个插入方向共享同一 USBFS 端口 |
| VBUS | USB1 A4B9、B4A9 → `+5V` → U4 AMS1117-3.3 VIN | 板上存在 USB 供电路径 |
| MCU 电源 | U4 输出 `VCC3.3` → U1 电源 | 固件不控制该稳压器 |
| VBUS 检测 | U1 PA9/68 无网络连接 | 本板配置为关闭 VBUS 引脚检测；不能把 PA9 当作有效的线缆检测信号 |
| ID | U1 PA10/69 无网络连接 | 固定 device mode，不启用 OTG/host 模式 |
| D+ 上拉 | R13 `1.5kΩ/NC`，连接 `USBFS_DP` 与 `VCC3.3` | 图纸表达为选装；需核对实装，默认按不装、使用 PHY 内置连接控制设计 |
| 主晶振 | X1 25 MHz → PH0/12、PH1/13 | 与当前 SDK 的 HXTAL_VALUE=25 MHz 相符 |
| USBHS 候选引脚 | PB12~PB15 已用于扩展 SPI 网络 | 当前板不选择 USBHS |

`+5V` 同时引到扩展连接器，网表不能证明实际整机始终仅从 USB 取电。
首版配置示例按 USB 总线供电处理；若实际允许扩展板独立供电，需要重新确定描述符的供电属性和无 VBUS 检测条件下的连接策略。
不把 USB suspend 当作物理拔线：没有 VBUS 检测时，在外部供电场景中无法可靠区分两者。

## 2. 当前代码基础与前置问题

- `src/bsp/usb/GD32F427/bsp_usb_hid.c` 是空文件；`private/bsp_usb.h` 只有 init/deinit 声明。
- `src/bsp/bsp_usb_hid.h` 已有 open/close/action、键鼠动作和手柄动作枚举，但手柄 payload 尚未定义。
- 该公共头文件使用 `bool`，缺少 `<stdbool.h>`；键码仅定义 Enter/Esc/Backspace，尚无明确的 ASCII/usage/modifier 契约。
- 现有 action 返回 `void`，调用方无法知道未枚举、队列满或不支持；异步 text 动作保存 `const char*` 也没有生命周期约定。
- GD32 SDK 当前只有 CMSIS 和标准外设库，`sdk.mk` 未集成 GD32 USB device core、DCD 和枚举代码；N32H787 USB 库不能直接当作 GD32 库复用。
- `bsp.mk` 尚未加入 USB 文件。现有 BSP 使用 MAP_TABLE、引用计数、框架初始化组；可沿用其风格。
- `arch_irq_handler.c` 已统一定义 USBFS 等 IRQ 入口，应通过 `arch_irq_handler_register` 挂接，不能再次定义同名中断函数。
- 框架已有轮询池和毫秒时基；临界区接口目前为空实现，USB backend 使用 arch port 层保存/恢复 PRIMASK。基础队列由端点完成/SOF 驱动，内部动作重试使用轮询池，不额外占用 SysTick。

### 时钟与 target 参数

初次读取时 `system_gd32f4xx.c` 选择 `__SYSTEM_CLOCK_240M_PLL_25M_HXTAL`，参数 PSC=25、N=480、P=2、Q=10：

```text
PLL 输入 = 25 MHz / 25 = 1 MHz
PLL VCO  = 1 MHz × 480 = 480 MHz
系统时钟 = 480 MHz / 2  = 240 MHz
PLLQ     = 480 MHz / 10 = 48 MHz
```

因此不能简单推断“240 MHz 导致 USB 不是 48 MHz”。USB 初始化仍须检查 CK48M 的实际选择路径和 PLL 状态。
GD32F427 数据手册标称最高 200 MHz，240 MHz 不作为默认验证条件；降到 200 MHz 后也不能继续假定主 PLLQ 恰好是 48 MHz。
现已在 Smart Core 配置中选择 200 MHz 系统时钟，并由 PLLSAI /25 ×192 /4 提供 48 MHz；`arch_init()` 完成 CK48M 来源选择，USB 驱动不应在运行中修改系统 PLL。

原理图 U1 为 VET6（512 KiB Flash）；经用户确认按此型号配置后，已将 target 的 OZONE_DEVICE 从 VKT6 改为 VET6、链接脚本 FLASH 从 3072K 改为 512K，并移除未连接的 WS2812 默认映射。
配置细节和上板检查项目见 `src/target/Nano_GD32F427_Smart_Core/README.md`。当前已通过交叉构建与 ELF 检查，尚未测量实板时钟或验证 USB 枚举。

## 3. 分层方案

```text
业务层：bsp_usb_hid_open / action / close / is_connected
    ↓
BSP HID：动作翻译、键鼠状态、原子入队、发送调度
    ↓
BSP 私有 USB device：复合描述符、HID 请求、EP0、端点收发、连接生命周期
    ↓
GD32 官方 USB device core / DCD：标准枚举、FIFO、中断、硬件寄存器
    ↓
GD32 arch USB port：硬件配置、48 MHz 校验、GPIO、RCU、IRQ 挂接
    ↓
target arch_cfg / bsp_cfg
```

拟定文件边界：

| 文件/目录 | 职责 |
| --- | --- |
| `src/bsp/bsp_usb_hid.h` | 提供 open/close/action/is_connected，包含物理键位枚举并移除字符串动作，内部结果仅在私有实现中定义 |
| `src/bsp/usb/GD32F427/bsp_usb_hid.c` | BSP 自动初始化/反初始化、句柄获取/释放、按名映射、动作入队、状态与轮询任务 |
| `src/bsp/usb/GD32F427/private/bsp_hid_report.[ch]` | 键码转换、键鼠报告构造，尽量独立于 MCU 以便主机测试 |
| `src/bsp/usb/GD32F427/private/bsp_hid_queue.[ch]` | 有界事务队列、发送中缓冲区生命周期 |
| `src/bsp/usb/GD32F427/private/bsp_usb_device.[ch]` | 共享 USB 控制器实例、GD32 core 适配、端点完成与复位事件 |
| `src/bsp/usb/GD32F427/private/bsp_usb_hid_class.[ch]` | HID class 请求、每接口 protocol/idle、键盘 LED output |
| `src/bsp/usb/GD32F427/private/bsp_usb_descriptor.[ch]` | device/config/string/report 描述符及长度一致性 |
| `src/arch/arch_plt/gd32f4xx/arch_impl/arch_usb_port.[ch]` | GD32 私有硬件适配，消费 ARCH_USB_MAP_TABLE，不引入新的跨芯片通用 USB HAL |
| `src/arch/arch_plt/gd32f4xx/sdk/` 下 USB 子目录 | 固定版本的官方 USB device/core + driver，保留许可证/来源，不引入 host 示例 |

先复用官方 core/DCD，自己实现本项目复合 HID class；不从零手写 USB 枚举和底层 FIFO 驱动。
具体库版本、许可、USB 配置宏和接口签名在引入时确认并固定。
GD32 backend 的所有可变状态按物理 port 分配，避免 vendor demo 的全局单例导致多个配置互相覆盖。
第一版只支持 USBFS + 内置 FS PHY；其它控制器/PHY 配置明确报不支持，后续可扩展，不能仅靠改引脚假装支持。

## 4. 配置边界与跨 target 复用

沿用现有项目 MAP_TABLE 风格。下列名称为拟定接口，不表示当前已存在。

### arch_cfg.h：硬件事实

`ARCH_USB_MAP_TABLE` 按索引定义物理 USB port：controller、PHY、DM/DP 的 GPIO/AF、RCU、IRQ、IRQ 优先级、VBUS 检测方式/引脚、D+ 连接控制方式、CK48M 来源及期望频率。

Smart Core 对应：USBFS、内部 FS PHY、PA11/PA12 AF10、USBFS_IRQn、无 VBUS 引脚检测、固定 device mode、期望 CK48M=48000000。
合法引脚组合由 backend 校验；不能让配置表任意重映射片内 USB 引脚。
系统 PLL 初始化属于平台 clock 层，port 初始化只校验/选择经过支持的 USB 时钟路径；失败返回错误，不能无限等待振荡器或复位。

### bsp_cfg.h：设备策略

`BSP_USB_HID_MAP_TABLE` 定义：name、arch_usb_port 索引、keyboard/mouse 功能开关、VID/PID、bcdDevice、manufacturer/product/serial 策略、轮询周期、供电属性/声明电流、队列容量（布局与字符映射由应用负责）。

```c
/* 拟定配置形态；不是已经可以编译的配置。 */
#define BSP_USB_HID_MAP_TABLE { \
    { .name = "default", .arch_usb_port = 0, \
      .keyboard_enabled = true, .mouse_enabled = true, \
      .report_interval_ms = 1, .queue_capacity = 32 } \
}
/* VID/PID 等身份参数必须另外明确给出，不静默盗用其它产品的 VID/PID。 */
```

- 枚举描述符在连接前生成并冻结；运行时 open/close 不改变功能组合或 VID/PID。
- 同一物理控制器只允许一个 HID device 配置，重复物理 port/重名配置初始化失败；重复 open 同名设备返回同一引用计数实例，共享键鼠状态。
- 初期不提供多个调用者互不影响的虚拟键盘；业务如需合并多个输入源，应在上层仲裁。
- 在 `bsp.mk` 中仅选择 GD32F427 backend，C 层按 BSP 配置启用；arch/BSP 通过各自 USB map 定义启用；不设置额外 enable 宏或 map.enabled。缺少任一 map 时公共接口为空实现。
- 无配置时公共接口仍有可链接的禁用实现，open 返回 NULL，is_connected 返回 0，action/close 安全空操作。
- 新 GD32F427 target 通过 bsp_cfg、arch_cfg 和标准 backend 构建选择复用，驱动中不判断 `Nano_GD32F427_Smart_Core` 板名。

## 5. USB 与 HID 方案

首版为一个 USB device，两个 HID interface，不采用鼠标示例直接伪装复合设备。

| 接口 | 报告/端点 | 行为 |
| --- | --- | --- |
| interface 0：键盘 | 8 字节 boot-compatible 输入报告，独立 interrupt IN（拟 0x81） | 8 modifier 位 + reserved + 6 个标准 usage；LED output 首版走 EP0 SET_REPORT |
| interface 1：鼠标 | report protocol 下 4 字节：buttons、dx、dy、wheel；独立 IN（拟 0x82） | 3 键、相对位移、滚轮；boot protocol 切换为 3 字节、不发送 wheel |
| 后续 interface 2：手柄 | 后续确定 report descriptor/端点 | 首版不占用描述符和端点，动作返回 UNSUPPORTED |

两个首版接口不使用 Report ID；HID 描述符、端点最大包长和配置总长度由同一功能组合推导并校验。
每接口维护 GET/SET_PROTOCOL、GET/SET_IDLE；支持 GET_REPORT、键盘 LED SET_REPORT 与控制传输 data stage。
所有 setup 请求校验方向、recipient、wIndex、report type/id、wValue、wLength；不支持的请求 STALL，不能越界读取描述符或接收缓冲区。
字符串含正确 UTF-16LE 编码和长度限制；序列号稳定且可配置，后续可选取芯片 UID。
默认不宣告 remote wakeup；suspend/resume 先保持正确状态，主机授权、硬件唤醒与时序完整实现后再启用远程唤醒。

## 6. 动作、队列与生命周期

- 提供 open/close/action/is_connected；内部结果枚举和队列重试由 BSP 管理。
- is_connected 返回 0 未连接、1 已连接。open 仅获取句柄，失败返回 NULL；action 内部校验参数、处理忙和断连。
- 未枚举/suspend 时忽略动作；不积攒离线输入。
- 新增 `bsp_usb_hid_keys.h`：键值为 Keyboard/Keypad 页的物理键位 Usage ID，左右 modifier 独立枚举。BSP 不解释 ASCII；字符与布局转换放在应用层。
- 移除 KEY_TEXT 与字符串负载；普通键位动作按值缓存。HelloWorld 应用以明确键位及 Shift 动作实现原有节拍。
- click/tap 的 press 与 release 作为一个事务入队，空间暂时不足由 BSP 内部保存完整动作重试；内部缓冲过载时安排中立状态，避免队列仅接纳 press 导致卡键。
- 持续 key_down/up 与 tap/text 共存时保留调用者原有 modifier 和按键状态；tap 不误释放本来已按住的键。
- 6KRO 满时拒绝新增普通键，原状态保持；重复 down/up 定义为幂等。
- 鼠标 int16 位移按有界片段发送，保留余量；只在可安全合并时合并移动，不越过按钮/滚轮事件重排。
- 发送中报告存于实例拥有的固定缓冲区，直到 IN 完成/取消后才复用；任务提交与 IRQ 完成用框架临界区保护。
- USB IRQ 仅处理协议、端点和轻量事件；内部重试由 nano_polling_pool 执行，不在 ISR 堆分配/阻塞。
- reset/重新配置时清理待发动作、键鼠状态和上次报告，先发送中立状态；suspend 停止发送，resume 不重放 suspend 前未完成的输入事务。
- BSP 初始化时自动枚举配置设备，无需外部 open。最后一次 close 清除输入并安排中立报告，USB 保持运行；BSP 反初始化才停止任务、断开并释放资源。
- BSP 初始化失败回滚资源；重复 close、错误句柄、重复 init/deinit 和无句柄恢复需覆盖验证。

## 7. 分批落地与验收

| 批次 | 交付内容 | 验收 |
| --- | --- | --- |
| 1：USB 基础 | 核实实物与 clock；固定官方库；arch port、构建开关、双层配置和共享 device 实例 | USB 禁用构建不受影响；无效配置失败；有效板可枚举并读取正确 VID/PID/配置，不能只凭编译通过判定 |
| 2：键鼠枚举 | 两个接口的描述符、EP0、HID 请求、独立端点和完成回调 | 主机同时识别键盘/鼠标；GET/SET_PROTOCOL、idle、LED output 和异常 setup 行为正确 |
| 3：动作执行 | 提供四个公共函数，落实内部队列、键鼠状态、物理键位发送、open/close | tap/click 无粘键，位移无溢出，队列满由内部重试且不部分接受，异步缓冲区不悬空 |
| 4：跨 target 与稳健性 | Smart Core 配置、另一个 GD32F427 配置编译验证、禁用配置验证、复位/休眠/重插处理 | target 只改配置和 backend 选择即可复用；重复打开/释放、压力输入及异常连接通过 |
| 5：手柄（后续） | payload、状态、report descriptor、功能开关与接口扩展 | 未启用不改变首版描述符；启用后单独完成主机验证 |

有意义的主机测试：解析描述符并核对 total length/interface/endpoint/Report size；检查完整 Usage ID 范围、左右 modifier、6KRO 边界、事务队列满时状态不变、键位动作缓存与生命周期、位移分片总量、完成回调之前报告不可覆盖；mock reset/suspend/close 竞争。
交叉构建：Smart Core enabled、另一 GD32F427 配置、现有 USB-disabled target；检查链接和符号、中断入口唯一、未启用时无硬件初始化。
硬件测试：主机枚举、真实键鼠事件/LED、应用打字序列、快速 press/release、总线 reset、挂起/恢复、线缆重插、Type-C 两个插入方向。没有硬件运行证据时只能报告编译/主机测试完成。

## 8. 资料

- [GD32F427xx Datasheet Rev1.6](https://www.gd32mcu.com/data/documents/datasheet/GD32F427xx_Datasheet_Rev1.6.pdf)：USBFS 需要精确 48 MHz、片内 FS PHY、器件频率/容量；仓库也有同版文件。
- [GD32F4xx User Manual Rev2.7](https://www.gd32mcu.com/data/documents/userManual/GD32F4xx_User_Manual_Rev2.7.pdf)：CK48M/PLL 时钟路径；仓库另存 Rev3.3，实际实现时优先对照该版本及当前 SDK。
- [EasyEDA 官方 CLI skill](https://github.com/easyeda/easyeda-cli-skill)，本仓库固定版本见 `.agents/skills/easyeda-cli/UPSTREAM.md`。
