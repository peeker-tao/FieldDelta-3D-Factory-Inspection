`timescale 1ns / 1ps

`include "accelerator.vh"

module rd_active_vertex #(parameter
    V_ID_WIDTH = `V_ID_WIDTH,
    V_VALUE_WIDTH = `V_VALUE_WIDTH,
    CORE_NUM = `CORE_NUM,
    ITERATION_DWIDTH = `ITERATION_DWIDTH
) (
    input                                   clk,
    input                                   rst,
    input [V_ID_WIDTH - 1 : 0]              root_id,
    input [CORE_NUM * V_ID_WIDTH - 1 : 0]   backend_active_v_id,
    input [CORE_NUM - 1 : 0]                backend_active_v_updated,
    input [CORE_NUM - 1 : 0]                backend_active_v_pull_first_flag,
    input [CORE_NUM - 1 : 0]                backend_active_v_id_valid,
    input [CORE_NUM - 1 : 0]                backend_iteration_end,
    input [CORE_NUM - 1 : 0]                backend_iteration_end_valid,
    input [CORE_NUM - 1 : 0]                next_stage_full,

    output reg [CORE_NUM - 1 : 0]           next_rst,
    output [CORE_NUM - 1 : 0]               push_flag,
    output [CORE_NUM * V_ID_WIDTH - 1 : 0]  active_v_id,
    output [CORE_NUM * V_VALUE_WIDTH - 1 : 0]   active_v_value,
    output [CORE_NUM - 1 : 0]               active_v_pull_first_flag,
    output [CORE_NUM - 1 : 0]               active_v_id_valid,
    output [CORE_NUM - 1 : 0]               iteration_end,
    output [CORE_NUM - 1 : 0]               iteration_end_valid,
    output [CORE_NUM * ITERATION_DWIDTH - 1 : 0] global_iteration_id
);

    generate
        genvar i;

        for (i = 0; i < CORE_NUM; i = i + 1) begin
            always @ (posedge clk) begin
                next_rst[i] <= rst;
            end
            rd_active_vertex_single #(.CORE_ID(i)) RD_ACTIVE_VERTEX_SINGLE (
                .clk                    (clk),
                .rst                    (rst),
                .root_id                (root_id),
                .backend_active_v_id    (backend_active_v_id[(i + 1) * V_ID_WIDTH - 1 : i * V_ID_WIDTH]),
                .backend_active_v_updated   (backend_active_v_updated[i]),
                .backend_active_v_pull_first_flag   (backend_active_v_pull_first_flag[i]),
                .backend_active_v_id_valid  (backend_active_v_id_valid[i]),
                .backend_iteration_end      (backend_iteration_end[i]),
                .backend_iteration_end_valid    (backend_iteration_end_valid[i]),
                .next_stage_full            (next_stage_full[i]),

                .push_flag                  (push_flag[i]),
                .active_v_id                (active_v_id[(i + 1) * V_ID_WIDTH - 1 : i * V_ID_WIDTH]),
                .active_v_value             (active_v_value[(i + 1) * V_VALUE_WIDTH - 1 : i * V_VALUE_WIDTH]),
                .active_v_pull_first_flag   (active_v_pull_first_flag[i]),
                .active_v_id_valid          (active_v_id_valid[i]),
                .iteration_end              (iteration_end[i]),
                .iteration_end_valid        (iteration_end_valid[i]),
                .global_iteration_id        (global_iteration_id[(i + 1) * ITERATION_DWIDTH - 1 : i * ITERATION_DWIDTH])
            );
        end
    endgenerate

endmodule

