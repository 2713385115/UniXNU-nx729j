# NX729J · iOS 16.5 (20F66) / iPhone 14 Pro Max · 本地验证

本目录是输入验证，不是可启动系统。官方 [arm64e 支持表](https://unixnu.com/zh/porting/arm64e) 当前没有 NX729J。
上游 UniXNU 733ec93c 在 profiles/os 没有 20F66，现有 arm64e 补丁面向 12377。
profile.toml.in 故意没有安装到 UniXNU；设备仓库根目录的 17 配置只保留作对照。
不要直接使用此前的 17 编译工作流，也不能把本目录当成已可用的 --os 16。

## 本次证据

- 只取 Apple IPSW 的目录、BuildManifest、DeviceTree 和 KernelCache。校验了两个 IM4P 的 SHA-384 与
  BuildManifest 一致，并检查解压后的 arm64e Mach-O 和版本字符串；未下载或校验整个 IPSW，也未验证系统卷。
- 实际固件为 Darwin 22.5.0 / XNU 8796.122.4~1，目标 T8120。公开源码候选为
  [xnu-8796.121.2](https://github.com/apple-oss-distributions/xnu/tree/xnu-8796.121.2)，并非同一个版本。
- D74AP / iPhone15,3 来自固件设备树。只把型号和产品字段用于离线 ADT 测试。物理板仍是 nubia,nx729j / qcom,sm8550；
  核对 8 个 CPU 亲和值及 GICD/GICR 地址。没有读取或复制 Apple 的 MMIO。没有导出可引导 ADT。
- 本机只读 ADB：SoC ID 519、在线 0–7、4096 字节页。/proc/cpuinfo 的八个条目都报告 paca、pacg、bti；
  Android 的系统级能力标志不等于 XNU EL1 功能测试。EL1 寄存器可用性、各核 EL0/EL1 行为尚未验证。
- 仅抽查 10 个构建/平台补丁：4 个可以在公开候选上直接应用。已对外部静态库依赖补丁改用 8796 的
  .unstripped 目标，而非 12377 的 .unstripped.noctf；5 个补丁在临时副本上依次通过，未执行内核编译。
  8796 已包含 BCM2837 机器配置，不能重复新增。其余不匹配并非都必须移入，需按版本逐项判断。

## 复现（只在主机运行）

Python 3.11+、lzfse 0.4.2.post1、Git。用 docs/pins.json 对应的 UniXNU 检出、profile.toml.in 指定的 Apple XNU 候选检出，
以及本仓库 NX729J 生成的 hardware.dtb（SHA-256 在 docs/host.json）。下列命令从设备仓库根目录执行。
第一步取三个已列出的归档成员，直接传文件路径即可，不需要解开系统卷。IPSW URL 在 profile.toml.in。

~~~sh
python3 targets/ios-16.5-20F66/verify.py \
  --unixnu ../UniXNU --xnu ../xnu-8796-host \
  --manifest /path/to/BuildManifest.plist \
  --kernelcache /path/to/kernelcache.release.iphone15 \
  --device-tree /path/to/Firmware/all_flash/DeviceTree.d74ap.im4p \
  --hardware /path/to/hardware.dtb --report /tmp/nx729j-host.json
~~~

脚本在临时副本中检查补丁，拒绝不匹配的源版本、内核和设备树。不发送 ADB 命令，不写手机。
后续先核对 8796 的构建规则、平台时钟和 CPU 接口，再核对驱动 ABI 与预链接依赖。未证明可运行，不进入 9008。
