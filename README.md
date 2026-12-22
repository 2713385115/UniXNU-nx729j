## 当前分支：iOS 16.5 20F66 / iPhone X（iPhone10,6 / D221AP）（阶段 5：XNU 入口已执行）

[第 43 轮](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50994154779) 未见预期重启或新文字。
实包核对发现控制台创建仍使用 BCM2837 固定 panic RAM 地址，不适用于本板。不要复测旧镜像。
下一项：使用设备树 panic 区域选择，保持同一个控制台返回检查点；见 [20F66 对照说明](targets/ios-16.5-20F66/README.md#dt-panic)。

[第 42 轮](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50989880710) 观察到自动重启，无新文字，未实测耗时。现象符合 _serial_init 返回后复位，不能证明已经有串口输出。

[第 41 轮](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50981208452) 未观察到预期的 12 秒重启或新内核文字。不能由此判断已经 panic 或卡在第二次平台初始化内部。
9008 能读取已有固件记录，不等于有 XNU 持久化日志。

[第 40 轮](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50975326097) 在品红标记后约 9 秒或稍久自动重启回菜单，支持 _arm_vm_init 已返回。

[第 39 轮](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50970446692) 使用 MMU 开启后的 6 秒复位探针，设备持有人确认自主重启，未记录精确时间。
未验证用户态。

[第 38 轮](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50962579603) 在实机显示绿、蓝、品红三个小方块。
已确认 XNU 入口和开启 MMU 前的检查点。该轮未设置定时复位，未挂载系统卷。

[第 37 轮](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50956903346/job/157309722316) 已生成带预链接 XNU、ADT 和原版信任缓存的组合测试镜像。
设备持有人确认菜单标题、配置路径和 XNU 入口，选择后看到 DarwinBoot 交接页及右下角绿块。
[实测范围和下一检查点](targets/ios-16.5-20F66/README.md#run-37)：第 37 轮只确认到 DarwinEnter；镜像不含系统卷或 Data。

[第 31 轮](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50944124910/job/157267254587)通过独立空负载 v4 镜像的主机打包与回读（[摘要](targets/ios-16.5-20F66/empty-run31.json)）。仅 DEBUG 固件，不含 XNU，未保留镜像，未实机启动。

[第 28 轮](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50937003650/job/157243321129)通过 64 MiB FAT 负载回读及 DarwinBoot 主机检查（[摘要](targets/ios-16.5-20F66/payload-run28.json)）。无根卷、Data 或实机启动结果。

[第 26 轮](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50933890443/job/157232860297)同轮通过 XNU、静态预链接、package、DEBUG 固件及 DarwinBoot 主机解析（[摘要](targets/ios-16.5-20F66/handoff-run26.json)）。尚未验证实际 EFI 分配或系统启动。

见 [20F66 说明](targets/ios-16.5-20F66/README.md) 和 [验证报告](targets/ios-16.5-20F66/qualification.json)。
20F66 通过临时配置解析和 22 项有序补丁检查。[第二十二轮](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50927054636/job/157209696945)使用主机侧 IIG、保留 24 字节 IORPC，已通过内核编译、静态预链接及候选校验（[报告](targets/ios-16.5-20F66/prelink-run22.json)）。[第十八轮](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50902806765/job/157127326580)通过原生内核构建及独立产物检查。[第二十轮](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50920490479/job/157187705588)通过 20F66 静态预链接和候选文件校验（[报告](targets/ios-16.5-20F66/prelink-run20.json)）。[第 24 轮](https://github.com/2713385115/UniXNU-nx729j/actions/runs/50930299480/job/157220679915)单独构建并检查 3 MiB NX729J DEBUG 固件（[报告](targets/ios-16.5-20F66/firmware-run24.json)）。以上第 24 轮及之前的结果不包含组合启动镜像。云端试编译使用 [ios165.yml](.github/workflows/ios165.yml)。以下 21H461 内容和 package.yml 仅作旧基线，不用于 16.5。

---

# RedMagic 8 Pro+ · NX729J / SM8550

16+512 机型的 UniXNU schema 2 重建版，先验证 iPadOS 17.7.11 / 21H461、XNU 10063.141.1、4 KiB 页。
这是平台验证源码，不是刷机包。父提交 46add97d 保留旧版历史，旧版 launchd / Data 记录不代表本分支已启动。
26 系列须另做 OS 配置和 ABI 验证。

## 云构建

依据 [官方迁移指南](https://unixnu.com/zh/porting/migration)、[固件集成](https://unixnu.com/zh/porting/uefi-firmware)、
[macOS runner](https://unixnu.com/zh/building) 和 [打包规范](https://unixnu.com/zh/porting/packaging)。
设备仓库 Actions → NX729J 21H461 build；首次创建 port/nx729j-v2-21h461 分支触发一次。
从 202c065 更新至换行修复版额外触发一次。Re-run jobs 只重跑原提交；workflow_dispatch 需要默认分支也有该工作流。
macos-26 / Xcode 26，先核对 ADT 和输入，再独立构建 UEFI 与 XNU。结果和哈希写入运行摘要；不上传二进制。
官方 templates/package.sh 原样保留，目前仅 --dry-run。未生成 boot.img。

## 重现

在同一父目录中准备 device（本仓库）、UniXNU/UniXNU 检出为 UniXNU、UniXNU/uefi-sheng 检出为 uefi。
提交见 docs/pins.json。Python 3.11+、Git、dtc，其他依赖见 .github/workflows/package.yml。

~~~sh
python3 UniXNU/unixnu defconfig nx729j_defconfig -D device
python3 UniXNU/unixnu fetch sm8550 -D device
python3 UniXNU/unixnu tree -D device
python3 device/scripts/test-patch-order.py -v
python3 device/scripts/verify-host.py --unixnu UniXNU --uefi uefi
python3 UniXNU/scripts/porting-record.py check --device device
~~~

若已初始化 Binaries 和 Silicium-ACPI，可在 verify-host.py 追加 --inputs uefi 核对 205 份文件。
原厂 10.0.11 A 包仅本地检查，需要 libfdt；可用 --libfdt 指定动态库。
只读 vendor_boot.img、dtbo.img、gpt_main0.bin、gpt_main4.bin。

~~~sh
python3 device/scripts/verify-stock.py --unixnu UniXNU --uefi uefi --stock /path/to/stock
~~~

stage-uefi.py 只用于全新可丢弃的固件检出，会规范四个源文件换行并应用补丁。云端编译入口：

~~~sh
python3 device/scripts/stage-uefi.py uefi
python3 UniXNU/unixnu build firmware --target DEBUG -D device --uefi "$PWD/uefi"
python3 UniXNU/unixnu build kernel -D device
~~~

## 证据范围

[硬件核对](docs/reference/nx729j-dtb-facts.md) · [主机报告](docs/host.json) · [原厂数据复核](docs/stock.json)。
硬件 DTB 仅供生成 ADT，不能替代 ABL 固件 DTB。离线 ADT 用测试标识，不导出。
启动参数 cpus=1。未启用 XNU UFS、GPU、显示、触控驱动或 Data 挂载。
下一步核验 FD 容量、EFI 内存图、DarwinBoot 可用窗口、payload 和独立根卷位置。
不按旧仓库偏移写 Android userdata，不提供 9008 写入脚本。
