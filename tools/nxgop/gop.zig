const std = @import("std");
const u = std.os.uefi;
const Gop = u.protocol.GraphicsOutput;

fn show(comptime fmt: []const u8, args: anytype) u.Status {
    const out = u.system_table.con_out orelse return .Unsupported;
    var text: [256]u8 = undefined;
    const line = std.fmt.bufPrint(&text, fmt, args) catch return .InvalidParameter;
    var wide: [257]u16 = undefined;
    for (line,0..) |c,i| wide[i]=c;
    wide[line.len]=0;
    return out.outputString(@ptrCast(&wide));
}

pub fn main() u.Status {
    const st = u.system_table;
    const bs = st.boot_services orelse return .Unsupported;
    var ptr: ?*anyopaque = null;
    var status: u.Status = .Unsupported;
    if (st.console_out_handle) |handle| status=bs.handleProtocol(handle,&Gop.guid,&ptr);
    const via_console = status == .Success and ptr != null;
    if (!via_console) {
        ptr=null;
        status=bs.locateProtocol(&Gop.guid,null,&ptr);
        if(status != .Success) return status;
    }
    const g: *const Gop = @ptrCast(@alignCast(ptr orelse return .Unsupported));
    const m=g.mode;
    if(m.size_of_info < @sizeOf(Gop.Mode.Info)) return .Unsupported;
    const i=m.info;
    status=show("\r\nNX729J GOP 5-33 [{s}]\r\nMode {d}  {d} x {d}\r\nFB 0x{x}  Size 0x{x}\r\nPixels/line {d}  Format {d}\r\nReturn to menu in 8s\r\n",
        .{if(via_console) "console" else "fallback",m.mode,i.horizontal_resolution,i.vertical_resolution,m.frame_buffer_base,m.frame_buffer_size,i.pixels_per_scan_line,@intFromEnum(i.pixel_format)});
    if(status != .Success) return status;
    return bs.stall(8000000);
}
