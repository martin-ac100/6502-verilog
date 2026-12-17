# sim/Makefile - build obj_dir/libmos6502.so from the Verilator-generated
# model plus sim_main.cpp.
#
# Usage (from this directory):
#   make          # generates the Verilator model, builds the shared library
#   make clean
#
# The build intentionally keeps the object tree (obj_dir/) so the Python
# package can load the library directly from sim/obj_dir/.

VERILATOR      ?= verilator
VERILATOR_ROOT ?= $(shell $(VERILATOR) --getenv VERILATOR_ROOT 2>/dev/null)
OBJDIR         ?= obj_dir
CXX            ?= g++
CXXFLAGS       ?= -O2 -std=c++17 -Wall -Wextra
CXXFLAGS       += -I$(OBJDIR)
CXXFLAGS       += -I$(VERILATOR_ROOT)/include -I$(VERILATOR_ROOT)/include/vltstd
CXXFLAGS       += -fPIC
LDLIBS         ?=

RTL := ../rtl/ram_64k.v ../rtl/mmio_uart.v ../rtl/cpu_6502_core.v ../rtl/soc_6502.v

.PHONY: all clean

all: $(OBJDIR)/libmos6502.so

$(OBJDIR):
	mkdir -p $(OBJDIR)

# Generate the C++ model (once, or whenever the RTL changes).
$(OBJDIR)/Vsoc_6502.h: $(OBJDIR) $(RTL)
	$(VERILATOR) --cc --public-flat-rw --top-module soc_6502 \
	    -Mdir $(OBJDIR) -CFLAGS "-fPIC -O2" $(RTL)

# Build the Verilator static libraries (libVsoc_6502.a, libverilated.a).
$(OBJDIR)/libVsoc_6502.a $(OBJDIR)/libverilated.a: $(OBJDIR)/Vsoc_6502.h
	$(MAKE) -C $(OBJDIR) -f Vsoc_6502.mk libVsoc_6502 libverilated.a -j$(shell nproc)

$(OBJDIR)/libmos6502.so: $(OBJDIR)/libVsoc_6502.a $(OBJDIR)/libverilated.a sim_main.cpp
	$(CXX) $(CXXFLAGS) -shared -o $@ \
	    -I$(OBJDIR) sim_main.cpp \
	    $(OBJDIR)/libVsoc_6502.a $(OBJDIR)/libverilated.a $(LDLIBS)

clean:
	rm -rf $(OBJDIR)
