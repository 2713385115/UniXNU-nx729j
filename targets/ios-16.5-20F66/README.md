# NX729J · iPhone X (iPhone10,6 / D221AP) · iOS 16.5 (20F66)

本目录包含主机输入检查、云端预链接与阶段 3 测试镜像的组装检查，不提供系统卷或设备写入工具。系统版本固定，不通过修改版本字符串代替系统移植。
参考 [迁移第 2 步](https://unixnu.com/zh/porting/migration)、[移植第 4 步](https://unixnu.com/zh/porting/steps)
和 [预链接指南](https://unixnu.com/zh/concepts/prelink)。UniXNU 733ec93c 没有现成的 20F66 profile。
本地解析使用完整名称 ios-16.5-20F66；上游 --os 16 的短名称按 iPadOS 寻找，不能用来选择本目标。

## 45P 实机观察与 45Q 主机对照

- 基线：[第 60 轮](https://github.com/2713385115/UniXNU-nx729j/actions/runs/51345549015)，NX729J、20F66、提交 3f7b46de5a3d04af6d250769c0132a8a1be92ce4。阶段 3 镜像 SHA-256 为 8dc597ec317b45a39f7871be4dc877abf09f004f5cb97ffa6cd2371f39e87315。
- 真机照片：控制台内收生效。AppleImage4 entry 后读到 45O DT n=1 q=1 p=-1 len=0 eq=0，随后出现 failed to get crypto algorithm: 2，未见 AppleImage4 return。45O 是观测点名称，不是本轮镜像版本。属性读取失败时探针用 0 表示长度，不能推断属性为空，也不能凭此认定 panic 根因。
- [UniXNU 设备树规范](https://unixnu.com/porting/device-tree) 将该项定义为 /chosen 字符串。[迁移指南](https://unixnu.com/porting/migration) 将 OS 属性放在 OS profile。45Q 对照经 BuildManifest 摘要核验的 D221AP DeviceTree，仅在此 20F66 profile 中补齐 crypto-hash-method。原始值为 sha2-384 加一个 NUL，共 9 字节；不从其它 OS 复制整张表。
- 主机验证：verify.py 检查原始树、生成树；handoff.py 检查两种树；fat_probe.py 核对打包回读。45P→45Q 生成树 12972→13020 字节，带 TrustCache 占位的树 13024→13072 字节，忽略随机种子后只增加一个属性。尚未完成 45Q 云端打包或实机测试。
- 下一次实机：先核对 n=1 q=1 p=1 len=9 eq=1，再独立记录 AppleImage4 return、下一条检查点或 panic。属性匹配不等于初始化通过。若同一 panic 仍在，不能再把缺失字段视为唯一原因。

## 复现

Python 3.11+、lzfse 0.4.2.post1、Git。按设备仓库 docs/pins.json 准备 UniXNU、SM8550、
UniXNU/drivers/ArmCpu 和 UniXNU/kits/XnuPrelink；Apple XNU 检出 profile.toml.in 的 xnu_revision。
hardware.dtb 是 NX729J 硬件描述（摘要见 docs/host.json），不是给 ABL 的固件 DTB。
从 profile.toml.in 指定的 Apple IPSW 提供以下三个成员，不需要设备序列号。从本设备仓库运行：

~~~sh
python3 targets/ios-16.5-20F66/verify.py \
  --unixnu ../UniXNU --xnu ../xnu-8796-host --soc ../UniXNU-sm8550-common \
  --manifest /path/to/BuildManifest.plist \
  --kernelcache /path/to/kernelcache.release.iphone10b \
  --device-tree /path/to/Firmware/all_flash/DeviceTree.d221ap.im4p \
  --hardware /path/to/hardware.dtb --report /tmp/nx729j-20F66.json
~~~

## 验证范围

- 选择 d221ap Erase 身份，核对 BuildManifest SHA-256 及两个 IM4P 的 SHA-384。解压后检查 FAT 表范围、
  互斥性和唯一 arm64 切片；内核是 MH_EXECUTE。9 个 FAT 异常和 2 个截断输入均被拒绝。
  XnuPrelink 的 native_prelink 解析到 239 条元数据，相关组件版本在 qualification.json。没有执行预链接。
- 官方 Context 在临时目录合并 arm64、SM8550、OS 和设备配置，运行 defconfig、feeds、version_env 和
  patches.plan。仅为验证生成临时设备配置，不继承旧 payload、卷 UUID 或打包配置。硬件保留 8 核、
  19.2 MHz、PSCI SMC 和 GICv3。系统标识及显示资源属性逐项比对 Apple DT；未复制 Apple MMIO。
- 固件报告 Darwin 22.5.0 / XNU 8796.122.4~1，公开源码 [8796.121.2](https://github.com/apple-oss-distributions/xnu/tree/xnu-8796.121.2)
  不是同版。DriverKit 和 TrustCache 头文件来源显式指向候选版本，不沿用 17 的默认值。
- series 共 22 项：15 项平台与上游构建补丁（其中 3 项对 8796 调整）、6 项版本兼容补丁及 1 项稀疏索引补丁。
  ArmCpu 使用独立的临时组件副本，不计入 XNU 补丁数。
- 主机核对 ml_processor_info 的 7 个字段、注册参数数量和 idle 回调；第十八轮完成最小组件组合的云端链接。
  这不包含板级深度休眠及依赖显示、GPU 的可选空闲掉电功能。
  当前未校验整个 IPSW、系统卷及设备启动。不得拿原 17 工作流或本报告作为 16.5 刷机依据。

## 云端构建与静态预链接

首轮在创建 port/nx729j-iphone-x-20f66 时运行。从第三轮起，仅当本分支推送的最后一条提交消息以 `[build-20f66] ` 开头时才启动 macOS 作业。普通提交不启动编译。
使用全新、可丢弃的 UniXNU 检出和单独的 probe 目录，禁止覆盖现存 OS 配置。步骤如下：

~~~sh
python3 device/targets/ios-16.5-20F66/cloud.py stage --unixnu UniXNU --board probe
python3 UniXNU/unixnu defconfig nx729j_defconfig -D probe --os ios-16.5-20F66
python3 device/targets/ios-16.5-20F66/cloud.py check --unixnu UniXNU --board probe
python3 device/targets/ios-16.5-20F66/cloud.py cache --unixnu UniXNU --board probe
export NX729J_IIG_SCRIPT="$PWD/device/targets/ios-16.5-20F66/iig8796.py"
iig_dir="$(mktemp -d)/nx729j-iig"
python3 "$NX729J_IIG_SCRIPT" build UniXNU "$iig_dir"
export IIG="$iig_dir/iig"
export NX729J_IIG_RESOURCE="$(xcrun --sdk iphoneos clang -print-resource-dir)"
python3 UniXNU/unixnu build kernel -D probe --os ios-16.5-20F66 --skip-prelink -j 1
python3 device/targets/ios-16.5-20F66/cloud.py output --unixnu UniXNU --board probe
python3 "$NX729J_IIG_SCRIPT" check UniXNU
python3 UniXNU/unixnu build prelink -D probe --os ios-16.5-20F66 --kernelcache "$PWD/UniXNU/out/ipsw/20F66/kernelcache.decompressed"
python3 device/targets/ios-16.5-20F66/cloud.py prelink --unixnu UniXNU --board probe
~~~

工具链和固定版本见工作流。云端从 Apple 官方 IPSW 分段读取 BuildManifest 与 KernelCache，
不上传系统文件或镜像。check 对照主机报告检查 22 项有序补丁和源码版本，output 检查原生输入，
prelink 检查静态候选。qualification.json 只记录本地主机检查。历史原生基线见提交 08d1c4c。

### 20F66 首轮结果与本地变更

[50776297782](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50776297782) 对应 d999846。
Xcode 和配置校验通过，编译依赖时出现 arm64-apple-ios16.5，kernel-bootstrap 终止于
NativeAES currently requires the qualified original AES/crypto prelink closure。
本试编译不引入原厂 kext，不能使用依赖其预链接的 SoftwareAES 服务。仅对临时目标排除该服务及其绑定，
显式保留源码提供方，并验证实际组件列表、配置和归档；不更改原有 17 目标和上游的依赖检查。
在本地以旧、新选项运行上游对应的 shell 判断，分别得到退出码 1、0。仅此项已复测，未重新云编译。

### 第二轮编译与待验证修订

[50777554036](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50777554036) 使用 97200fb。
原生 XNU 编译通过第一轮的依赖检查，随后在 kernel-bootstrap.log 报 Clang 不识别旧版零初始化确认开关。
本地在 12 项平台补丁后追加 xcode26-auto-init-8796.patch，仅删除 makedefs/MakeInc.def 的旧确认开关。
主机验证逐字节核对其余内容未变，特别是 -ftrivial-auto-var-init=zero 仍在。未进行修订后的云编译。

### 第三轮编译

[50778844306](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50778844306) 使用 df866b8。
已进入 BSD 源文件编译。Clang 拒绝长度 1、对齐 8 的 uio_stackbuf_t 数组元素。
8796.121.2 中该声明的 36 个使用点均为 UIO_SIZEOF 字节的栈数组，包括动态长度。
第 14 个补丁将对齐要求放在数组对象，保留 char 元素、UIO_SIZEOF 和 union iovecs 的对齐。

### 第四轮编译

[50780643440](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50780643440) 使用 4cb0be5。
Xcode 26 生成的 OSObject.iig.cpp 引用 8796 没有的 IORPC::kernelContent。
第 15 项补丁参照 Apple xnu-10063.141.1 的 iokit/IOKit/IORPC.h 和 iokit/Kernel/IOUserServer.cpp，
同步两个头文件的 KERNEL 专用字段，并在 8796 的两处内核构造路径传入现有 message。
不改原有消息检查，不替换用户态结构。内核侧结构会扩大，限原生源码构建；
与原厂 20F66 预编译驱动的接口兼容性未经验证，不能直接用于预链接。

### 第五、六轮编译

第五轮 50782169245 未获得运行器。[第六轮 50785049714](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50785049714)
以相同源码重试，kperf_kpc.h:43、45 报 KPC_MAX_COUNTERS 未定义。
8796 的 sample.h 按 KPC 选择字段，但部分采样、日志、AST 和上下文切换代码没有对应判断。
第 16 项补丁保留 KPERF 和普通 AST，KPC 关闭时不引用硬件计数器，不支持的 PMC 请求返回 ENOTSUP。
没有为 SM8550 假设苹果计数器数目。验证脚本仅比较补丁条件段，不代表完整编译。

### 第七、八轮：构建机未分配

50787244111、50790105346 的源码树一致，GitHub 报告 macOS ARM64 容量不足，未执行构建步骤。
改用 GitHub 标准 macos-26-intel 主机和 Xcode 26.6 交叉编译。目标仍为 arm64 / 20F66，
保留 cloud.py 对输出架构的检查。构建主机的架构不代表目标设备的架构。

### 第九轮：串行诊断的依据

50792853898 已进入内核 bootstrap 并应用全部 16 项试编译补丁。日志只保留了等待子任务和
make Error 2，无法确认此前 KPC 报错是否已解决。下一轮使用 -j 1，优先提取带位置的错误，
缺失时只输出首个 make 失败前的有限上下文。保持内核、驱动和 SDK 选择不变。

### 初次构建所需的编译记录

[UniXNU 构建指南](https://unixnu.com/zh/building) 和固定版本的
[kernel.py](https://github.com/UniXNU/UniXNU/blob/733ec93c4b6e41e9b08eef71c7062a9f4758418f/scripts/unixnu/kernel.py#L284-L302)
要求 startup.o.json；bootstrap 非零退出时还需 link.filelist 和 kern/clock.h。
参考 [Apollo 的 20F66 记录](https://unixnu.com/zh/devices/apollo#packaging-findings)
及其 [编译规则](https://github.com/Pistachio-Project/UniXNU-apollo/blob/a7efc0c292d341772ee8d30072ce11b3fe2dafb4/os-profiles/ios-16.5-20F66/patches/xnu-8796/compile-records.patch)，
第 17 项在 8796 的汇编、C、C++ 规则中增加 -MJ $@.json，用当前目标名产生逐对象编译记录。
原有 .d 依赖不变。不采用 Apollo 的 SM8250 配置、iPhone10,3 身份或分区参数。
本地只核对规则和应用顺序，未证明它是第九轮首个错误；第十轮仍运行原 16 项补丁。

### 第十轮：task.c 的 KPC 初始化

[50801959653](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50801959653)
在 osfmk/kern/task.c:1513 报 no member named 't_kpc' in 'struct task'。
task.h 的声明与 task.c 的释放路径已有 #if KPC，创建时的赋值缺少同一条件。
更新第 16 项，仅为这行初始化补上条件，不新增字段。不改变普通 KPERF 或任务布局。
云端拆分 Xcode、Homebrew 和 Python 步骤，复用已有工具，避免每次升级编译 CMake。

### 第十一轮：pmap.c 引用缺失的 sart.h

[50813018793](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50813018793)
在 osfmk/arm/pmap/pmap.c:87 报 arm64/ppl/sart.h file not found。
按上游 ARM64 series 顺序，在 non-apple-cache-monitor 与 non-apple-pmap-field 之间
加入 non-apple-iommu-bootstrap。检查 SART 与 UAT 各自的头文件和初始化调用使用同一条件。
当时共 13 项平台补丁及 5 项移植补丁。上文序号按历史提交记录。未变更 SM8550 硬件配置。

### 第十二轮：libpthread 编译诊断

[50817389579](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50817389579)
已进入组件编译，执行到 archive-05-build-libpthread-kernel，在 kern_support.c 报告 22 条警告和 1 个错误。
上游脚本只向外层日志打印最后 4500 个字符，错误正文不可见。下轮从临时树内对应的逐文件日志
提取首批编译诊断，不上传原始日志。另行加入脚本后续所需的 source-pthread-bootstrap 补丁，
核验注册源文件存在；这不代表已修复 kern_support.c 或已完成链接。

### 第十三轮：libpthread 519 与公开 XNU 8796 的回调差异

[50823891851](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50823891851/job/156853253771)
在 [kern_support.c:670](https://github.com/apple-oss-distributions/libpthread/blob/c0e60fb5ecfc54cf379c261d3f9572cc22ded891/kern/kern_support.c#L670)
需要 proc_get_jit_entitled，但 8796.121.2 的 pthread_callbacks_s 尚无该成员。
参考 [UniXNU 收录的 Apollo 记录](https://unixnu.com/zh/devices/apollo#packaging-findings)
与 [同版补丁](https://github.com/Pistachio-Project/UniXNU-apollo/blob/a7efc0c292d341772ee8d30072ce11b3fe2dafb4/os-profiles/ios-16.5-20F66/patches/xnu-8796/pthread-jit-entitled-callback.patch)，
第 20 项对照 Apple XNU 10063.121.3 的
[接口](https://github.com/apple-oss-distributions/xnu/blob/xnu-10063.121.3/bsd/sys/pthread_shims.h)
和[实现](https://github.com/apple-oss-distributions/xnu/blob/xnu-10063.121.3/bsd/pthread/pthread_shims.c)，
复用旧的单参数槽位，保留 allowlist2 与其余表项。无 task 时返回 false，否则交给 pmap_get_jit_entitled。
公开 8796.121.2 的 ARM pmap 实现返回 false，本补丁不改变它，也不代表运行时支持 JIT。
仅用于本次源码同编，未验证旧二进制的回调语义、预链接或启动；未采用 Apollo 的硬件配置。

### 第十四至十五轮：ArmCpu 的七个可选符号

[第十四轮](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50836131907)
进入原生内核最终链接。[第十五轮](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50843007949)
定位到 ArmCpu.o 的 arm64_platform_{sleep,idle_enter,idle_resume}_hook、native_legacy_panel_off、
native_external_display_active、sheng_system_sleeping 和 sheng_sched_has_active_gpu_render。
[ArmCpu 固定版本](https://github.com/UniXNU/ArmCpu/blob/13a27d44b1693cfe9073af6ab6264f8a307eccf7/ArmCpu.cpp)
使用 weak_import 声明，但本次链接仍要求定义。参见 [UniXNU 电源管理](https://unixnu.com/zh/porting/power)。

cloud.py stage 在全新的 probe/drivers/ArmCpu 中检出同一提交，单独应用 armcpu-no-board-pm.patch，
不纳入 XNU 的 20 项 series。仅对 20F66 原生试编译排除平台睡眠和 PSCI 空闲掉电回调；
保留普通 idleNotify、次级核启动、GIC 和定时器。不添加虚假硬件状态或允许未定义符号。
cloud.py check 核对 UniXNU 实际选择的组件路径和源码 SHA-256。主机已测试重复创建和源码漂移均被拒绝。
不能据此认定休眠、显示、GPU 或真机启动可用。

### 第十六轮：源码组件注册与构建检查点

[50858226738](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50858226738)
通过配置后退出，公开注解没有具体失败命令；不能仅凭未再报未定义符号认定链接成功。
复查发现 source 模式选中了 corecrypto 归档，却没有使用
[官方注册补丁](https://unixnu.com/zh/xnu/patch-reference)。
[上游构建后检查](https://github.com/UniXNU/UniXNU/blob/733ec93c4b6e41e9b08eef71c7062a9f4758418f/scripts/seal-source-crypto-kernel.py#L49)
要求源码提供者入口。按固定 ARM64 序列在 source-machine-layer 前加入未修改的
source-corecrypto14-bootstrap，原有 POST 和完整性检查不变。共 21 项 XNU 补丁，ArmCpu 单独处理。
参考 [NX789J 的分段核验](https://github.com/GIT-LINCC/nx789j-hakios-ios26/blob/2399474bf91ca7bde0b535b628e609440dfd3cf6/scripts/kernel/build_kernel_t117.sh)，
将构建和最终 Mach-O 核验分开。失败时报告未剥离文件大小、摘要、注册符号和候选产物存在性。
不复制其 arm64e 编译参数、板级驱动、分区或镜像。以上为主机检查，未验证运行时自检和启动。

### 第十七轮：注册代码被条件编译排除

[50866997149](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50866997149)
产生 18,336,456 字节未剥离文件，但链接后报缺少显式源码提供者入口，未生成 kernel.macho 或其记录。
[UniXNU 构建脚本](https://github.com/UniXNU/UniXNU/blob/733ec93c4b6e41e9b08eef71c7062a9f4758418f/scripts/build-xnu-4k-baseline.sh#L626)
通过 CFLAGS_EXTRA 传入 -DXNU_SOURCE_CORECRYPTO14=1。
[8796 的 CFLAGS](https://github.com/apple-oss-distributions/xnu/blob/xnu-8796.121.2/makedefs/MakeInc.def#L554)
未读取该变量。第 22 项按 [10063 的写法](https://github.com/apple-oss-distributions/xnu/blob/xnu-10063.141.1/makedefs/MakeInc.def)
在通用 CFLAGS 末尾追加 CFLAGS_EXTRA；未设置时为空，逐对象参数仍在其后。
云端同时检查 prng_random.o.json 中的有效宏、最终内核入口与摘要；失败仅报告宏状态，不输出原始编译命令。
未改动源码提供者、链接后完整性检查或运行时自检。仍为 --skip-prelink 原生构建。

### 第十八轮：原生内核构建通过

[GitHub Actions 50902806765](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50902806765/job/157127326580)，提交 08d1c4c86ff1477048e3f70e029cf97448feb4a7。
ARM64 XNU 8796.121.2 构建和独立产物核验均为 success。检查覆盖 prng_random.o 的编译宏、
Mach-O 格式和架构、源码提供者入口、实际 XNU 版本与摘要一致性。工作流未上传内核文件，
后续预链接需在同一作业重建原生内核。此记录不等于运行时自检，亦不代表系统可启动。

### 预链接输入核对（只读）

本地 iPhone10,6 20F66 的 Libm 常量区与
[Apollo 的 iOS 16.5 记录](https://github.com/Pistachio-Project/UniXNU-apollo/blob/a7efc0c292d341772ee8d30072ce11b3fe2dafb4/package/prelink/emit_prelink_ios16_5.py)
一致：__TEXT_EXEC 相对范围 [0x1054, 0x1520)，1228 字节。完整摘要见 qualification.json。
固定版本 XnuPrelink c9082c97 尚未收录此项。本次仅检查输入，不修改目录或原始内核缓存；
预链接仍需验证组件选择、内核侧 IORPC ABI 和常量区边界。未使用其它机型的硬件或分区配置。

### 静态预链接试验（不用于设备启动）

采用 [Apollo 的 20F66 组件选择](https://github.com/Pistachio-Project/UniXNU-apollo/blob/a7efc0c292d341772ee8d30072ce11b3fe2dafb4/os-profiles/ios-16.5-20F66/profile.toml)
及其 Libm 数据身份，仅适用于相同的原始缓存摘要；保留 D221AP 和 NX729J 自身硬件参数。
加入固定 XnuPrelink 组件的 sparse-index 补丁，使用 4096 字节页，slide 为 -0x1000000。
遵循上游 prelinked 模式，由原始 corecrypto 组件负责启动，避免同时注册两个提供者；
第十八轮的 source 模式保持在原提交。不替换自检，不允许缺失符号，不猜测早期安全初始化地址。

prelink20.py 在当前进程核对 Libm 首尾指令、全段摘要、实际数据引用和直接分支，
将唯一匹配的常量区交给上游清单。主机检查：30 个可执行组件、7 个接口、235530 个 PC 相对编码。
本地用 Python LZFSE 和已验证的两个归档成员复测提取流程；变更边界、内容或加入直接分支的
5 个负向用例均拒绝。产物检查要求可执行段不变、摘要匹配、运行状态仍为未验证。

IORPC 仅完成静态布局核对：原始 arm64 结构长 24 字节，内核 IIG 适配增加指针后长 32 字节，
非内核定义仍为 24 字节。OSDispatchMethod 按值传参，不能只看共同前缀就宣称兼容。
未验证 20F66 原厂组件与此接口的实际交互；不提供启动镜像。

### 第二十轮：静态预链接通过

[Actions 50920490479](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50920490479) / [任务 157187705588](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50920490479/job/157187705588)，提交 d2faae86e9dc7570d45efe40a7073192bf1d72c8。
共耗时 23 分 56 秒；静态预链接步骤 21 秒。Apple 输入、原生内核、稀疏索引和提供者选择、
静态预链接及候选验证全部通过。XnuPrelink 核对 30 个组件的可执行段内容未改变。
候选大小 56,442,880 字节，SHA-256 为 f146e4e5ad51ab664cdf8962d872cca56310041987f186b304ffbdd42fd718fc。

[云端摘要](prelink-run20.json) 与 qualification.json 的主机结果分开记录。云端未上传二进制，
若后续作业需要使用候选文件则必须重新构建。报告中 abi_qualified、runtime_qualified 和 loadable 均为 false。
本地主机另用 libclang 18.1.1 对 arm64-apple-ios16.5 下的独立 IORPC 声明测量：
原字段偏移 0/8/16/20，新增指针偏移 24，两种布局均按 8 字节对齐；不代表跨组件调用已验证。
未生成启动镜像，未写入设备。下一步先核对跨组件 ABI、驱动清单与 UEFI/ADT 输入。

### 恢复 8796 的四字段 IORPC

移除旧的内核扩展字段补丁，保留两份 Apple IORPC.h 和 IOUserServer.cpp。
历史补丁编号按各轮提交记录。参考 [UniXNU 收录的 MH2LM 记录](https://unixnu.com/zh/devices/mh2lm)
和 [shenli99 的 IIG 补丁](https://github.com/shenli99/UniXNU-mh2lm/blob/bd3ee7e04512827ff7da3980a5f0923db47832f4/patches/toolchain/0001-iig-port-auto-iorpc.patch)，仅复用生成器适配，不采用其他板级配置。

iig8796.py 在 macOS 宿主以 Xcode libclang 构建 [Nyktis/iig-port](https://github.com/Nyktis/iig-port/tree/ea6d147d668ca15d490da638012243fcd705f30d)，使用 LLVM 18.1.8 的 clang-c 声明。
iig-pins.json 固定所有输入及顺序应用两项补丁后的 LF 源文件摘要。
通过 IIG 环境变量选择工具，指定四字段生成模式和目标 arm64-apple-ios16.5，不修改 SDK。
拒绝生成实现出现 kernelContent，并要求 OSObject 实现使用 IORPCMessageFromMach。
预链接前比较三个源文件与 XNU Git 原文，分别检查 KERNEL 与非 KERNEL 的结构长度、对齐和字段偏移。
这些是静态检查，不代表已验证原厂组件的调用行为或可启动性。

### 单独构建 20F66 配置下的 NX729J UEFI

本分支提交前缀 `[firmware-20f66] ` 只启动固件作业。按 [UniXNU 固件文档](https://unixnu.com/zh/porting/uefi-firmware)
在新的检出执行上面 stage、defconfig 和 check，使用工作流所列 CLANGPDB 工具。
probe 默认不携带设备脚本或固定文件清单，因此构建前只补齐两项预检输入：

~~~sh
mkdir probe/docs probe/scripts
cp device/docs/pins.json probe/docs/
cp device/scripts/check-nx729j-firmware.py probe/scripts/
python3 device/scripts/stage-uefi.py uefi
python3 UniXNU/unixnu build firmware -D probe --os ios-16.5-20F66 --uefi "$PWD/uefi" --target DEBUG
python3 device/targets/ios-16.5-20F66/check_fv.py uefi
~~~

静态检查限本机型 FDF 布局：3 MiB FD 外卷及其 FV_IMAGE 记录，另查独立 FVMAIN.Fv 的
UniXNU、UniXNUDxe、UniXNURamDiskDxe、DarwinBoot 四个 FFS 文件标识与类型。
不从 FD 解压核验内卷，不推断启动成功。无系统卷、payload、刷写或产物上传。

### 第 22 轮结果与后续固件工具选择

[第 22 轮](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50927054636/job/157209696945)
已通过 22 项补丁、主机 IIG、XNU、IORPC 静态检查、预链接与候选检查。
[云端摘要](prelink-run22.json) 记录 56,442,880 字节候选的摘要及 OSObject 生成结果，
不能替代运行时的跨组件调用验证。第 20 轮为旧布局，结果保留作对照。

第 23 轮在 Intel Mac 安装工具超过 12 分钟。固件作业改用 macos-26 ARM64 和
[LLVM 22](https://formulae.brew.sh/formula/llvm@22)、[LLD 22](https://formulae.brew.sh/formula/lld@22)
预编译包，要求版本均为 22.1.8。内核作业不变。

本地主机从已核对摘要的 D221AP BuildManifest 检查 OS、Cryptex1,SystemOS
及两组 trustcache 和 root_hash 的 6 个路径与摘要字段长度。只核对清单，不获取系统卷、
不产生挂载参数；qualification.json 中 verified_volume_contents 与 storage_configured 仍为 false。

### 第 24 轮：UEFI 独立构建通过

[第 24 轮](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50930299480/job/157220679915)
使用 be3d253，ARM64 工具安装 30 秒，DEBUG 固件构建 3 分 19 秒。
[固件摘要](firmware-run24.json)：FD 3,145,728 字节，外卷末尾空闲 1,483,312 字节。
单独生成的 FVMAIN.Fv 共 9,289,728 字节，四个所需 FFS 文件标识及类型通过。
与第 22 轮是独立作业，不保留二进制，不代表已将内核、ADT 和固件组合或完成启动。
下一步需对同一构建中的内核、ADT、固件和加载器交接条件进行联合检查；
系统卷和独立存储尚未就绪。禁止将硬件 DTB 用作 ABL 启动 DTB。

### 单工作区静态交接检查

使用 `[handoff-20f66] ` 前缀在 ARM64 macOS 上顺序运行原生内核、预链接、package、DEBUG 固件。
[迁移指南第 8 步](https://unixnu.com/zh/porting/migration) 中的 payload 和 bootimg 不在此检查范围。
按上文运行至静态预链接后，准备固件预检文件及 CLANG_BIN，执行：

~~~sh
python3 UniXNU/unixnu build package -D probe --os ios-16.5-20F66 --target DEBUG
python3 UniXNU/unixnu build firmware -D probe --os ios-16.5-20F66 --uefi "$PWD/uefi" --target DEBUG
python3 device/targets/ios-16.5-20F66/check_fv.py uefi
python3 device/targets/ios-16.5-20F66/handoff.py UniXNU probe uefi
~~~

handoff.py 核对包内 3 个 EFI 文件的 AARCH64 PE 类型、FD 外卷和独立 FVMAIN。
按固定 BuildManifest 核对两个原版 trustcache，逐字节比对 UniXNU 打包结果。
使用上游 DarwinBoot/Test 的主机测试方式，从本次固件所用源码取 ParseKernel、
AdtNode、AdtWindowConsistent、ValidTrustCaches 和 PlaceImage，编译到临时主机库。
将同轮 kernel.macho、NX729J 测试 ADT 和原始信任缓存送入解析器；另检查四种不完整输入会失败。
ADT 使用合成标识，无根卷匹配；只在比较解码结果时排除两次独立生成的随机种子值。
相对布局不代表 EFI 实际分配。未提供 Data ramdisk、系统卷或设备执行环境，不写设备。

### 20F66 卷索引与连续内存上限（主机）

在各仓库的父目录运行（下例设备仓库为 device，使用固定版本源码及已检出的 DarwinBoot）：

~~~sh
T=device/targets/ios-16.5-20F66
python3 "$T/test_inputs.py" UniXNU -v
python3 "$T/volume_index.py" --unixnu UniXNU
python3 "$T/window_bounds.py" --unixnu UniXNU --uefi uefi
~~~

[卷索引](volume-index.json)：默认通过上游 IPSW RangeFile 读取 Apple 归档，可用
`--ipsw FILE` 指定本地完整归档。固定清单后，两个 229 字节 root_hash 均通过 SHA-384。
主卷为 ZIP stored；按上游 `scripts/unixnu/udif.py` 检查尾部、表及数据范围，
6 表、3633 个块连续覆盖 5628790272 字节。未读取所有数据块或验证整个 DMG 摘要。
Cryptex1,SystemOS 采用 DEFLATE，未读取尾部，逻辑大小未知。不得按 ZIP 成员大小规划分区。

[连续内存](window-bounds.json)：参考[平台适配](https://unixnu.com/zh/porting/platform)
和[设备树](https://unixnu.com/zh/porting/device-tree)。只统计临时打补丁的 NX729J
MemoryMapLib 低位 DDR 中明确的 AddMem / SYS_MEM / Conv。两段被 ramoops 分隔，
最长 128712704 字节。按固定 DarwinBoot AllocateWindow 对齐，假设内核基址余数为零，
最佳上限为 97255424 字节，低于默认 256 MiB。Kernel 描述符是 Reserv，不计为空闲。
这不是 EFI 分配失败的实测：RamManagerDxe 可根据运行时 RAM 分区和内存图增加可用范围。
需在负载占用后检查 GetMemoryMap、实际内核基址及 AllocatePages 返回值；不改保留区，
不将高位 DDR 当作连续扩展。静态交接的相对布局检查不代替此项。

### 第 26 轮通过；下一项为 FAT 负载回读

[第 26 轮](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50933890443/job/157232860297) 的[同轮摘要](handoff-run26.json)：
内核 15 段，交接布局使用 72400896 字节，四种错误输入均被拒绝。
同一 runner 构建 package 和 DEBUG 固件，仍未在真实 EFI 中分配内存或运行内核。

按[迁移指南第 8 步](https://unixnu.com/zh/porting/migration)，后续
[handoff-20f66] 作业把主机检查推进至 payload。安装 mtools，以上文同一构建目录执行：

~~~sh
python3 device/targets/ios-16.5-20F66/handoff.py UniXNU probe uefi --fat
~~~

调用固定版 unixnu.payload，在临时 20F66 配置中指定 64 MiB FAT、单核参数和合成平台标识；
不用 17 的卷标识。只在构建机上用 mcopy 读回菜单、内核、ADT 和原版 trustcache，
检查文件集合、内容和摘要，比较新生成 ADT 时只排除 256 字节随机种子的值。
将回读 ADT 交给 DarwinBoot 主机解析器。未配置根卷或 Data，不生成 boot.img，不上传二进制。
64 MiB 是本次 FAT 测试容量，不代表系统卷或已验证的启动分区占用。

### 独立 UEFI 空负载检查

[启动验证阶段 1–2](https://unixnu.com/zh/porting/bring-up)：提交标记 [empty-20f66]
复用独立固件作业，不编译 XNU。按独立固件步骤生成 DEBUG FD 后，将固定 LLVM 工具放入 PATH：

~~~sh
python3 device/targets/ios-16.5-20F66/test_empty_boot.py uefi
python3 device/targets/ios-16.5-20F66/empty_boot.py UniXNU probe uefi
~~~

使用 UniXNU bootimg 的 --ramdisk none 和固定的 Resources/DTBs/nx729j.dtb，
不是生成 ADT 的 hardware.dtb。固定 BootShim 会从源 FD 末尾之后探测 UNXNFAT1；
空负载不保证那里有有效映射。仅在临时空负载版本中省去这一探测，仍清零 mailbox
并同步缓存，原始源码与正常负载路径不变。不得将这个版本用于携带负载的镜像。
独立解包检查 v4、ARM64 头、FD、固件 DTB、空 ramdisk、报告摘要与原厂 96 MiB 参考上限。
mkbootimg 的 4096 字节全零签名占位不等于有效签名。临时镜像随检查结束删除，不上传。
这不是 9008 方案；不证明 ABL 接受、固件显示、菜单或存储可用。

### 负载回读通过；固件日志准备情况

[第 28 轮](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50937003650/job/157243321129) 同轮通过预链接、固件、64 MiB FAT 回读和 DarwinBoot 主机检查，
[结果](payload-run28.json)仅记录本轮摘要。未执行 EFI 内存分配或设备启动。

按[日志集成指南](https://unixnu.com/zh/porting/log-capture)复核，固定固件的
SiliciumPkg.dsc.inc 在 DEBUG 下使用 BaseDebugLibSerialPort 和 FrameBufferSerialPortLib，
只是源码中的输出路径，不代表屏幕可见。UniXNU 内置配置包括 Tools；当前 NX729J 固件
未接入 AdvancedLogDxe 和 Advanced Logger 收集端。固定 Mu Plus 版本具有
AdvancedLoggerAccessLib 和 QrEncoderLib；仅添加菜单不能建立日志协议。
下一步独立验证 DXE 日志收集、插件加载与导出，再考虑内核交接测试。

### 第 31 轮：独立空负载镜像主机检查通过

[运行记录](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50944124910/job/157267254587)及[摘要](empty-run31.json)：3 MiB DEBUG FD、224 字节临时
BootShim 和固定固件 DTB 组成 2490368 字节 v4 测试镜像，ramdisk 为零，签名为占位。
未与第 28 轮 FAT 组合，不含内核；检查后删除临时镜像。此结果不能证明设备接受镜像。

## 本地留存准备 · NX729J UEFI 空负载

状态：已完成导出和回读的合成测试。第 31 轮只留摘要；本机没有该轮镜像。
本次没有上传或保留任何测试二进制，不接触设备。此功能不生成 iOS 系统卷。

需要本地构建环境（可运行 UniXNU 固件流程的 macOS 或 Linux）、已准备的
UniXNU、probe 和 uefi 源码树以及同次 DEBUG 构建的 SILICIUM_UEFI.fd、FVMAIN.Fv。
以下从各检出目录的父目录执行。T 是本设备仓库的目标子目录，输出新目录的父目录必须存在。
选择本机非同步、非网络、Git 仓库外的路径，不要放在原始分区备份目录。

~~~sh
T=nx729j-ios165/targets/ios-16.5-20F66
python3 "$T/test_empty_boot.py" uefi
python3 "$T/test_local_retention.py" uefi
python3 "$T/empty_boot.py" UniXNU probe uefi --keep-local "$HOME/NX729J-UEFI-local-01"
python3 "$T/empty_boot.py" --verify-local "$HOME/NX729J-UEFI-local-01"
~~~

不传 --keep-local 时仍在临时目录中验证后清理。导出模式拒绝 CI、Git 目录和已有目的地。
只有镜像、固件外卷及独立 FVMAIN 检查通过后才创建目录，写入 NX729J-UEFI-empty-test.img、
manifest.json 和 SHA256SUMS，随后再次从磁盘读取。中断或验证失败的目录不得使用；
再试请换新目录。校验和只用于完整性检查，不证明签名、设备兼容性或可恢复性。
保留控制台打印的摘要作为独立对照；没有 XNU 和 Data，不是刷机包。

## 单次加密交付 · 空负载 UEFI

只在本分支显式使用 [sealed-20f66] 加空格和一次性 64 位十六进制接收公钥时触发。
不改变普通构建、[empty-20f66] 或本地导出。使用 PyNaCl 1.6.2 SealedBox 封装本轮
校验通过的空负载测试镜像和精简清单，附提交号和运行 ID。只将 NX729J-UEFI.sealed
作为 Actions 产物保留 1 天。私钥只在接收端；不上传明文镜像、设备备份、日志或 iOS 数据。
接收端另核对 Actions 作业注解的镜像摘要、提交号、运行 ID 和本地回读结果。
解密不代表固件签名或实机启动成功。离线合成测试：test_local_retention.py uefi --sealed。

### 第 33 轮：从实际空负载镜像检查嵌入的固件主卷

对[第 33 轮](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50947029471)
解密后的本地目录运行（INPUT 是含 manifest.json、SHA256SUMS 和测试镜像的目录）：

~~~sh
python3 device/targets/ios-16.5-20F66/check_embedded.py "$INPUT" --sha256 dbccbb7c444bb4ef159dbe5c8f345c6f9615f55df1079c18d900076b21be22ae
~~~

[脱敏检查结果](embedded-run33.json)：在内存内解开 v4 的 gzip 和固件的 LZMA GUID 段，
嵌入的 9289728 字节 FVMAIN 与同轮单独构建的摘要一致。检查 108 条 FFS 记录及
13 个关键模块的 GUID、类型、名称、AArch64 PE32+ 架构和子系统。不是加载或执行测试。
没有 AdvancedLogDxe。SimpleFbDxe 的存在不代表画面有效；UFSDxe 属于固件，
并非 XNU 存储驱动。签名为占位。没有验证设备引导、用户态或分区恢复。

### DEBUG 日志试验（仅加密空负载任务）

第 33 轮的设备持有人报告菜单可见，未取得日志。参照
[官方日志步骤](https://unixnu.com/zh/porting/log-capture)，在 stage-uefi.py 之后、
build firmware 之前对一次性 checkout 运行
**python3 device/targets/ios-16.5-20F66/stage_logger.py uefi probe**。
复核基础固件散列，再使用固定的 DSC/FDF 输出摘要。仅更新 probe 内的预检副本。
Common/Mu 已在包路径内。DXE Core 通过 AdvancedLoggerLib 申请 64 页内存并提供协议；
UniXNU 相关组件单独启用 DEBUG_INFO，保留平台串口后端。无固定日志地址、磁盘写入器或 USB 终端。
内置空负载配置已有 Tools，不另造系统卷或菜单配置。

对本地镜像沿用上一节的命令并加 --require-logger。静态检查插件 PE 及协议引用，
不等价于安装协议或成功采集。实机选择 Tools → Advanced Logger；
在复位之前用另一台设备连续扫码保存 .log，检查 UNIXNU: 和驱动状态。
没有该项与出现 no log 分别记录。不要将实际日志、设备标识或分区备份提交至仓库。

### 阶段 3：独立的 20F66 带负载菜单试验

[第 35 轮](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50951717390) 主机校验通过。
设备持有人报告菜单与二维码可用，单帧包含 DXE 加载记录，不足以确认全部驱动状态。原始记录不进入仓库。

[官方阶段 3](https://unixnu.com/zh/porting/bring-up)：仅显式提交标记
**[handoff-20f66] stage3 接收公钥** 在联合构建中使用 stage_logger.py 及
**handoff.py UniXNU probe uefi --fat --stage3**。保持原版完整 BootShim，
由上游 payload.write_volume 和 bootimg.build 写入自定义菜单和 UNXNFAT1 传输。
检查头部、固件、DTB、分块范围、解压全卷和四个文件后仅上传密文一天。
此前的 --fat 独立检查和空载工作流仍不生成此类产物。

入口标记 NX729J 20F66 - Stage 3，默认 Tools，XNU 需要确认。先核对菜单和日志中的
配置路径、内存盘及驱动状态；内核交接属下一阶段，未包含根卷和 Data。不要将空载校验器用于本镜像。

### Run 37

[云构建](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50956903346/job/157309722316) · 源码 <code>4c501339ade729749c00974daa586843e764db90</code>。

- **主机**：11,902,976 字节 Android v4 镜像。下载解密后，64 个分块解出 64 MiB FAT；
  核对了配置、预链接内核、ADT 和原版信任缓存。镜像 SHA-256 为
  <code>ba2de7e547d940222f5739360474f517351ab2f271284f8b31e4a4f6aa979aea</code>。
- **实机**：仅更新 boot_a，完整 96 MiB 回读与预期逐字节一致，boot_b 和对应 LUN 主备 GPT 未变。
  重启命令未收到肯定回执，未重复发送。设备持有人随后确认 <code>NX729J 20F66 - Stage 3</code>、
  <code>config: \EFI\UniXNU\unixnu.toml</code> 和 <code>XNU - iOS 16.5 (20F66)</code> 均可见，菜单未显示错误。
- **范围**：这证明固件读取了负载配置。文件摘要来自主机检查，非加载器实机测量。
  未取得本轮完整固件日志，不据此判定驱动、内核或用户态正常。
- **阶段 4 实机**：进入 DarwinBoot 交接页，EL1、256 MiB 窗口、1116×2480、4464 字节行跨度、32 bpp。
  照片未覆盖右下角，持有人另行确认绿色小方块出现且交接页保留。
  固定版本 [DarwinBoot](https://github.com/UniXNU/DarwinBoot/blob/28bf7aead2e1aa5db8433c58db5d3c9bad8bc71d/DarwinBootPkg/Driver/Entry.S)
  在退出启动服务后、缓存维护与跳转前绘制该方块。屏幕入口偏移 0x3600488、首字 0x140006f5 与本地解出内核一致。
  固件末行不是 XNU panic。无证据说明 XNU 已执行或正在等根卷。

### 阶段 5 入口探针（第 38 轮）

仅显式提交标记 **[handoff-20f66] stage3 entry 接收公钥** 启用。stage3 表示沿用上轮传输封装，
不是阶段 5 成功标记。菜单标题为 NX729J 20F66 - Entry probe，仍默认 Tools，需手工确认启动。

常规预链接和 FAT 检查通过后，在临时内核副本运行固定的 UniXNU
[入口探针](https://github.com/UniXNU/UniXNU/blob/733ec93c4b6e41e9b08eef71c7062a9f4758418f/scripts/patch-xnu-entry-probe.py)
并指定 --no-reset。只观察入口和开启 MMU 前两个位置，不替换 panic 处理器，不设置定时复位。
核对原始分支、唯一 MMU 序列、跳转目标、内存屏障和改动范围；用新副本执行 DarwinBoot 主机解析及最终 FAT 回读。
保留原版信任缓存，不改变 ADT 配置、启动参数、根卷或 Data 策略。交付规则仍为单个密文保留一天。

看右下角从左到右：绿 = 固件交接，蓝 = XNU 已执行入口探针，品红 = 已到开启 MMU 前。
缺色不能独自证明挂死位置；出现品红也不证明 MMU 已开启。若出现新日志，优先记录最后明确的内核检查点。

第 38 轮（139db943）：主机解码 64 个分块，复原临时副本后其摘要与同轮预链接文件一致。
设备持有人观察到绿、蓝、品红，已进入 XNU 并到达开启 MMU 前的检查点。未记录内核版本输出。

### MMU 开启后的 6 秒定时复位试验

仅显式 **[handoff-20f66] stage3 entry mmu6 接收公钥** 启用；无定时复位的入口试验保持不变。
[官方诊断步骤](https://unixnu.com/zh/guide/debugging#green-bar)对应固定版入口脚本参数
<code>--reset-delay 6</code>，不设置 reset-after，不改变内核参数或卷配置。
标题 NX729J 20F66 - MMU reset 6s，默认 Tools，不倒计时。仅手动确认 XNU 后执行试验。

从品红出现开始计时。约 6 秒后自主重启支持已越过 MMU 切换并走到计时点；不说明平台驱动或用户态已就绪。
若未重启，不能单独归因于 MMU：还需区分计数器访问、固定 19.2 MHz 假设和 PSCI 调用是否生效。
如果停在菜单，不重复选择。记录时延、最后画面及是否返回菜单。不要用持久化分区写入代替本检查。

第 39 轮（5fc5bc99）设备持有人确认自动重启，符合 MMU 后复位预期；没有精确时延记录，不能排除非探针重启。

### 阶段 5：虚拟内存初始化返回试验

仅显式 [handoff-20f66] stage3 entry vm9 接收公钥 启用。沿用上游
[入口探针复位](https://unixnu.com/zh/guide/debugging#green-bar)，参数为
<code>--reset-delay 9 --reset-after _arm_vm_init --in _arm_init --occurrence 1</code>。
使用同轮 Mach-O 符号验证调用点，确认移走了上一轮 MMU 后的复位点，并验证调用目标、返回后的计时与复位指令。
菜单为 NX729J 20F66 - VM init reset 9s，默认 Tools。只手动启动 XNU 一次。
9 秒从函数返回后算起；品红方块出现得更早，用它作观测起点。记录熄屏耗时与是否自行重启。
若未按预期复位，不能断定在函数内停住，应另测调用之前。未启用系统卷或数据卷。

第 40 轮（df79fe52）实机从品红出现到自动重启约 9 秒或稍久，回到菜单。符合虚拟内存初始化返回后复位的预期。

### 阶段 5：第二次平台初始化返回试验

仅显式 [handoff-20f66] stage3 entry pe12 接收公钥 启用。对应固定版脚本
<code>--reset-delay 12 --reset-after _PE_init_platform --in _arm_init --occurrence 2</code>。
主机按同轮符号区别第一次和第二次调用，检查串口、控制台和 printf 初始化调用在两者之间。
后一次调用返回才开始 12 秒计时；不保留 MMU 或 VM 返回处的复位。菜单为 NX729J 20F66 - PE2 reset 12s。
仅手动启动一次，记录品红至熄屏耗时、自主重启和可见内核输出。复位不能单独证明控制台可读或平台驱动匹配 ADT。
无定时复位时检查最后可见行，并在两次验证点之间继续定位，不直接归因于平台函数。不含系统卷或 Data。

第 41 轮（7246e8a）实测仍为 DarwinBoot 交接页，未见新内核文字或预期复位。
主机核对：该版有内存消息缓冲相关符号，未识别到已配置的 UFS 持久化写入器。
9008 只读检查没有取得可归属该次运行的内核快照。没有将固件复位记录、旧加载器输出当成 XNU 证据。

### 阶段 5：串口初始化返回试验

仅显式 [handoff-20f66] stage3 entry serial9 接收公钥 启用。固定上游脚本参数：
<code>--reset-delay 9 --reset-after _serial_init --in _arm_init --occurrence 1</code>。
从同轮符号及调用顺序定位，核对 _PE_consistent_debug_inherit 后紧接 _serial_init。
只保留一个定时点，沿用第 40 轮的 9 秒；不改变串口驱动或启动参数，不增加设备存储写入。
菜单标题 NX729J 20F66 - Serial reset 9s，默认 Tools。手动选一次 XNU，记录品红到熄屏及是否返回菜单。
若按期重启，说明路径符合串口初始化已返回，不代表有可读串口。之后再定位控制台初始化。
若未重启，先测 _serial_init 调用前；不要假定已执行该调用或发生 panic。

第 42 轮（a913182）实机观察到自动重启，未记录耗时，也未看到新文字。
只读对照未发现可归属该次运行的 XNU 快照，固件复位信息不足以识别内核调用点。

### 阶段 5：控制台创建返回试验

仅显式 [handoff-20f66] stage3 entry console9 接收公钥 启用。固定上游脚本参数：
<code>--reset-delay 9 --reset-after _PE_create_console --in _arm_init --occurrence 1</code>。
检查 _serial_init、_PE_create_console、_PE_init_printf 与第二次 _PE_init_platform 在本轮内核中的调用顺序。
本轮只有控制台创建函数返回后的一个复位点，不保留串口返回计时器。没有新增存储写入器或根卷。
菜单 NX729J 20F66 - Console reset 9s，默认 Tools。仅手动选一次 XNU，记录品红到熄屏的时间。
若按期重启，下一步区分 printf 与平台初始化；若不重启，先区分进入控制台之前与函数内。
返回并不等于视频控制台已显示内容。

<a id="dt-panic"></a>
### 阶段 5：排除不属于本板的 panic RAM 映射

第 43 轮（ef5d9f1）未见预期复位或新文字。未取得 panic，不能认定实际执行到哪条指令。
主机复核 64 块和预链接内核，发现 PE_create_console 在进入 initialize_screen 前仍以
BCM2837.h 的 0x3c0fc000、0x4000 调用 ml_io_map_wcomb，随后有读和清零路径。
该范围不在板级声明的 DRAM 中，镜像也没有 pram 预留。此前已有 native-dt-panic-region.patch，
但仅应用补丁并不会改变默认值。不要继续用旧固定地址做控制台测试。

按 [UniXNU 配置](https://github.com/UniXNU/UniXNU/blob/62815157e9bd44a910fa8c727ad0f631d834796f/docs/zh/guide/debugging.md#L266-L272)
启用 CONFIG_XNU_DT_PANIC_REGION=y，核对解析变量、编译记录、内核属性名和实际 ADT。
无 pram 应在 panic 区域映射前返回，保留后续视频初始化，不添加任何假地址。
参考 [NX789J 的检查点](https://github.com/GIT-LINCC/nx789j-hakios-ios26/blob/2399474bf91ca7bde0b535b628e609440dfd3cf6/patches/xnu-12377/xnu-12377-nx789j.patch#L2619-L2646)
区分首条 kprintf、串口选择、控制台创建和后面的 printf。该机有自己的 pram，
不能照搬其清零代码、显示映射策略或物理地址。

仍用 console9，仅菜单改为 NX729J 20F66 - Console DT 9s，计时点、延迟和启动参数不变。
若仍不重启，应在调用前单独取证，不能预设故障位于函数内。没有存储写入器或系统卷。

同 SoC 的 [fuxi 移植记录](https://github.com/UniXNU/UniXNU/blob/62815157e9bd44a910fa8c727ad0f631d834796f/docs/zh/devices/fuxi-kashewaro.md#L165)
也记录了固定 panic 地址与主机检查方法。其系统版本与本机不同，不作为 NX729J 的实机证据。
第 44 轮 51000227592 因托管 macOS 未分配而取消，无编译或设备结果。使用相同构建输入重试。
