"""OSS CAD Suite FPGA worker for SASES.

Capability: sases.eda.fpga
Design: parameterized counter, iCE40 HX8K / CT256
Flow: Verilator lint -> Yosys synth_ice40 -> Icarus simulation (VCD)
      -> nextpnr-ice40 place/route -> icepack bitstream
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SUITE = Path(os.environ.get("SASES_OSS_CAD_SUITE") or r"D:\SASES-Tools\oss-cad-suite\oss-cad-suite")


def _clean_int(value, default, lo, hi):
    try:
        n = int(value)
    except Exception:
        n = default
    return max(lo, min(hi, n))


def _env():
    env = dict(os.environ)
    env["PATH"] = str(SUITE / "bin") + ";" + str(SUITE / "lib") + ";" + env.get("PATH", "")
    env["VERILATOR_ROOT"] = str(SUITE / "share" / "verilator")
    return env


def _run(args, cwd, timeout=180):
    return subprocess.run([str(a) for a in args], cwd=str(cwd), env=_env(),
                          capture_output=True, text=True, timeout=timeout,
                          encoding="utf-8", errors="replace")


def _need(result, label):
    if result.returncode != 0:
        raise RuntimeError(label + " failed: " + (result.stdout + result.stderr)[-700:])
    return result.stdout + result.stderr


def build_fpga(params: dict) -> dict:
    board = str(params.get("board") or "auto").strip().lower()
    if board not in ("auto", "icestick"):
        raise ValueError("unsupported board: " + board)
    width = _clean_int(params.get("width"), 4, 4, 5 if board == "icestick" else 10)
    clock_mhz = _clean_int(params.get("clock_mhz"), 12 if board == "icestick" else 25, 5, 100)
    program = str(params.get("program") or "").lower() in ("1", "true", "yes", "on")
    design = str(params.get("design") or "counter").strip().lower()
    if design not in ("counter", "uart"):
        raise ValueError("unsupported design: " + design)
    if design == "uart" and board == "icestick":
        raise ValueError("icestick profile only supports counter")
    baud = _clean_int(params.get("baud"), 115200, 9600, 1000000)
    uart_divisor = max(1, int(round(clock_mhz * 1000000.0 / baud)))
    if board == "icestick" and width > 5:
        raise ValueError("icestick has only 5 LEDs")
    with tempfile.TemporaryDirectory(prefix="sases-eda-") as tmp:
        root = Path(tmp)
        pcf = ""
        if board == "icestick":
            led_pins = [99, 98, 97, 96, 95]
            pcf = "set_io clk 21\n" + "".join(
                "set_io led[%d] %d\n" % (i, led_pins[i]) for i in range(width))
            (root / "icestick.pcf").write_text(pcf, encoding="utf-8")
            top_v = f'''module top(input clk, output reg [{width-1}:0] led);
initial led = {width}'d0;
always @(posedge clk) led <= led + {width}'d1;
endmodule
'''
            tb_v = f'''`timescale 1ns/1ps
module tb;
reg clk = 0;
wire [{width-1}:0] led;
top dut(.clk(clk), .led(led));
always #5 clk = ~clk;
initial begin
  $dumpfile("top.vcd");
  $dumpvars(0, tb);
  #100 $display("SASES_EDA_SIM led=%0d", led);
  $finish;
end
endmodule
'''
        elif design == "uart":
            top_v = f'''module top(input clk, input rst, input start, input [7:0] data,
           output reg tx, output reg busy);
localparam [15:0] DIV = 16'd{uart_divisor};
reg [15:0] div_cnt;
reg [3:0] bit_idx;
reg [7:0] shreg;
reg [1:0] state;
always @(posedge clk) begin
  if (rst) begin
    state <= 2'd0; tx <= 1'b1; busy <= 1'b0; div_cnt <= 0; bit_idx <= 0; shreg <= 0;
  end else begin
    case (state)
      2'd0: begin
        tx <= 1'b1; busy <= 1'b0; div_cnt <= 0;
        if (start) begin shreg <= data; busy <= 1'b1; tx <= 1'b0; state <= 2'd1; end
      end
      2'd1: begin
        if (div_cnt == DIV - 16'd1) begin
          div_cnt <= 0; tx <= shreg[0]; shreg <= {{1'b0, shreg[7:1]}};
          bit_idx <= 0; state <= 2'd2;
        end else div_cnt <= div_cnt + 16'd1;
      end
      2'd2: begin
        if (div_cnt == DIV - 16'd1) begin
          div_cnt <= 0;
          if (bit_idx == 4'd7) begin tx <= 1'b1; state <= 2'd3; end
          else begin bit_idx <= bit_idx + 4'd1; tx <= shreg[0]; shreg <= {{1'b0, shreg[7:1]}}; end
        end else div_cnt <= div_cnt + 16'd1;
      end
      2'd3: begin
        if (div_cnt == DIV - 16'd1) begin div_cnt <= 0; state <= 2'd0; busy <= 1'b0; tx <= 1'b1; end
        else div_cnt <= div_cnt + 16'd1;
      end
      default: state <= 2'd0;
    endcase
  end
end
endmodule
'''
            tb_v = f'''`timescale 1ns/1ps
module tb;
reg clk = 0;
reg rst = 1;
reg start = 0;
reg [7:0] data = 8'hA5;
wire tx;
wire busy;
top dut(.clk(clk), .rst(rst), .start(start), .data(data), .tx(tx), .busy(busy));
always #5 clk = ~clk;
initial begin
  $dumpfile("top.vcd");
  $dumpvars(0, tb);
  #12 rst = 0;
  #20 data = 8'hA5; start = 1;
  #10 start = 0;
  #20;
  wait (busy == 1);
  wait (busy == 0);
  #100 $display("SASES_EDA_SIM tx=%0d busy=%0d", tx, busy);
  $finish;
end
endmodule
'''
        else:
            top_v = f'''module top(input clk, input rst, output reg [{width-1}:0] led);
always @(posedge clk) begin
  if (rst) led <= {width}'d0;
  else led <= led + {width}'d1;
end
endmodule
'''
            tb_v = f'''`timescale 1ns/1ps
module tb;
reg clk = 0;
reg rst = 1;
wire [{width-1}:0] led;
top dut(.clk(clk), .rst(rst), .led(led));
always #5 clk = ~clk;
initial begin
  $dumpfile("top.vcd");
  $dumpvars(0, tb);
  #12 rst = 0;
  #100 $display("SASES_EDA_SIM led=%0d", led);
  $finish;
end
endmodule
'''
        (root / "top.v").write_text(top_v, encoding="utf-8")
        (root / "tb.v").write_text(tb_v, encoding="utf-8")

        lint = _run([SUITE / "bin" / "verilator_bin.exe", "--lint-only", "-Wall",
                     "--top-module", "top", "top.v"], root)
        lint_out = lint.stdout + lint.stderr
        _need(lint, "Verilator lint")
        synth = _run([SUITE / "bin" / "yosys.exe", "-q", "-l", "yosys.log", "-p",
                      "read_verilog top.v; synth_ice40 -top top -json top.json; stat"], root)
        _need(synth, "Yosys synthesis")
        compile_sim = _run([SUITE / "bin" / "iverilog.exe", "-g2012",
                            "-o", "sim.vvp", "tb.v", "top.v"], root)
        _need(compile_sim, "Icarus compile")
        sim = _run([SUITE / "bin" / "vvp.exe", "sim.vvp"], root)
        sim_out = _need(sim, "Icarus simulation")
        led_match = re.search(r"SASES_EDA_SIM led=(\d+)", sim_out)
        uart_match = re.search(r"SASES_EDA_SIM tx=(\d+) busy=(\d+)", sim_out)
        if design == "uart":
            if not uart_match:
                raise RuntimeError("UART simulation did not print SASES_EDA_SIM")
        elif not led_match:
            raise RuntimeError("simulation did not print SASES_EDA_SIM")
        pnr_args = [SUITE / "bin" / "nextpnr-ice40.exe"]
        if board == "icestick":
            pnr_args += ["--hx1k", "--package", "tq144", "--pcf", "icestick.pcf"]
        else:
            pnr_args += ["--hx8k", "--package", "ct256", "--pcf-allow-unconstrained"]
        pnr_args += ["--json", "top.json", "--asc", "top.asc", "--freq", clock_mhz,
                     "--seed", "1", "--report", "nextpnr-report.json"]
        pnr = _run(pnr_args, root)
        pnr_out = pnr.stdout + pnr.stderr
        _need(pnr, "nextpnr")
        pack = _run([SUITE / "bin" / "icepack.exe", "top.asc", "top.bin"], root)
        _need(pack, "icepack")
        bitstream = (root / "top.bin").read_bytes()
        if len(bitstream) < 1000 or bitstream[:4] != b"\xff\x00\x00\xff":
            raise RuntimeError("invalid iCE40 bitstream header")
        program_ok = None
        program_error = ""
        if program:
            if board != "icestick":
                raise ValueError("program=true requires board=icestick")
            try:
                prog = _run([SUITE / "bin" / "openFPGALoader.exe",
                             "-b", "ice40_generic", "-m", "top.bin"], root, timeout=40)
                program_ok = prog.returncode == 0
                program_error = "" if program_ok else (prog.stdout + prog.stderr)[-400:]
            except Exception as exc:
                program_ok = False
                program_error = str(exc)[:400]
        pnr_report = {}
        try:
            pnr_report = json.loads((root / "nextpnr-report.json").read_text(encoding="utf-8"))
        except Exception:
            pass
        fmax = {}
        for name, data in (pnr_report.get("fmax") or {}).items():
            if isinstance(data, dict):
                fmax[name] = {"achieved_mhz": data.get("achieved"), "constraint_mhz": data.get("constraint")}
        report = {
            "ok": True, "flow": "yosys->verilator->iverilog->nextpnr->icepack",
            "board": board,
            "device": "iCE40HX1K" if board == "icestick" else "iCE40HX8K",
            "package": "TQ144" if board == "icestick" else "CT256",
            "design": design, "width": width, "clock_mhz": clock_mhz,
            "baud": baud, "uart_divisor": uart_divisor,
            "pcf": pcf,
            "program_requested": program, "program_ok": program_ok,
            "program_error": program_error,
            "verilator_lint_ok": True,
            "yosys_synth_ok": True, "iverilog_sim_ok": True,
            "nextpnr_ok": True, "icepack_ok": True,
            "sim_led": int(led_match.group(1)) if led_match else None,
            "sim_tx": int(uart_match.group(1)) if uart_match else None,
            "sim_busy": int(uart_match.group(2)) if uart_match else None,
            "bitstream_bytes": len(bitstream),
            "bitstream_magic": bitstream[:4].hex(),
            "fmax": fmax,
            "utilization": pnr_report.get("utilization") or {},
            "warnings": [line for line in (lint_out + pnr_out).splitlines() if "Warning" in line or "warning" in line][:20],
        }
        report_bytes = json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8")
        artifacts = [
            {"name": "top.bin", "kind": "eda", "format": "bitstream",
             "content_base64": base64.b64encode(bitstream).decode("ascii")},
            {"name": "top.asc", "kind": "eda", "format": "asc",
             "content_base64": base64.b64encode((root / "top.asc").read_bytes()).decode("ascii")},
            {"name": "top.json", "kind": "code", "format": "json",
             "content_base64": base64.b64encode((root / "top.json").read_bytes()).decode("ascii")},
            {"name": "top.v", "kind": "eda", "format": "verilog",
             "content_base64": base64.b64encode(top_v.encode("utf-8")).decode("ascii")},
            *([{"name": "icestick.pcf", "kind": "eda", "format": "pcf",
                "content_base64": base64.b64encode(pcf.encode("utf-8")).decode("ascii")}]
              if board == "icestick" else []),
            {"name": "top.vcd", "kind": "eda", "format": "vcd",
             "content_base64": base64.b64encode((root / "top.vcd").read_bytes()).decode("ascii")},
            {"name": "nextpnr-report.json", "kind": "code", "format": "json",
             "content_base64": base64.b64encode((root / "nextpnr-report.json").read_bytes()).decode("ascii")},
            {"name": "report.json", "kind": "code", "format": "json",
             "content_base64": base64.b64encode(report_bytes).decode("ascii")},
        ]
    return {"ok": True, "result": report, "artifacts": artifacts}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def _send(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/health", "/manifest"):
            self._send(200, {"ok": True, "worker": "oss-cad-suite",
                             "suite": "20261223", "capabilities": ["sases.eda.fpga"]})
            return
        self._send(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        if self.path != "/run":
            self._send(404, {"ok": False, "error": "not found"})
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
            if str(body.get("capability_id") or "") != "sases.eda.fpga":
                raise ValueError("unsupported capability")
            self._send(200, build_fpga(body.get("params") or {}))
        except Exception as exc:
            self._send(200, {"ok": False, "error": str(exc)[:700]})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8793
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
