// Шаблон самопроверяющего тестбенча (навык fpga-testbench).
// Заменить: <dut> — имя модуля, порты, параметры, раздел «Проверки».
// Соглашения шаблона (на них опирается scripts/run_sim.py):
//   - каждая проверка печатает «OK …» или «FAIL …» и считает ошибки;
//   - текст в $display — латиницей: ModelSim ASE 13.1 портит кириллицу в выводе (комментарии — по-русски);
//   - в конце одна строка «TB RESULT: PASS (N checks)» или «TB RESULT: FAIL (E of N checks)»;
//   - сторожевой таймер завершает зависшую симуляцию с FAIL;
//   - входы меняются по спаду такта, выходы проверяются после фронта (#1) — без гонок.
`timescale 1ns / 1ps
`default_nettype none

module tb_dut;
    // ---------- такт и сброс ----------
    localparam CLK_PERIOD = 20;            // нс; 50 МГц как у плат DE10-Lite/DE1-SoC
    reg clk = 1'b0;
    always #(CLK_PERIOD / 2) clk = ~clk;
    reg rst_n = 1'b0;                      // активный ноль, как KEY на платах Terasic

    // ---------- входы и выходы проверяемого модуля ----------
    reg  [7:0] a = 8'd0, b = 8'd0;
    wire [8:0] y;

    // Параметры, задающие частоты и делители, уменьшай: иначе симуляция идёт часами.
    // <dut> #(.CLK_HZ(1000)) dut (...)
    adder dut (.clk(clk), .rst_n(rst_n), .a(a), .b(b), .y(y));

    // ---------- учёт проверок ----------
    integer checks = 0, errors = 0;
    // Время — %0d, а не %0t: при точности 1ps формат %0t печатает пикосекунды (25 нс -> 25000).
    task check(input [63:0] got, input [63:0] exp, input [8*40-1:0] what);
        begin
            checks = checks + 1;
            if (got !== exp) begin                       // !== : x и z тоже считаются расхождением
                errors = errors + 1;
                $display("FAIL %0d ns: %0s: got %0h, expected %0h", $time, what, got, exp);
            end else
                $display("OK   %0d ns: %0s = %0h", $time, what, got);
        end
    endtask

    // ---------- сторожевой таймер ----------
    initial begin
        #(CLK_PERIOD * 100_000);                         // подобрать с запасом под длину теста
        $display("FAIL: watchdog - test did not finish");
        $display("TB RESULT: FAIL (timeout, %0d of %0d checks)", errors + 1, checks);
        $finish;
    end

    // ---------- проверки ----------
    integer i, j;
    initial begin
        // $dumpfile("tb.vcd"); $dumpvars(0, tb_dut);    // временные диаграммы для GTKWave, если нужны
        repeat (3) @(posedge clk);
        @(negedge clk) rst_n = 1'b1;                     // снять сброс по спаду, вдали от фронта

        // Эталон — независимая модель или таблица из задания, а не копия логики модуля.
        for (i = 0; i < 256; i = i + 17)
            for (j = 0; j < 256; j = j + 13) begin
                @(negedge clk) begin a = i; b = j; end
                @(posedge clk); #1;                      // модуль с регистром на выходе: +1 такт
                @(posedge clk); #1;
                check(y, i + j, "a + b");
            end

        if (errors == 0) $display("TB RESULT: PASS (%0d checks)", checks);
        else             $display("TB RESULT: FAIL (%0d of %0d checks)", errors, checks);
        $finish;
    end
endmodule

`default_nettype wire
