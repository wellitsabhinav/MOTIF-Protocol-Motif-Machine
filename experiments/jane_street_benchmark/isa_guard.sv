`default_nettype none
module isa_guard (
    input wire [7:0] data, oe, ownership, open_drain,
    input wire kill, halted,
    output wire [7:0] pad_data, pad_oe
);
    motif_pad_guardian guardian (
        .request_data_i(data), .request_oe_i(oe), .ownership_i(ownership),
        .open_drain_i(open_drain), .conflict_i(8'b0), .kill_i(kill),
        .fatal_i(halted), .data_o(pad_data), .oe_o(pad_oe), .violation_o()
    );
endmodule
`default_nettype wire
