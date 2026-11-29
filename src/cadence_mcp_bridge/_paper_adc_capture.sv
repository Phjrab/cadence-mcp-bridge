// Checks the extracted appendix modules through their external ports.
// All rows are sampled after the fast edge and the derived clock's NBA region.
`ifdef MEASURED_CLOCK
`timescale 1fs/1fs
`endif
module capture_tb;
    parameter W=14, K=16;
    parameter reg [63:0] HIGH_FS=488281250, SETUP_FS=1000000;
    reg clk=0, rst=0, bit_in=0;
    reg signed [W-1:0] word_in=0;
    wire signed [W-1:0] integ, comb, adc;
    wire [W-1:0] coded;
    wire slow;
    integer stim, status, i, bit_word, word, reset_value;
    reg [8191:0] path;
`ifdef MEASURED_CLOCK
    integer times_file;
    reg [63:0] measured_edge_fs;
`endif

    CIC_verilog_v1 #(.WIDTH(W),.K(K)) dut(bit_in,clk,rst,adc);
    Integrator_cic #(.WIDTH(W)) integ_only(word_in,clk,rst,integ);
    Differentiator_cic #(.WIDTH(W)) comb_only(word_in,clk,rst,comb);
    coder_verilog #(.CN(W)) coder_only(bit_in,coded);
    Clock_divider_cic #(.K(K)) divider_only(clk,rst,slow);
    initial begin
        if (!$value$plusargs("stim=%s",path)) $fatal(1,"stimulus missing");
        stim=$fopen(path,"r");
        if (!stim) $fatal(1,"cannot open stimulus");
`ifdef MEASURED_CLOCK
        times_file=$fopen("measured-edge-fs.txt","r");
        if (!times_file) $fatal(1,"missing physical input edge times");
`endif
        // Force an event on the legacy combinational coder and asynchronous reset.
        bit_in=1'bx; #1; bit_in=0; rst=1; #1;
        $display("RESET %0d %0d %0d %0d",integ,comb,slow,adc);
        rst=0; i=0;
        while (!$feof(stim)) begin
            status=$fscanf(stim,"%d %d %d",bit_word,word,reset_value);
            if (status==3) begin
`ifdef MEASURED_CLOCK
                if ($fscanf(times_file,"%d",measured_edge_fs)!=1 ||
                    measured_edge_fs <= $time+SETUP_FS) $fatal(1,"bad physical edge schedule");
                #(measured_edge_fs-$time-SETUP_FS);
                bit_in=bit_word; word_in=word; rst=reset_value; #(SETUP_FS);
`else
                bit_in=bit_word; word_in=word; rst=reset_value; #2;
`endif
                clk=1; #2;
                $display("T %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d",
                    i,slow,$signed(coded),integ,comb,dut.I1,dut.I2,dut.I3,
                    dut.D1,dut.D2,dut.Y,adc);
`ifdef MEASURED_CLOCK
                #(HIGH_FS-2); clk=0;
`else
                clk=0; #2;
`endif
                i=i+1;
            end
        end
        $fclose(stim); $finish;
    end
endmodule
