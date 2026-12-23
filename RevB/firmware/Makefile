# OPI3W UPS Rev B supervisor firmware (ATtiny1617)
# make            -> build ups_fw.hex
# make flash PORT=COM5   -> program over SerialUPDI (pymcuprog)
MCU   = attiny1617
CC   ?= avr-gcc
OBJCOPY ?= avr-objcopy
SIZE ?= avr-size
CFLAGS = -mmcu=$(MCU) -Os -std=gnu99 -Wall -Wextra -ffunction-sections -fdata-sections -DF_CPU=3333333UL
LDFLAGS = -mmcu=$(MCU) -Wl,--gc-sections

all: ups_fw.hex

ups_fw.elf: main_avr.c ups_logic.c ups_logic.h
	$(CC) $(CFLAGS) $(LDFLAGS) main_avr.c ups_logic.c -o $@
	$(SIZE) $@

ups_fw.hex: ups_fw.elf
	$(OBJCOPY) -O ihex -R .eeprom $< $@

flash: ups_fw.hex
	pymcuprog write -t uart -u $(PORT) -d $(MCU) -f ups_fw.hex --erase --verify

clean:
	rm -f ups_fw.elf ups_fw.hex
