# Build a Wii homebrew DOL with the official devkitPro tools.
ifeq ($(strip $(DEVKITPRO)),)
$(error Set DEVKITPRO to the devkitPro installation directory)
endif
DEVKITPPC ?= $(DEVKITPRO)/devkitPPC
export PATH := $(DEVKITPPC)/bin:$(DEVKITPRO)/tools/bin:$(PATH)

CC := powerpc-eabi-gcc
ELF2DOL := elf2dol
BUILD := build
SOURCES := $(sort $(wildcard source/*.c))
OBJECTS := $(patsubst source/%.c,$(BUILD)/%.o,$(SOURCES))
ARCH := -mrvl -mcpu=750 -meabi -mhard-float
CPPFLAGS := -DGEKKO -I$(DEVKITPRO)/libogc/include
CFLAGS := $(ARCH) -std=gnu11 -Os -Wall -Wextra -Werror -ffunction-sections -fdata-sections -MMD -MP
LDFLAGS := $(ARCH) -Wl,--gc-sections -L$(DEVKITPRO)/libogc/lib/wii
LDLIBS := -lwiiuse -lbte -logc -lm

.PHONY: all clean package
all: $(BUILD)/boot.dol

$(BUILD):
	mkdir -p $@

$(BUILD)/%.o: source/%.c | $(BUILD)
	$(CC) $(CPPFLAGS) $(CFLAGS) -c $< -o $@

$(BUILD)/boot.elf: $(OBJECTS)
	$(CC) $(LDFLAGS) $^ $(LDLIBS) -o $@

$(BUILD)/boot.dol: $(BUILD)/boot.elf
	$(ELF2DOL) $< $@

package: all
	python3 scripts/package.py

clean:
	rm -rf $(BUILD) dist

-include $(OBJECTS:.o=.d)
