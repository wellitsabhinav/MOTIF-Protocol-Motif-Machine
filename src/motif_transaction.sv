`default_nettype none
// F selects and predecodes the resolved PC. E operates on private working
// state, and C publishes the packet only after the chain has succeeded.
module motif_transaction (
    input wire clk, rst_n, clear_i, acquire_i, run_i, rising_i, falling_i, bit_i, lsb_i, transmit_i,
    input wire [1023:0] program_i,
    input wire [15:0] rx_value_i,
    input wire [3:0] rx_count_i,
    input wire [7:0] tx_value_i, tx_head_i, tx_next_head_i,
    input wire [3:0] tx_remaining_i,
    input wire rx_full_i, rx_last_slot_i, tx_empty_i, tx_single_i, settled_i, settled_bit_i,
    output wire rx_fire_o, tx_fire_o, tx_load_o,
    output wire rx_push_o, rx_block_o, tx_retire_o,
    output wire [7:0] tx_load_data_o,
    output wire [15:0] rx_next_o,
    output wire [3:0] rx_count_next_o,
    output wire [4:0] rx_length_o,
    output wire rx_timer_o,
    output wire [7:0] rx_data_o,
    output wire turnaround_o, mismatch_o, fault_o, terminate_o,
    output wire field_complete_o,
    output wire [15:0] completed_field_o,
    output reg [10:0] fires_o,
    output reg [19:0] events_o,
    output reg [3:0] pc_o,
    output reg desired_role_o, role_o, accepted_o, response_o,
    output reg [15:0] pending_field_o,
    output reg drive_enable_o, drive_value_o, hold_o, halted_o,
    output wire waiting_timer_o,
    output reg [15:0] temporal_count_o,
    output reg temporal_started_o,
    output wire temporal_done_o,
    output wire [15:0] executed_pcs_o,
    output wire [2:0] executed_count_o
);
    localparam RX=0, DECIDE=1, RESPOND=2, HANDOFF=3, WAIT=4, TX=5, HALT=6, CONTINUE=7;
    localparam ALWAYS=0, TIMER=3, CHAIN=5;

    typedef struct packed {
        logic [7:0] op;
        logic [3:0] trigger;
        logic [3:0] successor, alternate;
        logic [7:0] argument;
        logic [15:0] value, mask;
        logic [5:0] flags;
    } uop_t;

    typedef struct packed {
        logic rise, fall, settled, bit_value, settled_bit, rx_full, tx_empty;
        logic [7:0] tx_head;
        logic tx_bit;
    } event_t;

    typedef struct packed {
        logic [15:0] threshold;
        logic delay_mode, level, valid;
    } observer_t;

    uop_t uop;
    event_t saved_event;
    reg queued_valid;
    reg [15:0] visited;
    reg [2:0] steps;
    reg seen_temporal, seen_load, seen_shift, pending_push;
    reg [7:0] pending_byte;
    reg pending_retire, pending_timer, busy, commit_valid;
    reg completed_field_rx_full;
    // Reuse the original pad state as working state. The output registers are C.
    reg working_enable, working_value, working_hold;
    observer_t observer;
    reg temporal_ready;

    function automatic uop_t predecode(input [58:0] word);
        predecode = {8'b1 << word[2:0], 4'b1 << word[4:3],
                     word[8:5], word[12:9], word[20:13],
                     word[36:21], word[52:37], word[58:53]};
    endfunction

    function event_active;
        input [1:0] source;
        input rise, fall, sample;
        begin
            case(source)
                0: event_active=1;
                1: event_active=rise;
                2: event_active=fall;
                3: event_active=sample;
            endcase
        end
    endfunction

    function [1:0] field_decision;
        input [15:0] field, expected, mask_value;
        input [5:0] arg;
        input policy_enable, require_space, require_permission;
        input retained_role, full, permission;
        reg selected, accepted;
        begin
            case(arg[1:0])
                0: selected=retained_role;
                1: selected=0;
                2: selected=1;
                3: selected=field[arg[5:2]];
            endcase
            accepted=policy_enable && ((field & mask_value)==(expected & mask_value)) &&
                     (!require_space || !full) && (!require_permission || permission || !selected);
            field_decision={selected,accepted};
        end
    endfunction

    function [5:0] direction_handoff;
        input [1:0] selector;
        input retained_role, permission, empty, first_bit, begin_timer;
        reg selected, fault;
        begin
            selected=selector==0 ? retained_role : selector==2;
            fault=selected && (!permission || empty);
            direction_handoff={fault,selected && begin_timer,selected,selected,selected,first_bit};
        end
    endfunction

    function [4:0] boundary_response;
        input [1:0] mode;
        input [2:0] policy;
        input constant_bit, accepted, captured, input_bit, sample, complete, old_enable, old_value;
        reg advance, branch, enable_value, data_value, capture_value;
        begin
            advance=0;branch=1;enable_value=old_enable;data_value=old_value;capture_value=captured;
            if(mode==2) begin
                if(sample) capture_value=input_bit ^ policy[0];
                else if(complete) begin advance=1;branch=captured;enable_value=0;end
            end else begin
                advance=1;
                if(mode==3)enable_value=0;
                else begin enable_value=1;data_value=(mode==1 ? accepted : constant_bit) ^ policy[0];end
                branch=policy[1] ? accepted : policy[2] ? captured : 1'b1;
            end
            boundary_response={advance,branch,enable_value,data_value,capture_value};
        end
    endfunction

    function [2:0] wait_policy;
        input [1:0] mode;
        input [1:0] policy;
        input desired, empty, full, settled, sample_bit, tx_bit, input_bit, constant_bit;
        reg ready, hold_value, mismatch;
        begin
            case(mode)
                0:ready=!desired || !empty;
                1:ready=!full;
                2:ready=settled;
                3:ready=input_bit==constant_bit;
            endcase
            hold_value=policy[0] && desired;
            if(ready && mode!=0)hold_value=0;
            mismatch=mode==2 && policy[1] && settled && sample_bit!=tx_bit;
            wait_policy={mismatch,hold_value,ready};
        end
    endfunction

    wire head_temporal = uop.op[WAIT] && uop.flags[2];
    wire head_capture = uop.op[RESPOND] && uop.argument[1:0]==2;
    wire head_timed_wait = uop.op[WAIT] && !head_temporal && uop.argument[1:0]==2;
    wire context_live = rst_n && run_i && !clear_i;
    wire chain_check = busy && !commit_valid && steps!=0 && uop.trigger[ALWAYS];
    wire second_temporal = seen_temporal && head_temporal;
    wire bad_chain = chain_check && (visited[pc_o] || (steps==4 && !second_temporal));
    wire at_commit = busy && (commit_valid || (steps!=0 && (!uop.trigger[ALWAYS] || second_temporal)));
    wire replay = !busy && queued_valid;

    // A queued event sees reserved FIFO effects from the packet being committed,
    // before any concurrent host accesses. The public FIFO stays unchanged
    // until the commit edge.
    wire retiring = at_commit && pending_retire;
    wire reserving_rx = at_commit && pending_push && !saved_event.rx_full;
    // A host pop during RX serialization cannot rescue the immediate
    // unchained decision for that same field.
    wire field_rx_full = completed_field_rx_full && uop.op[DECIDE] && uop.trigger[ALWAYS];
    event_t live_event;
    assign live_event = {rising_i, falling_i, settled_i, bit_i, settled_bit_i,
                         rx_full_i || field_rx_full || (reserving_rx && rx_last_slot_i),
                         tx_empty_i || (retiring && tx_single_i),
                         retiring ? tx_next_head_i : tx_head_i,
                         lsb_i ? tx_value_i[0] : tx_value_i[7]};
    wire pulse_trigger = |(uop.trigger[3:1] & {settled_i, falling_i, rising_i});
    wire live_trigger = uop.trigger[ALWAYS] || pulse_trigger;
    wire live_complete = head_capture && event_active(uop.value[1:0], rising_i, falling_i, settled_i);
    wire [2:0] live_wait = wait_policy(uop.argument[1:0], uop.flags[1:0], desired_role_o,
        live_event.tx_empty, live_event.rx_full, settled_i, settled_bit_i, live_event.tx_bit, bit_i, uop.value[0]);
    wire head_ready = (live_trigger || live_complete) &&
        (!uop.op[WAIT] || (head_temporal ? (temporal_ready || hold_o) : (live_wait[0] || live_wait[1]!=hold_o)));
    // Temporal WAIT is dispatched by the observer. Only pulses the resident
    // operation can consume count as arrivals for the event slot.
    wire pulse_ready = !head_temporal && head_ready && (pulse_trigger ||
        (live_complete && uop.value[1:0]!=ALWAYS) || (head_timed_wait && settled_i));
    wire pressure = !halted_o && pulse_ready && ((busy && !at_commit) || queued_valid);
    wire execute = context_live && !halted_o && !bad_chain && !pressure && ((busy && !at_commit) || replay);
    wire capture = context_live && !halted_o && !busy && !queued_valid && head_ready;
    wire commit = context_live && at_commit && !pressure && !bad_chain;

    assign rx_push_o = commit && pending_push;
    assign rx_block_o = saved_event.rx_full;
    assign rx_data_o = pending_byte;
    assign tx_retire_o = commit && pending_retire;
    assign turnaround_o = commit && pending_timer;
    assign tx_load_data_o = saved_event.tx_head;
    assign waiting_timer_o = !halted_o && head_timed_wait;

    reg take_alternate;
    wire [3:0] next_pc = take_alternate ? uop.alternate : uop.successor;
    reg next_desired, next_role, next_accepted, next_response, next_halted;
    reg next_enable, next_value, next_hold;
    reg [15:0] next_field;
    reg advanced, push, load_tx, shift_tx, shift_rx, start_timer, step_fault, mismatch, terminate;
    reg [1:0] decision;
    reg [5:0] handoff;
    reg [4:0] response_result;
    reg [2:0] wait_result;
    wire [4:0] rx_length = uop.argument[4:0];
    wire rx_timer = uop.trigger[TIMER];
    reg [15:0] rx_word, rx_mask;
    reg [3:0] rx_count;
    reg field_complete;
    reg predicate;
    reg [10:0] step_fires;
    reg [19:0] step_events;
    wire root_step = steps==0;
    wire sample_event = uop.trigger[ALWAYS] || (root_step &&
        |(uop.trigger[3:1] & {saved_event.settled, saved_event.fall, saved_event.rise}));
    wire complete_event = event_active(uop.value[1:0], root_step && saved_event.rise,
                                       root_step && saved_event.fall, root_step && saved_event.settled);
    assign fault_o = context_live && (pressure || bad_chain || (execute && step_fault));
    assign mismatch_o = execute && mismatch;
    assign terminate_o = execute && terminate;
    wire cancel = clear_i || fault_o || mismatch_o || terminate_o;
    assign rx_fire_o = execute && shift_rx && !cancel;
    assign tx_fire_o = execute && shift_tx && !cancel;
    assign tx_load_o = execute && load_tx && !cancel;
    assign rx_next_o = execute ? rx_word : rx_value_i;
    assign rx_count_next_o = execute ? rx_count : rx_count_i;
    assign rx_length_o = execute && uop.op[RX] ? rx_length : 5'd8;
    assign rx_timer_o = execute && uop.op[RX] && rx_timer;
    assign field_complete_o = execute && field_complete;
    assign completed_field_o = field_complete_o ? rx_word : 16'd0;
    assign executed_pcs_o = execute ? {12'b0, pc_o} : 16'd0;
    assign executed_count_o = execute ? 3'd1 : 3'd0;
    wire advance = execute && advanced;
    // Resolve the successor independently of execution and cancellation.
    // A reset or an abort reloads word zero directly at the register boundary.
    wire [63:0] fetched_word = program_i[{next_pc, 6'b0} +: 64];
    wire [63:0] first_word = program_i[63:0];
    uop_t fetched_uop, first_uop;
    observer_t fetched_observer, first_observer;
    assign fetched_uop = predecode({fetched_word[63], fetched_word[57:0]});
    assign fetched_observer = {fetched_word[52:37], !fetched_word[13], fetched_word[21],
                               fetched_uop.op[WAIT] && fetched_uop.flags[2]};
    assign first_uop = predecode({first_word[63], first_word[57:0]});
    assign first_observer = {first_word[52:37], !first_word[13], first_word[21],
                             first_uop.op[WAIT] && first_uop.flags[2]};
    wire first_temporal = first_word[2:0]==WAIT && first_word[55];
    wire seed_observer = acquire_i && first_temporal && (!first_word[13] || bit_i==first_word[21]);
    wire observer_match = observer.delay_mode || bit_i==observer.level;
    wire observe = context_live && !halted_o && observer.valid && !temporal_ready;
    wire [15:0] observation_count = temporal_count_o + 1'b1;
    assign temporal_done_o = temporal_ready && temporal_started_o;

    always @* begin
        take_alternate=0; next_desired=desired_role_o; next_role=role_o; next_accepted=accepted_o;
        next_response=response_o; next_field=pending_field_o;
        next_enable=working_enable; next_value=working_value; next_hold=working_hold; next_halted=halted_o;
        rx_word=rx_value_i; rx_count=rx_count_i; field_complete=0;
        step_fires=0; step_events=0;
        advanced=0; push=0; load_tx=0; shift_tx=0; shift_rx=0; start_timer=0;
        step_fault=0; mismatch=0; terminate=0;
        decision=0; handoff=0; response_result=0; wait_result=0; rx_mask=0; predicate=0;

        (* parallel_case *) case (1'b1)
            uop.op[RX]: begin
                step_fires[3]=1; shift_rx=1;
                if (rx_length==0 || rx_length>16) step_fault=1;
                else begin
                    rx_mask=16'hffff >> (5'd16-rx_length);
                    rx_word=lsb_i ? (rx_value_i >> 1) |
                        ({15'b0,(rx_timer ? saved_event.settled_bit : saved_event.bit_value)} << (rx_length-1'b1)) :
                        ((rx_value_i << 1) | {15'b0,(rx_timer ? saved_event.settled_bit : saved_event.bit_value)}) & rx_mask;
                    if ({1'b0, rx_count_i}==rx_length-1'b1) begin
                        rx_count=0; next_field=rx_word; advanced=1;
                        field_complete=1; step_events[1]=1;
                    end else rx_count=rx_count_i+1'b1;
                end
            end
            uop.op[DECIDE]: begin
                step_fires[6]=1;
                decision=field_decision(pending_field_o,uop.value,uop.mask,uop.argument[5:0],
                    uop.flags[0],uop.flags[2],uop.flags[3],desired_role_o,saved_event.rx_full,transmit_i);
                next_desired=decision[1]; next_accepted=decision[0];
                push=decision[0] && uop.flags[1];
                step_events[decision[0] ? 2:3]=1;
                take_alternate=!decision[0] && uop.flags[4];
                advanced=1;
            end
            uop.op[RESPOND]: begin
                step_fires[8]=1;
                response_result=boundary_response(uop.argument[1:0],uop.flags[2:0],uop.value[0],
                    accepted_o,response_o,saved_event.bit_value,sample_event,complete_event,working_enable,working_value);
                next_enable=response_result[2]; next_value=response_result[1]; next_response=response_result[0];
                take_alternate=!response_result[3];
                if (response_result[4]) begin
                    advanced=1;
                    if (head_capture) step_events[response_result[3] ? 7:8]=1;
                    else step_events[uop.argument[1:0]==3 ? 5:4]=1;
                end else if (head_capture && sample_event) step_events[6]=1;
            end
            uop.op[HANDOFF]: begin
                step_fires[7]=1;
                handoff=direction_handoff(uop.argument[1:0],desired_role_o,transmit_i,saved_event.tx_empty,
                    lsb_i ? saved_event.tx_head[0] : saved_event.tx_head[7],uop.flags[0]);
                next_role=handoff[3];
                take_alternate=!handoff[3];
                if (handoff[5]) step_fault=1;
                else if (handoff[3]) begin
                    load_tx=1; step_fires[4]=1; next_enable=1; next_value=handoff[0];
                    start_timer=handoff[4];
                end else begin
                    next_enable=0; next_hold=0;
                end
                advanced=1;
            end
            uop.op[WAIT]: begin
                step_fires[9]=1;
                if (head_temporal) begin
                    step_fires[10]=1; next_hold=0;
                    take_alternate=!temporal_done_o;
                    if (!uop.trigger[ALWAYS] || uop.argument[7:1]!=7'b0000001 || uop.mask==0 ||
                        uop.value[15:1]!=0 || uop.flags[1:0]!=0 || uop.flags[4] ||
                        (!uop.argument[0] && (uop.value[0] || uop.flags[3]))) step_fault=1;
                    else if (temporal_ready) begin
                        advanced=1; step_events[9]=temporal_done_o;
                    end
                end else begin
                    wait_result=wait_policy(uop.argument[1:0],uop.flags[1:0],desired_role_o,
                        saved_event.tx_empty,saved_event.rx_full,root_step && saved_event.settled,
                        saved_event.settled_bit,saved_event.tx_bit,saved_event.bit_value,uop.value[0]);
                    next_hold=wait_result[1];
                    if (wait_result[2]) mismatch=1;
                    else if (wait_result[0]) begin advanced=1; step_events[9]=1; end
                end
            end
            uop.op[TX]: begin
                step_fires[4]=1; shift_tx=1;
                if (tx_remaining_i==0) step_fault=1;
                else begin
                    next_enable=1; next_value=lsb_i ? tx_value_i[1] : tx_value_i[6];
                    if (tx_remaining_i==(uop.flags[0] ? 4'd2:4'd1)) begin
                        if (uop.flags[1]) next_enable=0;
                        if (uop.flags[2]) next_response=0;
                        advanced=1; step_events[11]=1;
                    end
                end
            end
            uop.op[HALT]: begin
                next_halted=1;
                if (!uop.flags[1]) begin next_enable=0; next_hold=0; end
                terminate=uop.flags[0]; step_events[15]=terminate; step_events[12]=1;
            end
            uop.op[CONTINUE]: begin
                case (uop.argument[2:0])
                    0: predicate=1;
                    1: predicate=accepted_o;
                    2: predicate=response_o;
                    3: predicate=desired_role_o;
                    4: predicate=saved_event.rx_full;
                    5: predicate=saved_event.tx_empty;
                    default: step_fault=1;
                endcase
                take_alternate=!predicate; advanced=1;
            end
            default: step_fault=1;
        endcase
        if ((load_tx || shift_tx) && (seen_load || seen_shift)) step_fault=1;
        if (push && pending_push) step_fault=1;
    end

    always @* begin
        fires_o=execute ? step_fires : 11'd0;
        events_o=execute ? step_events : 20'd0;
        if (observe && !advance) begin
            fires_o[10]=1;
            events_o[17]=observer_match && !temporal_started_o;
            events_o[18]=!observer_match && temporal_started_o;
            events_o[19]=observer_match && observation_count==observer.threshold;
        end
        if (rst_n && acquire_i && first_temporal) begin
            fires_o[10]=1;
            events_o[17]=seed_observer;
            events_o[19]=seed_observer && first_word[52:37]==1;
        end
        events_o[10]=turnaround_o;
        events_o[13]=mismatch_o;
        events_o[14]=fault_o;
    end

    always @(posedge clk) begin
        if (!rst_n || cancel || !run_i) begin
            pc_o<=0; desired_role_o<=0; role_o<=0; accepted_o<=0; response_o<=0; pending_field_o<=0;
            working_enable<=0; working_value<=0; working_hold<=0; halted_o<=0;
            drive_enable_o<=0; drive_value_o<=0; hold_o<=0;
            saved_event<='0; queued_valid<=0;
            visited<=0; steps<=0; seen_temporal<=0; seen_load<=0; seen_shift<=0;
            pending_push<=0; pending_byte<=0; pending_retire<=0; pending_timer<=0;
            busy<=0; commit_valid<=0;
            completed_field_rx_full<=0;
            // A disabled or cancelled descriptor cannot execute. Refill PC 0 on
            // every idle edge and on acquisition, including after host writes.
            uop<=first_uop;
            observer<=first_observer;
            temporal_count_o<=seed_observer && rst_n ? 16'd1 : 16'd0;
            temporal_started_o<=seed_observer && rst_n;
            temporal_ready<=seed_observer && rst_n && first_word[52:37]==1;
        end else begin
            if (observe) begin
                temporal_count_o<=observer_match ? observation_count : 16'd0;
                temporal_started_o<=observer_match;
                // Started plus ready denotes qualification. Ready with started
                // clear retains a branching interruption until E consumes it.
                temporal_ready<=observer_match ? observation_count==observer.threshold :
                    (temporal_started_o && uop.flags[3]);
            end
            if (capture) begin
                saved_event<=live_event;
                busy<=1;
            end
            if (execute) begin
                if (replay) begin
                    queued_valid<=0;
                    busy<=1;
                end
                desired_role_o<=next_desired; role_o<=next_role;
                accepted_o<=next_accepted; response_o<=next_response; pending_field_o<=next_field;
                working_enable<=next_enable; working_value<=next_value; working_hold<=next_hold; halted_o<=next_halted;
                visited[pc_o]<=1;
                steps<=steps+1'b1;
                seen_temporal<=seen_temporal || head_temporal;
                seen_load<=seen_load || load_tx;
                seen_shift<=seen_shift || shift_tx;
                if (push) begin pending_push<=1; pending_byte<=pending_field_o[7:0]; end
                pending_retire<=pending_retire || load_tx;
                pending_timer<=pending_timer || start_timer;
                commit_valid<=!advanced || !uop.flags[CHAIN];
                completed_field_rx_full<=advanced && uop.op[RX] && !uop.flags[CHAIN] && saved_event.rx_full;
                if (advanced) begin
                    pc_o<=next_pc;
                    uop<=fetched_uop;
                    observer<=fetched_observer;
                    temporal_count_o<=0; temporal_started_o<=0; temporal_ready<=0;
                end
            end
            if (commit) begin
                drive_enable_o<=working_enable; drive_value_o<=working_value; hold_o<=working_hold;
                // C publishes with the current snapshot on this edge. Its
                // slot can then hold an arrival for the next packet's replay.
                if (!halted_o && pulse_ready) begin
                    saved_event<=live_event;
                    queued_valid<=1;
                end
                busy<=0; commit_valid<=0; visited<=0; steps<=0; seen_temporal<=0; seen_load<=0; seen_shift<=0;
                pending_push<=0; pending_retire<=0; pending_timer<=0;
            end
        end
    end

    wire _unused = &{uop.argument[7:6],handoff[2:1],live_wait[2],first_word,fetched_word,
                     tx_value_i[5:2],1'b0};
endmodule
