# Q2 hardware

What's known about the Shanling Q2's hardware: Shanling's published specs, what the stock firmware shows of the parts inside, and what Shanling has said about build tolerances and warranty.

## Specifications

Shanling's figures, as retailers and the launch press list them ([Audiophonics](https://www.audiophonics.fr/en/dap-digital-audio-player-hifi/shanling-q2-black-p-22390.html), [Phile-web](https://www.phileweb.com/sp/news/d-av/202609/18/65987.html)).

|              |                                                                          |
| ------------ | ------------------------------------------------------------------------ |
| SoC          | Ingenic X2000                                                            |
| RAM          | 128 MB, no swap                                                          |
| DAC          | 4 × Cirrus Logic CS43131                                                 |
| Decoding     | PCM to 768 kHz / 32-bit, DSD512                                          |
| Screen       | 2.09 in touchscreen, 320 × 375                                           |
| Controls     | Touch wheel, Centre button, four side buttons                            |
| Storage      | microSD, up to 2 TB; no user storage inside                              |
| Battery      | 1850 mAh: 13.5 h on 3.5 mm, 12.5 h on 4.4 mm, 16.5 h on Bluetooth (LDAC) |
| Bluetooth    | 5.2, send and receive; LDAC, aptX HD, aptX, AAC, SBC                     |
| Wi-Fi        | Yes (AirPlay, DLNA in stock firmware)                                    |
| USB          | USB-C: charging, USB DAC to 384 kHz / 32-bit, digital out                |
| Size, weight | 80 × 50 × 13.5 mm, 83 g; aluminium and glass                             |
| Colours      | Smoke grey, silver, orange                                               |

| Output                        | 3.5 mm               | 4.4 mm balanced      |
| ----------------------------- | -------------------- | -------------------- |
| Power @ 32 Ω, low / high gain | 30 / 120 mW          | 120 / 425 mW         |
| Line out                      | 1.9 Vrms             | 3.8 Vrms             |
| SNR, dynamic range @ 32 Ω     | 125 dB               | 130 dB               |
| THD+N @ 32 Ω                  | 0.0005%              | 0.0006%              |
| Crosstalk @ 32 Ω              | 65 dB                | 110 dB               |
| Output impedance              | 1.4 Ω                | 1.8 Ω                |
| Frequency response            | 20 Hz–40 kHz (±1 dB) | 20 Hz–40 kHz (±1 dB) |

## Inside, as the device reports it

Read off a Q2 running stock V1.36's kernel (`/proc`, `/sys`, the device tree) and from the stock rootfs; [internals.md](internals.md) has the detail behind the firmware lines.

