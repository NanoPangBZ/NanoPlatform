
/*https://blog.csdn.net/weixin_39177986/article/details/108455827*/

/* 入口函数 -> 在启动文件中定义 */
ENTRY(Reset_Handler)

/* Highest address of the user mode stack */
_estack = ORIGIN(SRAM) + LENGTH(SRAM);    /* end of RAM */
/* Generate a link error if heap and stack don't fit into RAM */
_Min_Heap_Size = 0x200;      /* required amount of heap  */
_Min_Stack_Size = 0x400; /* required amount of stack */

/* Specify the memory areas */
MEMORY
{
	SRAM (xrw)      : ORIGIN = 0x20000000, LENGTH = 192K    /* SRAM0-SRAM2 192k */
	BKPSRAM (xrw)   : ORIGIN = 0x40024000, LENGTH = 4K      /* gd32f4xx 备份 SRAM 4KB */
	TCMSRAM (xrw)   : ORIGIN = 0x10000000, LENGTH = 64K     /* gd32f4xx TCMSRAM */
	FLASH (rx)      : ORIGIN = 0x08000000, LENGTH = 512K    /* GD32F427VET6 */
}

/* 定义最后链接生成的可执行文件的段 */
SECTIONS
{
	/* 中断向量表放在flash的开头 */
	.isr_vector :
	{
		. = ALIGN(4);
		KEEP(*(.isr_vector)) /* Startup code */
		. = ALIGN(4);
	} >FLASH

	/* 平台私有段 */
	.nano_platform_fixed_section :
	{
		. = ALIGN(4);

		/* 平台函数组注册表 */
		__nano_function_regedit_start = .;
		KEEP(*(__nano_function_regedit))
		__nano_function_regedit_end = .;
	} >FLASH

	/* 默认代码段 */
	.text :
	{
		. = ALIGN(4);
		*(.text)           /* .text sections (code) */
		*(.text*)          /* .text* sections (code) */
		*(.glue_7)         /* glue arm to thumb code */
		*(.glue_7t)        /* glue thumb to arm code */
		*(.eh_frame)

		KEEP(*(.init))
		KEEP(*(.fini))

		. = ALIGN(4);
		_etext = .;        /* define a global symbols at end of code */
	} >FLASH

	/* 快速代码段：运行在 SRAM，初值在 FLASH，需 startup 拷贝 */
	_si_fast_text = LOADADDR(.fast_text);
	.fast_text :
	{
		. = ALIGN(4);
		_s_fast_text = .;

		*(.fast_text)
		*(.fast_text*)

		. = ALIGN(4);
		_e_fast_text = .;
	} >SRAM AT>FLASH

	/* Constant data goes into FLASH */
	.rodata :
	{
		. = ALIGN(4);
		*(.rodata)         /* .rodata sections (constants, strings, etc.) */
		*(.rodata*)        /* .rodata* sections (constants, strings, etc.) */
		. = ALIGN(4);
	} >FLASH

	/* arm */
	.ARM.extab :
	{
		*(.ARM.extab* .gnu.linkonce.armextab.*)
	} >FLASH

	.ARM :
	{
		__exidx_start = .;
		*(.ARM.exidx*)
		__exidx_end = .;
	} >FLASH

	_sidata = LOADADDR(.data);
	.data :
	{
		. = ALIGN(4);
		_sdata = .;        /* create a global symbol at data start */
		*(.data)           /* .data sections */
		*(.data*)          /* .data* sections */

		. = ALIGN(4);
		_edata = .;        /* define a global symbol at data end */
	} >SRAM AT>FLASH

	/* 运行时中断向量表，放入紧耦合内存开头，加快中断后查表速度 */
	.rt_ivt ORIGIN(TCMSRAM) (NOLOAD) :
	{
		. = ALIGN(4);
		_srt_ivt = .;
		. = . + 0x200;
		_ert_ivt = .;
	} >TCMSRAM

	_siccmram = LOADADDR(.ccmram);
	.ccmram :
	{
		. = ALIGN(4);

		_sccmram = .;      /* create a global symbol at ccmram start */
		
		/* 快速data段 */
		*(.fast_data)

		/* 平台心跳函数注册表 */
		__nano_systick_handler_regedit_start = .;
		KEEP(*(__nano_systick_handler_regedit))
		__nano_systick_handler_regedit_end = .;

		. = ALIGN(4);
		_eccmram = .;      /* create a global symbol at ccmram end */
	} >TCMSRAM AT>FLASH

	.ccmram_noinit :
	{
		. = ALIGN(4);

		/* nano_net底层stack段 */
		*(.nano_net_ll_stack_buff)

		/* 快速bss段 */
		*(.fast_bss)

		. = ALIGN(4);
	} >TCMSRAM

	/* Uninitialized data section */
	. = ALIGN(4);
	.bss :
	{
		/* This is used by the startup in order to initialize the .bss section */
		_sbss = .;         /* define a global symbol at bss start */
		__bss_start__ = _sbss;
		*(.bss)
		*(.bss*)
		*(COMMON)

		. = ALIGN(4);
		_ebss = .;         /* define a global symbol at bss end */
		__bss_end__ = _ebss;
	} >SRAM

	/* User_heap_stack section, used to check that there is enough RAM left */
	._user_heap_stack :
	{
		. = ALIGN(8);
		PROVIDE(end = .);
		PROVIDE(_end = .);
		. = . + _Min_Heap_Size;
		. = . + _Min_Stack_Size;
		. = ALIGN(8);
	} >SRAM

	/* Remove information from the standard libraries */
	/DISCARD/ :
	{
		libc.a(*)
		libm.a(*)
		libgcc.a(*)
	}

	.ARM.attributes 0 :
	{
		*(.ARM.attributes)
	}
}
