# NanoPlatform

​	这是一套MCU嵌入式软件开发框架，用于个人学习和一些技术的验证。

设计目标:

- 高可靠性
- 实时性
- 敏捷开发
- 应用层跨平台
- 开发流程高度集成AI
  - 可测试
  - 可模拟
  - 硬件多层抽象

## 命令行构建

双击 `build.bat` 进入交互菜单。指定 `--target` 后跳过菜单和退出等待，适合脚本或 CI。目标名取自包含非空 `target.mk` 的 `src/target/` 子目录。

```bat
build.bat --target develop
build.bat --target develop --config debug --unit-test --full --ozone
build.bat --target n32h787_learn --config release --dry-run
```

默认使用 Release 增量构建，不编译单元测试，也不生成 OZone 工程。`--full` 先清理所选目标，`--unit-test` 启用测试代码编译，`--ozone` 在构建成功后生成调试工程。`--dry-run` 仍检查环境，但只预览命令，不清理或编译。

Linux 和 macOS 使用相同参数。以下命令分别演示增量构建和全量构建。

`sh
./build.sh --target develop --config release
./build_mac.sh --target develop --config debug --full
`

Windows 可用 --distro 指定 WSL 发行版。各平台均可用 --help 查看参数，退出码为零表示成功。

## 一、开发计划

### 1.1、平台基础功能和基础验证硬件

​	完成Nano_GD32F427_Smart_Core硬件设计以及配套扩展硬件，基于该硬件，完成基础的Platform一些基础框架和驱动开发。

### 1.2、开发模板项目 - 多功能数据离线收集器

### 1.3、SDL3模拟仿真功能

​	基于SDL3，开发该平台的windows/linux/MacOS的仿真bsp/framework层，保证service/app层的开发和验证可以在无硬件的情况下完成开发和调试。

### 1.4、业务层开发高度适配AI工作流

​	基于SDL3模拟仿真功能，以及开发过程中积累的规范，开发配套skill。使其在无人无实物的情况下，由AI Agent自行开发、测试、维护业务层功能代码。

### 1.5、支持AI辅助开发硬件抽象层的实现

​	收集、开发和验证各类可以连接到硬件的tool，包括在线调试、日志查看、数据手册阅读、硬件审阅、引脚分配等基础硬件侧辅助。

### 1.6、开发/验证 高复杂度的高性能MCU模板项目 - GD32H757 + 32bits-SDRAM + RGB565屏幕 + esp32c3