| Part              | Chip, driver                                                                                                                        | Bus                            |
| ----------------- | ----------------------------------------------------------------------------------------------------------------------------------- | ------------------------------ |
| SoC               | Ingenic X2000, two XBurst2 hardware threads at 1.2 GHz, DDR at 750 MHz, Linux 5.10.21+                                              |                                |
| RAM               | 128 MB, no swap                                                                                                                     |
| Flash             | 128 MB SPI NAND, ID `e5 71` (Dosilicon's ID, as on the DS35Q1GA), on the X2000's SFC: 2 KB pages, 64 B OOB, 128 KB blocks           | SFC                            |
| DAC               | 4 × CS43131, one I²C device `4xcs43131` (`codec_cs43131.ko`, `/dev/shanling_dac`); ALSA card `ecodec-sound-card`, one playback PCM  | I²C 5 @ 0x31, I²S 1            |
| Power             | X-Powers AXP2101 PMIC (chip ID `0x4a`), charger and power key (`axp2101-pek`)                                                       | I²C 6 (GPIO bit-banged) @ 0x34 |
| Fuel gauge        | CellWise CW2015 (`cw2015_driver`)                                                                                                   | I²C 0 @ 0x62                   |
| Touchscreen       | Hynitron CST8xx-family controller (IC type `0xb6`, firmware project 38 v2; `hyn,66xx`, `hyn_touch` V2.9, input `hyn_ts`)            | I²C 3 @ 0x5a                   |
| Touch wheel       | A second Hynitron CST8xx-family controller (driver firmware IC type `0xb6`; `hyn,66xx`, `hyn_slider` V2.25, input `hyn_sliderbar`)  | I²C 2 @ 0x15                   |
| Screen            | `lcd_h0209s` panel, 320 × 375, 32-bit framebuffer `jzfb` double-buffered (320 × 750 virtual), 9.3 MHz pixel clock, 60 Hz refresh    |                                |
| Buttons           | `md-gpio-keys` (`keyboard_gpio_add`); Centre is also the AXP2101's power key                                                        | GPIO                           |
| Wi-Fi + Bluetooth | Realtek RTL8733BS (SDIO `0x024c:0xb733`, `8733bs`); Bluetooth over UART H5 (`hci_uart_h5`)                                          | MSC1 (SDIO), UART0             |
| microSD           | X2000 SDHCI (ADMA), `mmcblk4`; cards run at SD High Speed (50 MHz bus), not UHS-I; exFAT or FAT32                                   | MSC2                           |
| Speaker           | Buzzer on the X2000's built-in MCU (`soc_mcu`, `cmd_mcu write_str buzzer`)                                                          |                                |
| USB               | Synopsys DesignWare OTG (`dwc2`, 9 endpoints), high speed (USB 2.0); host drivers for storage, HID core, audio and UVC are built in |                                |
| Clock             | The X2000's RTC (`rtc-ingenic`), with a wake alarm                                                                                  |                                |
| Other             | Watchdog (`soc_watchdog`), SAR ADC (`soc_adc`, four aux channels), PWM, rotator (`soc_rotator`)                                     |                                |

- **Serial console:** `ttyS3`, 115200 8N1, booted `quiet`.
- **Boot:** the kernel reaches `/linuxrc` 0.57 s in, the UI drivers (screen, touch, DAC, radio) are up by 2.2 s, and the DAC's first stream opens at 44.1 kHz by 5.6 s. The RTC keeps the time across a reboot. UARTs `ttyS0`-`ttyS4` and `ttyS9` exist.
- **Centre:** one button that reaches two chips. The X2000 reads it on GPIO `PE31` as `KEY_POWER` (116), active low and able to wake it (`keyboard_gpio_add.sh`): every normal press. It is also the AXP2101's power key (`axp2101-pek` in the device tree): it turns the Q2 on from off, and a 10-15 s hold (the device tree sets 10 s) cuts the power even when the software is frozen. There is no public schematic: the shared wiring is inferred from these settings and from what the button does.
- **Wheel:** stock reads position (1–200 per turn) and pressure through tslib. Q2 Pod [tracks releases separately](internals.md#hooks) for the wheel and screen. A [wheel tick](internals.md#wheel-movement) is 28 units by default.
- **Jacks:** headphone detect on GPIO `PA07` (3.5 mm) and `PA08` (4.4 mm). Either jack silences the buzzer unless you enable [Click With Headphones](internals.md#key-tone).
- **DAC mute:** the mute line lets go 90-100 ms after an unmute, and the volume comes back on the DAC's soft ramp ([CS43131 product page](https://www.cirrus.com/products/cs43131/)).
- **One radio module:** the RTL8733BS also holds Bluetooth's power line (`gpio_bt_dis_n`, `module_driver/rtl8733bs.sh`). If it fails, Wi-Fi and Bluetooth both go: stock shows **Bluetooth abnormal** and reboots at every start. It brings up two interfaces, `wlan0` and `wlan1`. For WPA3 it asks the supplicant to run SAE (`cfg80211_rtw_external_auth`), and it verifies protected management frames (BIP-CMAC and BIP-GMAC).
- **Battery reporting:** the `battery` supply (AXP2101) reports voltage and capacity. Its `energy_full_design` reads 4000, which doesn't match the 1850 mAh cell. [Battery History](internals.md#battery-history) uses the CW2015 gauge's cached voltage for the exported log.
- **USB:** the card is exported through the kernel's `f_mass_storage` in a configfs gadget. The stock kernel has no `hid-generic`, so USB keyboards and remotes are not seen.
- **Manuals:** the [X2000 programming manual](https://whycan.com/files/members/3946/X2000_PM_20200515.pdf) covers the SoC's registers.

### X2000 processors and memory

The [X2000 product brief](https://www.lumissil.com/assets/pdf/core/X2000_Product%20Brief.pdf) describes one 1.2 GHz XBurst2 with two hardware threads. Those are the two CPUs in the [Q2 device tree](https://github.com/DiamondBond/q2-kernel/blob/b684b8707f17dada0f5e5513bb9782cc1c27a421/stock/q2-v9.1S.dts#L37-L55). They share execution resources, so a second busy thread can compete with playback. The separate 240 MHz XBurst0 is designed for real-time control. Linux schedules apps on CPUs 0 and 1. Stock already uses the MCU for the [buzzer](internals.md#key-tone).

| Resource | What matters on the Q2 |
| --- | --- |
| CPU and memory clocks | The [stock clock readings](https://github.com/q2-nova/q2-os/blob/d5c45577a085db2c8a209a0393326fdf5cb2975d/docs/hardware.md#clock-tree-as-booted) put the CPU at 1.2 GHz and L2 at 600 MHz from APLL. DDR runs at 750 MHz from MPLL. |
| Caches | XBurst2 has 32 KiB each of L1 data and instruction cache. A 375 × 320 BGRA frame occupies 480,000 bytes, close to the nominal 512 KiB L2 capacity. Reading one buffer and writing another takes almost twice that space. |
| Stock executable format | V1.39’s `demo` is little-endian MIPS32r2, o32, hard float with 64-bit FPU registers and NaN-2008. Its interpreter is `/lib/ld-linux-mipsn8.so.1`. Check these with `readelf -h -A -l` before linking a card app. |
| SIMD | Both Linux CPUs report MIPS SIMD Architecture (MSA). A 128-bit vector holds four BGRA pixels. [Night Shift](internals.md#night-shift) checks Linux’s `AT_HWCAP` before entering its vector loop. The rest of the payload keeps its usual instruction set. |

Q2 Nova’s [hardware inventory](https://github.com/q2-nova/q2-os/blob/d5c45577a085db2c8a209a0393326fdf5cb2975d/docs/hardware.md#soc-and-cpu) separates device readings from SDK details, including the inferred L2 size. Its [X2000 benchmarks](https://github.com/q2-nova/q2-toolchain/blob/4dba00a0363009458956eda50271df0b405e8dc8/docs/x2000-msa.md#kernels) measure individual operations. A full repaint also pays for reads, writes, alignment, clipping and presentation. For a player comparison, measure frame times on the Q2 with the same artwork and theme.

### SD, SDIO and Bluetooth

The controller numbers in V1.39’s `module_driver/soc_msc.sh` match the [device tree aliases](https://github.com/DiamondBond/q2-kernel/blob/b684b8707f17dada0f5e5513bb9782cc1c27a421/stock/q2-v9.1S.dts#L25-L27). Linux assigns its own host and block device numbers.

- **MSC1** at `0x13460000` carries four-bit SDIO to the RTL8733BS. Stock marks the slot non-removable and sets `msc1_keep_power_in_suspend=y`, but [standby](internals.md#standby-limit) unloads `soc_msc` before suspend. Bluetooth uses UART0. The loader assigns PD01 to Wi-Fi and PD20 to Bluetooth. [Q2 Nova’s board measurements](https://github.com/q2-nova/q2-os/blob/d5c45577a085db2c8a209a0393326fdf5cb2975d/docs/hardware.md#wi-fi-and-bluetooth) show that SDIO needs the 1.8 V ALDO1 supply to respond. [Smart Wi-Fi](internals.md#smart-wi-fi) uses the stock network switch without controlling ALDO1 directly. With Wi-Fi and Bluetooth both off, Q2 Pod [unbinds MSC1 and lowers PD01](internals.md#wi-fi-chip-power).
- **MSC2** at `0x13490000` serves the removable card on PE00–PE05, powered via PA12. Its stock Linux block device is `mmcblk4`. The module allows a 200 MHz controller clock and lists no voltage-switch GPIO. The observed 50 MHz SD High Speed bus is the negotiated card mode.

### Wired audio and idle power

The [V1.39 sound card](https://github.com/DiamondBond/q2-kernel/blob/b684b8707f17dada0f5e5513bb9782cc1c27a421/stock/audio.md) routes I²S1 to four CS43131 DACs. The driver addresses the left pair at `0x31` and `0x30`, the right pair at `0x32` and `0x33`. The [X2000 audio DMA driver](https://github.com/DiamondBond/q2-kernel/blob/b684b8707f17dada0f5e5513bb9782cc1c27a421/module_driver/soc/x2000/aic/aic_dma.c#L29-L64) describes the PCM ring in bytes. At 44.1 kHz with two 32-bit containers, a 1,024-byte period holds 128 frames, about 2.9 ms. The ALSA `hw_params` file gives the active period and buffer sizes in frames.

Closing the PCM and switching off its clock are separate events. [Q2 Nova observed](https://github.com/q2-nova/q2-os/blob/d5c45577a085db2c8a209a0393326fdf5cb2975d/docs/stock-firmware.md#audio) the `gate_i2s1` enable count rise from 36 to 39 over three opens and closes with no samples written. In the [supplied AIC source](https://github.com/DiamondBond/q2-kernel/blob/b684b8707f17dada0f5e5513bb9782cc1c27a421/module_driver/soc/x2000/aic/aic.c#L300-L347), startup takes a direction clock and the gate. Shutdown releases only the direction clock. The V1.39 `soc_aic.ko` has the same imbalance. Pod [patches the module](internals.md#hciplayer-off-the-pcm) to release both clocks and keeps the stock kernel.

To check idle power, compare the same player before playback, after stopping and waiting past [Pod’s 31-second close](internals.md#hciplayer-off-the-pcm), and after several open/close cycles. Record the PCM state, the clock enable count in `clk_summary` where available and the measured power together. A positive count can keep a clock on. A rising count alone tells us neither the power cost nor the effect on continuous playback time.

### Flash layout

As `/proc/mtd` lists it: a second kernel and a smaller second rootfs sit beside the main pair.

| mtd | Name       | Size     | Use                                                         |
| --- | ---------- | -------- | ----------------------------------------------------------- |
| 0   | `uboot`    | 1 MB     | Bootloader                                                  |
| 1   | `kernel`   | 6 MB     | Kernel                                                      |
| 2   | `rootfs`   | 75 MB    | Root filesystem, squashfs, read-only (46.4 MB used)         |
| 3   | `kernel2`  | 6 MB     | Second kernel                                               |
| 4   | `rootfs2`  | 12 MB    | Second rootfs                                               |
| 5   | `userid`   | 128 KB   |                                                             |
| 6   | `ota`      | 128 KB   | Update state                                                |
| 7   | `userdata` | 24.75 MB | UBIFS `user_data`, mounted at `/mnt/data` (17.7 MB), `sync` |

## Build tolerances and warranty

From Shanling, in reply to owners' reports (Q2 Pod Discord, 2026-11-13):

- **A Centre button that wiggles or rattles is normal.** The wheel and the Centre button come from two different suppliers, and the tolerance lets the button move slightly. Shaken near the ear, nearly every unit rattles a little or more. Shanling does not treat it as a warranty fault.
- **A sticking wheel is a fault.** Amazon has seen a few cases, caused by the mounting tape under the button not being aligned. It is covered under warranty.

## Opening it

- [Replacing the battery](battery.md), with Shanling's tips and a step-by-step PDF.
- [Teardown photo](teardown.jpg).
- If a Q2 won't start, use Shanling's recovery package ([Restoring stock firmware](../README.md#restoring-stock-firmware)).

### Replacing the Centre button switch

Shanling specifies the [Alps SKSGACE010](https://tech.alpsalpine.com/e/products/detail/SKSGACE010/), a 3.0 × 2.7 × 1.4 mm surface-mount tactile switch. It sits in the middle of the black ring on the wheel side of the main board.

In [Shanling-Frankie's three-minute video](https://drive.google.com/file/d/1Q1HrkmH_PQDooViblYKXZExzCrFHySjE/view?usp=drive_link), the round button cap comes out with the board. The technician lifts off the cap (1:09), desolders the old switch (1:19) and positions the replacement (1:39) before soldering it in place.
