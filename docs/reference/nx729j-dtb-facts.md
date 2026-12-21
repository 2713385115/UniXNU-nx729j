# NX729J 静态输入

1. 10.0.11 A 包：vendor_boot v4 的七棵基树中索引 2 对应 SM8550 (0x207, 0x20000)。
   Android 选择的 DTBO 索引 14，board-id 为 0x10008,0。overlay 有 80 个多值导出符号，本机 libfdt 原样合并报 BADVALUE。
   verify-stock.py 仅在内存副本中移除 overlay 的 __symbols__，保留两种 fixups 和片段作末次合并。
   分析树与固件树的 42 项非空固定 reg 和 2 项空占位按路径相同。不是完整启动树，不作后续叠加或刷入。
2. Goodix Berlin-D：fragment@60 → qupv3_se4_spi，SE4 0xA90000 + 0x4000，interrupts=<0 357 4>。
   CS0、20 MHz 上限，IRQ GPIO25（goodix,irq-flags=2），复位 GPIO24，IOVDD GPIO59。
   goodix_firmware_9916r.bin 和 goodix_cfg_group_9916r.bin 只核名。
   面板 phandle 指向 BF068 RM692H0 MAGIC，1116×2480，60/90/120 Hz。
   X/Y 上界 17856/39680，离线逐值验证 min(pixels-1, raw*pixels/max)，未读真实触摸帧。
   参照 [NX789J](https://github.com/GIT-LINCC/nx789j-hakios-ios26/blob/2399474bf91ca7bde0b535b628e609440dfd3cf6/patches/xnu-12377/added/bsd/dev/hakios_nx789j_touch.c) 坐标归一化思路，不搬用 SM8750 地址或分辨率。
3. 固件 DDR 三段为 0x80000000 + 2 GiB、0x880000000 + 6 GiB、0xA00000000 + 8 GiB。
   DTS 只描述低位窗口及 42 个固定区、FD、栈。原 DXE Heap 与 [0xC0000000,0xC0200000) 的 ramoops 重叠。
   补丁切出日志区，SEC 使用 [0xC0200000,0xC7CC0000) 为 DXE Heap，另补 8 段资源 HOB。
   静态覆盖不能证明实际内存分配、动态 CMA、缓存属性或 ExitBootServices 后的所有权。
4. 工厂主 GPT0 / GPT4 头和表 CRC 正确；boot_a / boot_b 各 96 MiB。
   userdata 起止 LBA 为 0x296328 / 0x296327，不能得出真机末端或空闲空间。Android 正在使用 F2FS。
