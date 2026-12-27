# SASES Domain Workers

## CadQuery CAD worker

Isolated venv:

```text
D:\SASES-Tools\cadworker\venv
```

Installed with:

```text
cadquery==2.8.0
```

Start:

```powershell
.\scripts\start_cad_worker.ps1
```

Endpoint:

```text
http://127.0.0.1:8791
```

Capability:

```text
sases.cad.box
```

Parameters:

```text
width, depth, height, fillet, hole_diameter (mm)
```

Artifacts:

```text
part.step      B-rep CAD
part.stl       preview mesh
preview.svg    projection preview
report.json    volume / bounding box / parameters
```

The first worker start can take about 75 seconds while CadQuery/OCP imports.
`data/capability_workers.json` registers this worker. It is a localhost-only,
unauthenticated capability worker; expose it only on a trusted network.

## Godot 2D game worker

Portable engine:

```text
D:\SASES-Tools\godot\Godot_v4.8-stable_win64.exe
```

Start:

```powershell
.\scripts\start_game_worker.ps1
```

Endpoint:

```text
http://127.0.0.1:8792
```

Capability:

```text
sases.game.godot2d
```

Parameters:

```text
title, coins, player_speed
```

The worker generates a playable 2D coin-collection Godot project, runs
`--import`, runs the project headless, exports `game.pck`, then runs the PCK
with `--main-pack` to verify it. Artifacts are `game.pck`, `project.zip`, and
`report.json`.

PCK is playable with the portable Godot engine:

```powershell
Godot_v4.8-stable_win64.exe --main-pack game.pck
```

Export templates are not installed; this worker validates and exports PCK
rather than a standalone .exe. It is a simple playable 2D game adapter, not a
3A game pipeline.

## OSS CAD Suite FPGA worker

Tool suite:

```text
D:\SASES-Tools\oss-cad-suite\oss-cad-suite
version 20261223
```

Start:

```powershell
.\scripts\start_eda_worker.ps1
```

Endpoint:

```text
http://127.0.0.1:8793
```

Capability:

```text
sases.eda.fpga
```

Parameters:

```text
design=counter|uart
width
clock_mhz
baud
board=auto|icestick
program=true|false
```

Flow:

```text
Verilator lint
-> Yosys synth_ice40
-> Icarus simulation (VCD)
-> nextpnr-ice40 HX8K/CT256 place&route
-> icepack iCE40 bitstream
```

Artifacts:

```text
top.bin                 bitstream
top.asc                 placement/routing ASCII
top.json                synthesized netlist
top.v                   Verilog source
top.vcd                 simulation waveform
nextpnr-report.json     timing/utilization
report.json             pipeline report
```

This is a real FPGA flow, not ASIC tapeout. Pins are auto-placed without a PCF
board constraint, so the bitstream is device-valid but not board-specific.
The OSS CAD Suite archive was SHA256-verified against the GitHub release asset.

`design=uart` generates an 8N1 UART transmitter with `start`, `data[7:0]`,
`tx`, and `busy` ports. The worker verifies it with Icarus simulation and
publishes a VCD waveform. The content viewer renders VCD waveforms with a
canvas viewer when the artifact name ends in `.vcd`.

### iCEstick board profile

Params:

```text
board=icestick
width=4
clock_mhz=12
program=true|false
```

PCF:

```text
set_io clk 21
set_io led[0] 99
set_io led[1] 98
set_io led[2] 97
set_io led[3] 96
```

Target: iCE40HX1K / TQ144. The iCEstick has no dedicated reset input in this
profile, so the board design uses an initialized counter without reset.

When `program=true`, the worker runs:

```text
openFPGALoader -b ice40_generic -m top.bin
```

If no FTDI FPGA board is connected, the worker still returns the generated
artifact and reports `program_ok=false` with the openFPGALoader error. A real
programming result requires a connected iCEstick/FTDI board.
