# Makefile
# See https://docs.cocotb.org/en/stable/quickstart.html for more info

# defaults
SIM ?= icarus
FST ?= -fst # Use more efficient FST format
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(CURDIR)/../src
PROJECT_SOURCES = motif_control_isa.sv motif_sequencer_host.sv motif_transaction.sv motif_core.sv motif_event_frontend.sv motif_fifo.sv motif_host_spi.sv motif_pad_guardian.sv motif_sequential_shift.sv motif_shift_rx_count.sv motif_shift_tx.sv motif_timed_sample.sv motif_watchdog.sv tt_um_wellitsabhinav_motif.sv

ifneq ($(GATES),yes)

# RTL simulation:
SIM_BUILD				= sim_build/rtl
VERILOG_SOURCES += $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES))

else

# Gate level simulation:
SIM_BUILD				= sim_build/gl
COMPILE_ARGS    += -DGL_TEST
COMPILE_ARGS    += -DFUNCTIONAL
COMPILE_ARGS    += -DSIM
VERILOG_SOURCES += $(PDK_ROOT)/ihp-sg13cmos5l/libs.ref/sg13cmos5l_io/verilog/sg13cmos5l_io.v
PDK_STD_MODEL = $(PDK_ROOT)/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog/sg13cmos5l_stdcell.v
GATE_MODELS = $(CURDIR)/$(SIM_BUILD)/stdcell-functional.v
VERILOG_SOURCES += $(GATE_MODELS)
VERILOG_SOURCES += $(PDK_ROOT)/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog/sg13cmos5l_udp.v

# this gets copied in by the GDS action workflow
VERILOG_SOURCES += $(CURDIR)/gate_level_netlist.v

$(GATE_MODELS): $(PDK_STD_MODEL) $(SRC_DIR)/../tools/prepare_gate_models.py
	python $(SRC_DIR)/../tools/prepare_gate_models.py $< $@

endif

# Allow sharing configuration between design and testbench via `include`:
COMPILE_ARGS 		+= -I$(SRC_DIR)

# Include the testbench sources:
VERILOG_SOURCES += $(CURDIR)/tb.v
TOPLEVEL = tb

# List test modules to run, separated by commas and without the .py suffix:
COCOTB_TEST_MODULES = test

# include cocotb's make rules to take care of the simulator setup
.DEFAULT_GOAL := sim
include $(shell cocotb-config --makefiles)/Makefile.sim