module rd_active_vertex_single #(parameter
    V_ID_WIDTH = `V_ID_WIDTH,
    V_VALUE_WIDTH = `V_VALUE_WIDTH,
    CORE_ID = 0,
    CORE_NUM = `CORE_NUM,
    CORE_NUM_WIDTH = `CORE_NUM_WIDTH,
    MAX_TASK_NUM = `MAX_TASK_NUM,
    BITMAP_COMPRESSED_LENGTH = `BITMAP_COMPRESSED_LENGTH,
    BITMAP_COMPRESSED_LENGTH_WIDTH = `BITMAP_COMPRESSED_LENGTH_WIDTH,
    BITMAP_COMPRESSED_NUM = `BITMAP_COMPRESSED_NUM,
    BITMAP_COMPRESSED_NUM_WIDTH = `BITMAP_COMPRESSED_NUM_WIDTH,
    ITERATION_DWIDTH = `ITERATION_DWIDTH
) (
    input                           clk,
    input                           rst,
    input [V_ID_WIDTH - 1 : 0]      root_id,
    input [V_ID_WIDTH - 1 : 0]      backend_active_v_id,
    input                           backend_active_v_updated,
    input                           backend_active_v_pull_first_flag,
    input                           backend_active_v_id_valid,
    input                           backend_iteration_end,
    input                           backend_iteration_end_valid,
    input                           next_stage_full,

    output reg                      push_flag,
    output reg [V_ID_WIDTH - 1 : 0] active_v_id,
    output reg [V_VALUE_WIDTH - 1 : 0]  active_v_value,
    output reg                      active_v_pull_first_flag,
    output reg                      active_v_id_valid,
    output reg                      iteration_end,
    output reg                      iteration_end_valid,
    output [ITERATION_DWIDTH - 1 : 0]   global_iteration_id
);
    reg [ITERATION_DWIDTH - 1 : 0] local_iteration_id;
    reg [BITMAP_COMPRESSED_NUM_WIDTH : 0]   local_init_bitmap_id;
    wire [BITMAP_COMPRESSED_LENGTH - 1 : 0] local_vis_bitmap;
    reg [BITMAP_COMPRESSED_NUM_WIDTH : 0]   local_vis_bitmap_index;
    reg [BITMAP_COMPRESSED_LENGTH - 1 : 0]      local_vis_bitmap_now;
    reg [BITMAP_COMPRESSED_NUM_WIDTH : 0]   prefetch_addr;
    reg [2 : 0]                                 prefetch_addr_valid; // bram delay
    // set to 0 when detect falling-edge
    reg                                         iteration_lock;
    // control task number in pull mode
    reg [31 : 0]                                local_task_num;
    reg                                         write_root;

    wire now_active_buffer_id, next_active_buffer_id;
    wire active_buffer1_empty, active_buffer2_empty, now_active_buffer_empty;
    wire [BITMAP_COMPRESSED_LENGTH - 1 : 0] prefetch_buffer_top;
    wire prefetch_buffer_empty, prefetch_buffer_almost_full;
    wire [V_ID_WIDTH - 1 : 0] local_active_buffer1_top, local_active_buffer2_top;
    wire now_push_flag, next_push_flag;
    wire [CORE_NUM_WIDTH - 1 : 0] root_core_id;
    wire [BITMAP_COMPRESSED_NUM_WIDTH - 1 : 0] root_bitmap_id1;
    wire [BITMAP_COMPRESSED_LENGTH_WIDTH - 1 : 0] root_bitmap_id2;
    wire [BITMAP_COMPRESSED_NUM_WIDTH - 1 : 0] backend_v_bitmap_id1;
    wire [BITMAP_COMPRESSED_LENGTH_WIDTH - 1 : 0] backend_v_bitmap_id2;
    wire [BITMAP_COMPRESSED_LENGTH_WIDTH - 1 : 0] pull_first_active_vertex_index;
    wire                                          pull_first_active_vertex_bitmap;

    assign root_core_id = root_id[CORE_NUM_WIDTH - 1 : 0];
    assign root_bitmap_id1 = root_id >> CORE_NUM_WIDTH >> BITMAP_COMPRESSED_LENGTH_WIDTH;
    assign root_bitmap_id2 = root_id[CORE_NUM_WIDTH + BITMAP_COMPRESSED_LENGTH_WIDTH - 1 : CORE_NUM_WIDTH];
    assign backend_v_bitmap_id1 = backend_active_v_id >> CORE_NUM_WIDTH >> BITMAP_COMPRESSED_LENGTH_WIDTH;
    assign backend_v_bitmap_id2 = backend_active_v_id[CORE_NUM_WIDTH + BITMAP_COMPRESSED_LENGTH_WIDTH - 1 : CORE_NUM_WIDTH];
    assign now_active_buffer_id = local_iteration_id[0];
    assign next_active_buffer_id = local_iteration_id[0] ^ 1;
    assign now_active_buffer_empty = (now_active_buffer_id ? active_buffer2_empty : active_buffer1_empty);
    assign now_push_flag = (local_iteration_id <= 1 || local_iteration_id >= 5);
    assign next_push_flag = (local_iteration_id <= 0 || local_iteration_id >= 4);
    assign global_iteration_id = local_iteration_id;

    btree_cal_active_vtx_in_bitmap BTREE (
        .bitmap     (local_vis_bitmap_now),

        .index      (pull_first_active_vertex_index),
        .all_visited(pull_first_active_vertex_bitmap)
    );

    // Note: write_width=1, write_depth=2048
    //       read_width=32, read_depth=64
    vis_bitmap VIS_BITMAP_BRAM_IP_SINGLE (
        .clka       (clk),
        .ena        (!rst),
        .wea        (local_init_bitmap_id >= BITMAP_COMPRESSED_NUM && backend_active_v_id_valid && backend_active_v_updated),
        .addra      (backend_active_v_id),
        .dina       (1'b1),
        .clkb       (clk),
        .enb        (!rst),
        .addrb      (prefetch_addr),
        .doutb      (local_vis_bitmap)
    );

    // pull mode : store prefetch bitmap
    prefetch_fifo_ft PREFETCH_FIFO_FT (
        .clk        (clk),
        .srst       (rst),
        .din        (local_vis_bitmap),
        .wr_en      (prefetch_addr_valid[2]),
        .rd_en      (!now_push_flag && local_vis_bitmap_index < BITMAP_COMPRESSED_NUM && local_init_bitmap_id == BITMAP_COMPRESSED_NUM && pull_first_active_vertex_bitmap),
        .dout       (prefetch_buffer_top),
        .full       (),
        .almost_full(prefetch_buffer_almost_full),
        .empty      (prefetch_buffer_empty),
        .valid      ()
    );

    active_v_id_fifo_ft ACTIVE_V_ID_FIFO1_FT (
        .clk        (clk),
        .srst       (rst),
        .din        (write_root ? root_id : backend_active_v_id),
        .wr_en      (write_root || (next_active_buffer_id == 0 && backend_active_v_id_valid && backend_active_v_updated && next_push_flag)),
        .rd_en      (now_active_buffer_id == 0 && now_push_flag && !next_stage_full && !active_buffer1_empty),
        .dout       (local_active_buffer1_top),
        .full       (),
        .empty      (active_buffer1_empty),
        .valid      ()
    );

    active_v_id_fifo_ft ACTIVE_V_ID_FIFO2_FT (
        .clk        (clk),
        .srst       (rst),
        .din        (backend_active_v_id),
        .wr_en      (next_active_buffer_id == 1 && backend_active_v_id_valid && backend_active_v_updated && next_push_flag),
        .rd_en      (now_active_buffer_id == 1 && now_push_flag && !next_stage_full && !active_buffer2_empty),
        .dout       (local_active_buffer2_top),
        .full       (),
        .empty      (active_buffer2_empty),
        .valid      ()
    );

    // write root id to push fifo
    always @ (posedge clk) begin
        write_root <= rst;
        if (rst) begin
            iteration_lock <= 1;
        end else begin
            if (backend_iteration_end && backend_active_v_id_valid) begin
                iteration_lock <= 0;
            end else begin
                iteration_lock <= 1;
            end
        end
    end

    // output vid
    // Warning: isolate vertex need to be filter in M3
    always @ (posedge clk) begin
        if (rst || local_init_bitmap_id < BITMAP_COMPRESSED_NUM) begin
            push_flag <= 0;
            active_v_id <= 0;
            active_v_value <= 0;
            active_v_pull_first_flag <= 0;
            active_v_id_valid <= 0;

            local_task_num <= 0;
        end else begin
            if (now_push_flag) begin
                // push mode
                if (next_stage_full || now_active_buffer_empty) begin
                    push_flag <= 0;
                    active_v_id <= 0;
                    active_v_value <= 0;
                    active_v_pull_first_flag <= 0;
                    active_v_id_valid <= 0;
                end else begin
                    push_flag <= now_push_flag;
                    active_v_id <= now_active_buffer_id ? local_active_buffer2_top : local_active_buffer1_top;
                    active_v_value <= local_iteration_id + 1;
                    active_v_pull_first_flag <= 0;
                    active_v_id_valid <= 1;
                end

                local_task_num <= 0;
            end else begin
                // pull mode
                if (next_stage_full) begin
                    // forward will be a wrong case
                    /*
                    if (backend_active_v_id_valid && backend_active_v_pull_first_flag && !backend_active_v_updated) begin
                        push_flag <= now_push_flag;
                        active_v_id <= backend_active_v_id;
                        active_v_value <= local_iteration_id + 1;
                        active_v_pull_first_flag <= 0;
                        active_v_id_valid <= 1;
                    end
                    */
                    push_flag <= 0;
                    active_v_id <= 0;
                    active_v_value <= 0;
                    active_v_pull_first_flag <= 0;
                    active_v_id_valid <= 0;
                    if (backend_active_v_id_valid && backend_active_v_pull_first_flag) begin
                        local_task_num <= local_task_num - 1;
                    end
                end else begin
                    // forward anyway
                    if (backend_active_v_id_valid && backend_active_v_pull_first_flag && !backend_active_v_updated) begin
                        push_flag <= now_push_flag;
                        active_v_id <= backend_active_v_id;
                        active_v_value <= local_iteration_id + 1;
                        active_v_pull_first_flag <= 0;
                        active_v_id_valid <= 1;

                        local_task_num <= local_task_num - 1;
                    end else begin
                        if (local_vis_bitmap_index < BITMAP_COMPRESSED_NUM && !pull_first_active_vertex_bitmap && local_task_num < MAX_TASK_NUM) begin
                            push_flag <= now_push_flag;
                            active_v_id <= (((local_vis_bitmap_index << BITMAP_COMPRESSED_LENGTH_WIDTH) + pull_first_active_vertex_index) << CORE_NUM_WIDTH) + CORE_ID;
                            active_v_value <= local_iteration_id + 1;
                            active_v_pull_first_flag <= 1;
                            active_v_id_valid <= 1;

                            if (!(backend_active_v_id_valid && backend_active_v_pull_first_flag)) begin
                                local_task_num <= local_task_num + 1;
                            end
                        end else begin
                            push_flag <= 0;
                            active_v_id <= 0;
                            active_v_value <= 0;
                            active_v_pull_first_flag <= 0;
                            active_v_id_valid <= 0;

                            if (backend_active_v_id_valid && backend_active_v_pull_first_flag) begin
                                local_task_num <= local_task_num - 1;
                            end
                        end
                    end
                end
            end
        end
    end

    // output iteration end
    always @ (posedge clk) begin
        if (rst) begin
            local_iteration_id <= 0;
            iteration_end <= 0;
            iteration_end_valid <= 0;
        end else begin
            if (iteration_end) begin
                // check if prefetch buffer is empty
                if (backend_iteration_end && backend_iteration_end_valid && iteration_lock) begin
                    local_iteration_id <= local_iteration_id + 1;
                    iteration_end <= 0;
                    iteration_end_valid <= 0;
                end
            end else begin
                if (now_push_flag) begin
                    if (now_active_buffer_empty && local_init_bitmap_id >= BITMAP_COMPRESSED_NUM) begin
                        iteration_end <= 1;
                        iteration_end_valid <= 1;
                    end
                end else begin
                    if (local_vis_bitmap_index >= BITMAP_COMPRESSED_NUM && local_task_num == 0) begin
                        iteration_end <= 1;
                        iteration_end_valid <= 1;
                    end
                end
            end
        end
    end

    // pull mode : bitmap prefetch addr
    // push mode : bitmap addr of backend id
    always @ (posedge clk) begin
        if (rst || local_init_bitmap_id < BITMAP_COMPRESSED_NUM) begin
            prefetch_addr <= {(BITMAP_COMPRESSED_NUM_WIDTH + 1){1'b1}};
            prefetch_addr_valid <= 0;
        end else begin
            if (now_push_flag) begin
                prefetch_addr <= {(BITMAP_COMPRESSED_NUM_WIDTH + 1){1'b1}};
                prefetch_addr_valid[0] <= 0;
            end else begin
                // prefetch
                if (prefetch_addr < BITMAP_COMPRESSED_NUM || prefetch_addr == {(BITMAP_COMPRESSED_NUM_WIDTH + 1){1'b1}}) begin
                    if (!prefetch_buffer_almost_full) begin
                        prefetch_addr <= prefetch_addr + 1;
                        prefetch_addr_valid[0] <= 1;
                    end else begin
                        prefetch_addr_valid[0] <= 0;
                    end
                end else begin
                    prefetch_addr_valid[0] <= 0;
                    if (backend_iteration_end && backend_iteration_end_valid && iteration_lock) begin
                        prefetch_addr <= {(BITMAP_COMPRESSED_NUM_WIDTH + 1){1'b1}};
                    end
                end
            end
            prefetch_addr_valid[1] <= prefetch_addr_valid[0];
            prefetch_addr_valid[2] <= prefetch_addr_valid[1];
        end
    end

    // bitmap read in local reg
    always @ (posedge clk) begin
        if (rst) begin
            local_vis_bitmap_now <= {BITMAP_COMPRESSED_LENGTH{1'b1}};
            local_vis_bitmap_index <= 0;
        end else begin
            if (local_init_bitmap_id > 0) begin
                if (now_push_flag || (local_vis_bitmap_index >= BITMAP_COMPRESSED_NUM && backend_iteration_end && backend_iteration_end_valid && iteration_lock)) begin
                    local_vis_bitmap_now <= {BITMAP_COMPRESSED_LENGTH{1'b1}};
                    local_vis_bitmap_index <= 0;
                end else begin
                    if (local_init_bitmap_id == BITMAP_COMPRESSED_NUM) begin
                        if (local_vis_bitmap_index < BITMAP_COMPRESSED_NUM) begin
                            if (pull_first_active_vertex_bitmap) begin
                                local_vis_bitmap_now <= prefetch_buffer_top;
                                local_vis_bitmap_index <= local_vis_bitmap_index + 1;
                            end else begin
                                if (!next_stage_full && !(backend_active_v_id_valid && backend_active_v_pull_first_flag && !backend_active_v_updated)) begin
                                    local_vis_bitmap_now[pull_first_active_vertex_index] = 1'b1;
                                end
                            end
                        end
                    end else begin
                        // do initial
                        local_vis_bitmap_now <= {BITMAP_COMPRESSED_LENGTH{1'b1}};
                        local_vis_bitmap_index <= 0;
                    end
                end
            end
        end
    end

    // bitmap initial & write
    // note: use bram ip initial
    always @ (posedge clk) begin
        if (rst) begin
            local_init_bitmap_id <= 0;
        end else begin
            if (local_init_bitmap_id < BITMAP_COMPRESSED_NUM) begin
                local_init_bitmap_id <= local_init_bitmap_id + 1;
            end
        end
    end

endmodule

module btree_cal_active_vtx_in_bitmap #(parameter
    BITMAP_COMPRESSED_LENGTH = `BITMAP_COMPRESSED_LENGTH,
    BITMAP_COMPRESSED_LENGTH_WIDTH = `BITMAP_COMPRESSED_LENGTH_WIDTH
) (
    input [BITMAP_COMPRESSED_LENGTH - 1 : 0] bitmap,

    input [BITMAP_COMPRESSED_LENGTH_WIDTH - 1 : 0] index,
    input all_visited
);

    wire [BITMAP_COMPRESSED_LENGTH_WIDTH - 1 : 0] index_level0 [0 : 31];
    wire [31 : 0] visited_level0;
    wire [BITMAP_COMPRESSED_LENGTH_WIDTH - 1 : 0] index_level1 [0 : 15];
    wire [15 : 0] visited_level1;
    wire [BITMAP_COMPRESSED_LENGTH_WIDTH - 1 : 0] index_level2 [0 : 7];
    wire [7 : 0] visited_level2;
    wire [BITMAP_COMPRESSED_LENGTH_WIDTH - 1 : 0] index_level3 [0 : 3];
    wire [3 : 0] visited_level3;
    wire [BITMAP_COMPRESSED_LENGTH_WIDTH - 1 : 0] index_level4 [0 : 1];
    wire [1 : 0] visited_level4;

    assign index = visited_level4[0] ? index_level4[1] : index_level4[0];
    assign all_visited = visited_level4[0] && visited_level4[1];
    generate
        genvar i;
        for (i = 0; i < 32; i = i + 1) begin
            assign index_level0[i] = i;
            assign visited_level0[i] = bitmap[i];
        end
        for (i = 0; i < 16; i = i + 1) begin
            assign index_level1[i] = visited_level0[2 * i] ? index_level0[2 * i + 1] : index_level0[2 * i];
            assign visited_level1[i] = visited_level0[2 * i] && visited_level0[2 * i + 1];
        end
        for (i = 0; i < 8; i = i + 1) begin
            assign index_level2[i] = visited_level1[2 * i] ? index_level1[2 * i + 1] : index_level1[2 * i];
            assign visited_level2[i] = visited_level1[2 * i] && visited_level1[2 * i + 1];
        end
        for (i = 0; i < 4; i = i + 1) begin
            assign index_level3[i] = visited_level2[2 * i] ? index_level2[2 * i + 1] : index_level2[2 * i];
            assign visited_level3[i] = visited_level2[2 * i] && visited_level2[2 * i + 1];
        end
        for (i = 0; i < 2; i = i + 1) begin
            assign index_level4[i] = visited_level3[2 * i] ? index_level3[2 * i + 1] : index_level3[2 * i];
            assign visited_level4[i] = visited_level3[2 * i] && visited_level3[2 * i + 1];
        end
    endgenerate

endmodule

module rd_active_vertex_global_signal #(parameter
    CORE_ID = 0,
    V_ID_WIDTH = `V_ID_WIDTH,
    V_VALUE_WIDTH = `V_VALUE_WIDTH,
    [32 * 32 - 1 : 0] VERTEX_NOT_READ = {
        32'd798169, 32'd802022, 32'd859188, 32'd737253, 32'd236717, 32'd800651, 32'd884620, 32'd1038374, 32'd246686, 32'd72581,
        32'd514920, 32'd939780, 32'd433575, 32'd644849, 32'd887126, 32'd817258, 32'd812863, 32'd802479, 32'd701232, 32'd798386,
        32'd1030895, 32'd609384, 32'd504066, 32'd426492, 32'd16463, 32'd644226, 32'd506990, 32'd1045487, 32'd628265, 32'd735673,
        32'd507966, 32'd584249
    },
    CORE_NUM = `CORE_NUM,
    POWERLAW_VTX_NUM = `POWERLAW_VTX_NUM
) (
    input clk,
    input rst,
    input [CORE_NUM * V_ID_WIDTH - 1 : 0]   backend_active_v_id,
    input [CORE_NUM - 1 : 0]                backend_active_v_updated,
    input [CORE_NUM - 1 : 0]                backend_active_v_id_valid,

    output reg [CORE_NUM * POWERLAW_VTX_NUM - 1 : 0] global_powerlaw_v_visit
);

    wire [CORE_NUM * POWERLAW_VTX_NUM - 1 : 0] local_global_powerlaw_v_visit;
    wire [POWERLAW_VTX_NUM - 1 : 0] local_global_powerlaw_v_visit_combine;

    btree_combine_global_signal BTREE_COMBINE (
        .visited            (local_global_powerlaw_v_visit),

        .visited_combine    (local_global_powerlaw_v_visit_combine)
    );

    generate
        genvar i;
        for (i = 0; i < CORE_NUM; i = i + 1) begin
            rd_active_vertex_global_signal_single RD_ACTIVE_VERTEX_GLOBAL_SIGNAL_SINGLE (
                .clk                (clk),
                .rst                (rst),
                .backend_active_v_id(backend_active_v_id[(i + 1) * V_ID_WIDTH - 1 : i * V_ID_WIDTH]),
                .backend_active_v_updated   (backend_active_v_updated[i]),
                .backend_active_v_id_valid  (backend_active_v_id_valid[i]),

                .global_powerlaw_v_visit    (local_global_powerlaw_v_visit[(i + 1) * POWERLAW_VTX_NUM - 1 : i * POWERLAW_VTX_NUM])
            );

            always @ (posedge clk) begin
                if (rst) begin
                    global_powerlaw_v_visit[(i + 1) * POWERLAW_VTX_NUM - 1 : i * POWERLAW_VTX_NUM] <= 0;
                end else begin
                    global_powerlaw_v_visit[(i + 1) * POWERLAW_VTX_NUM - 1 : i * POWERLAW_VTX_NUM] <= local_global_powerlaw_v_visit_combine;
                end
            end
        end
    endgenerate

endmodule

module btree_combine_global_signal #(parameter
    CORE_NUM = `CORE_NUM,
    POWERLAW_VTX_NUM = `POWERLAW_VTX_NUM
) (
    input [CORE_NUM * POWERLAW_VTX_NUM - 1 : 0] visited,

    output [POWERLAW_VTX_NUM - 1 : 0] visited_combine
);

    wire [POWERLAW_VTX_NUM - 1 : 0] visited_level0 [0 : 511];
    wire [POWERLAW_VTX_NUM - 1 : 0] visited_level1 [0 : 255];
    wire [POWERLAW_VTX_NUM - 1 : 0] visited_level2 [0 : 127];
    wire [POWERLAW_VTX_NUM - 1 : 0] visited_level3 [0 : 63];
    wire [POWERLAW_VTX_NUM - 1 : 0] visited_level4 [0 : 31];
    wire [POWERLAW_VTX_NUM - 1 : 0] visited_level5 [0 : 15];
    wire [POWERLAW_VTX_NUM - 1 : 0] visited_level6 [0 : 7];
    wire [POWERLAW_VTX_NUM - 1 : 0] visited_level7 [0 : 3];
    wire [POWERLAW_VTX_NUM - 1 : 0] visited_level8 [0 : 1];

    assign visited_combine = visited_level8[0] | visited_level8[1];
    generate
        genvar i;
        for (i = 0; i < 512; i = i + 1) begin
            assign visited_level0[i] = visited[(i + 1) * POWERLAW_VTX_NUM - 1 : i * POWERLAW_VTX_NUM];
        end
        for (i = 0; i < 256; i = i + 1) begin
            assign visited_level1[i] = visited_level0[2 * i] | visited_level0[2 * i + 1];
        end
        for (i = 0; i < 128; i = i + 1) begin
            assign visited_level2[i] = visited_level1[2 * i] | visited_level1[2 * i + 1];
        end
        for (i = 0; i < 64; i = i + 1) begin
            assign visited_level3[i] = visited_level2[2 * i] | visited_level2[2 * i + 1];
        end
        for (i = 0; i < 32; i = i + 1) begin
            assign visited_level4[i] = visited_level3[2 * i] | visited_level3[2 * i + 1];
        end
        for (i = 0; i < 16; i = i + 1) begin
            assign visited_level5[i] = visited_level4[2 * i] | visited_level4[2 * i + 1];
        end
        for (i = 0; i < 8; i = i + 1) begin
            assign visited_level6[i] = visited_level5[2 * i] | visited_level5[2 * i + 1];
        end
        for (i = 0; i < 4; i = i + 1) begin
            assign visited_level7[i] = visited_level6[2 * i] | visited_level6[2 * i + 1];
        end
        for (i = 0; i < 2; i = i + 1) begin
            assign visited_level8[i] = visited_level7[2 * i] | visited_level7[2 * i + 1];
        end
    endgenerate

endmodule

module rd_active_vertex_global_signal_single #(parameter
    V_ID_WIDTH = `V_ID_WIDTH,
    [32 * 32 - 1 : 0] VERTEX_NOT_READ = {
        32'd798169, 32'd802022, 32'd859188, 32'd737253, 32'd236717, 32'd800651, 32'd884620, 32'd1038374, 32'd246686, 32'd72581,
        32'd514920, 32'd939780, 32'd433575, 32'd644849, 32'd887126, 32'd817258, 32'd812863, 32'd802479, 32'd701232, 32'd798386,
        32'd1030895, 32'd609384, 32'd504066, 32'd426492, 32'd16463, 32'd644226, 32'd506990, 32'd1045487, 32'd628265, 32'd735673,
        32'd507966, 32'd584249
    },
    POWERLAW_VTX_NUM = `POWERLAW_VTX_NUM
) (
    input clk,
    input rst,
    input [V_ID_WIDTH - 1 : 0]  backend_active_v_id,
    input                       backend_active_v_updated,
    input                       backend_active_v_id_valid,

    output reg [POWERLAW_VTX_NUM - 1 : 0]   global_powerlaw_v_visit
);

    generate
        genvar i;
        for (i = 0; i < POWERLAW_VTX_NUM; i = i + 1) begin
            always @ (posedge clk) begin
                if (rst) begin
                    global_powerlaw_v_visit[i] <= 0;
                end else begin
                    global_powerlaw_v_visit[i] <= global_powerlaw_v_visit[i] || (backend_active_v_id == VERTEX_NOT_READ[(i + 1) * 32 - 1 : i * 32] && backend_active_v_id_valid && backend_active_v_updated);
                end
            end
        end
    endgenerate

endmodule

/*
  //  Xilinx Simple Dual Port 2 Clock RAM with Byte-write
  //  This code implements a parameterizable SDP dual clock memory.
  //  If a reset or enable is not necessary, it may be tied off or removed from the code.

  parameter NB_COL = <col>;                       // Specify number of columns (number of bytes)
  parameter COL_WIDTH = <width>;                  // Specify column width (byte width, typically 8 or 9)
  parameter RAM_DEPTH = <depth>;                  // Specify RAM depth (number of entries)
  parameter RAM_PERFORMANCE = "HIGH_PERFORMANCE"; // Select "HIGH_PERFORMANCE" or "LOW_LATENCY" 
  parameter INIT_FILE = "";                       // Specify name/location of RAM initialization file if using one (leave blank if not)

  <wire_or_reg> [clogb2(RAM_DEPTH-1)-1:0] <addra>;   // Write address bus, width determined from RAM_DEPTH
  <wire_or_reg> [clogb2(RAM_DEPTH-1)-1:0] <addrb>;   // Read address bus, width determined from RAM_DEPTH
  <wire_or_reg> [(NB_COL*COL_WIDTH)-1:0] <dina>;   // RAM input data
  <wire_or_reg> <clka>;                            // Write clock
  <wire_or_reg> <clkb>;                            // Read clock
  <wire_or_reg> [NB_COL-1:0] <wea>;                // Byte-write enable
  <wire_or_reg> <enb>;  			   // Read Enable, for additional power savings, disable when not in use
  <wire_or_reg> <rstb>;                            // Output reset (does not affect memory contents)
  <wire_or_reg> <regceb>;                          // Output register enable
  wire [(NB_COL*COL_WIDTH)-1:0] <doutb>;           // RAM output data

  reg [(NB_COL*COL_WIDTH)-1:0] <ram_name> [RAM_DEPTH-1:0];
  reg [(NB_COL*COL_WIDTH)-1:0] <ram_data> = {(NB_COL*COL_WIDTH){1'b0}};

  // The following code either initializes the memory values to a specified file or to all zeros to match hardware
  generate
    if (INIT_FILE != "") begin: use_init_file
      initial
        $readmemh(INIT_FILE, <ram_name>, 0, RAM_DEPTH-1);
    end else begin: init_bram_to_zero
      integer ram_index;
      initial
        for (ram_index = 0; ram_index < RAM_DEPTH; ram_index = ram_index + 1)
          <ram_name>[ram_index] = {(NB_COL*COL_WIDTH){1'b0}};
    end
  endgenerate

  always @(posedge <clkb>)
    if (<enb>)
      <ram_data> <= <ram_name>[<addrb>];

  generate
  genvar i;
     for (i = 0; i < NB_COL; i = i+1) begin: byte_write
       always @(posedge <clka>)
         if (<wea>[i])
           <ram_name>[<addra>][(i+1)*COL_WIDTH-1:i*COL_WIDTH] <= <dina>[(i+1)*COL_WIDTH-1:i*COL_WIDTH];
      end
  endgenerate

  //  The following code generates HIGH_PERFORMANCE (use output register) or LOW_LATENCY (no output register)
  generate
    if (RAM_PERFORMANCE == "LOW_LATENCY") begin: no_output_register

      // The following is a 1 clock cycle read latency at the cost of a longer clock-to-out timing
       assign <doutb> = <ram_data>;

    end else begin: output_register

      // The following is a 2 clock cycle read latency with improve clock-to-out timing

      reg [(NB_COL*COL_WIDTH)-1:0] doutb_reg = {(NB_COL*COL_WIDTH){1'b0}};

      always @(posedge <clkb>)
        if (<rstb>)
          doutb_reg <= {(NB_COL*COL_WIDTH){1'b0}};
        else if (<regceb>)
          doutb_reg <= <ram_data>;

      assign <doutb> = doutb_reg;

    end
  endgenerate

  //  The following function calculates the address width based on specified RAM depth
  function integer clogb2;
    input integer depth;
      for (clogb2=0; depth>0; clogb2=clogb2+1)
        depth = depth >> 1;
  endfunction
*/