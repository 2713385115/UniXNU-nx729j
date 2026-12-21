# NX729J port
Read README.md, porting.toml and https://unixnu.com/porting/migration before edits.
Keep board data separate from SoC, architecture and OS profiles. Run the host
checker after changes. Do not use the hardware DTB as the UEFI boot DTB.
Never apply old raw userdata offsets, sheng parts, or NX789J MMIO here.
Separate device observations from host evidence; do not store device identities.
