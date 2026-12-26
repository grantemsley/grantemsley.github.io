# jl_usb_key.py - put the Jieli AC6323A in the Yiser-J6 ring into its ROM USB
# download mode (UBOOT) by sending the Jieli USB_KEY on D+/D-.
#
# MicroPython. Written for the RP2040 Pico clone; runs on an ESP32-C3 too
# (change the PIN_ numbers). Worked on the ring with its own battery and power button.
#
# How the key works (kagaimiq, https://kagaimiq.github.io/jielie/isp/usb/usb-key.html):
#   - At power-up the ROM watches D+/D- for the 16-bit key 0x16EF, MSB first,
#     D+ = clock, D- = data, latched on the rising edge of D+. About 50 kHz,
#     nothing strict (the ROM receives it in software).
#   - It answers by pulling BOTH lines low for 1-2 ms (the ACK), then starts
#     its USB stack: pulls D+ up (1.5k, full-speed attach) and calibrates its
#     clock from the host's 1 ms SOFs.
#   - The ACK can only be seen with strong pull-ups (< 4.7k): the chip and the
#     PC both have 15k pull-downs on the lines.
#
# Topology: the PC stays connected on the same lines the whole time (the
# validated Tom-Rfid/jieli-usbkey-unbrick setup). The Pico only ever pulls a
# line LOW or lets go (open drain); the pull-ups supply the highs, and they are
# switched off as soon as the key is done so the PC sees a clean bus.
#
# Wiring (Pico clone; it has headers only on physical pins 10-32).
# Diagram: wiring.png in the blog post.
#   GP14 (pin 19) --[100R]--+-- ring pad 12 (D+) -- cut USB cable GREEN
#   GP15 (pin 20) --[1k]----+
#   GP16 (pin 21) --[100R]--+-- ring pad 11 (D-) -- cut USB cable WHITE
#   GP17 (pin 22) --[1k]----+
#   GND  (pin 18) ----------+-- ring GND --------- cut USB cable BLACK
#   cut USB cable RED (5 V): not connected. The ring runs on its battery.
# The 100R can be anything 47-330R; the 1k anything 1k-2.2k (1k is best).
# Keep the Pico powered whenever it is wired to the ring.
#
# Use: ring switched OFF, cut cable plugged into the PC (a USB 2.0 hub with
# nothing else on it is best), run this, switch the ring ON when told. The ring's
# switch is software only: if that never ACKs, break the battery plus lead and
# reconnect it when told, so the chip gets a real power-up.

from machine import Pin
import time

# ---- settings ---------------------------------------------------------------
PIN_DP = 14          # line to D+ (through 100R)
PIN_PU_DP = 15       # top of the D+ pull-up resistor
PIN_DM = 16          # line to D- (through 100R)
PIN_PU_DM = 17       # top of the D- pull-up resistor
CLOCK_ON_DP = True   # True: D+ clock, D- data (kagaimiq, 3 field reports).
                     # False swaps them; try it only if True never ACKs.
KEY = 0x16EF
HALF_US = 10         # half a clock period; real rate ends up ~20-40 kHz.
                     # Try 25 if nothing works.
GAP_US = 300         # listen time between key packets
ACK_MIN_US = 100     # both lines low this long = ACK (the real one is 1-2 ms)
ATTACH_EVERY = 8     # check for the chip's USB attach every N packets
KEY_SECONDS = 30     # give up after this long
HOST_ATTACHED = True # the PC is on the lines; needed for the attach check
MONITOR_SECONDS = 5  # watch the lines this long after letting go
# -----------------------------------------------------------------------------


class OpenDrain:
    """A pin that only pulls low or lets go. value(1) = released."""

    def __init__(self, num):
        self.num = num
        try:
            self.pin = Pin(num, Pin.OPEN_DRAIN, value=1, pull=None)
            self.native = True
        except (AttributeError, ValueError, TypeError):
            self.pin = Pin(num, Pin.IN, pull=None)
            self.native = False
        self.read = self.pin.value
        self.drive = self.pin.value if self.native else self._emulated

    def _emulated(self, v):
        if v:
            self.pin.init(Pin.IN, pull=None)
        else:
            self.pin.init(Pin.OUT, value=0)

    def release(self):
        self.drive(1)


dp = OpenDrain(PIN_DP)
dm = OpenDrain(PIN_DM)
pu_dp = Pin(PIN_PU_DP, Pin.IN, pull=None)
pu_dm = Pin(PIN_PU_DM, Pin.IN, pull=None)
try:
    led = Pin("LED", Pin.OUT, value=0)
except (TypeError, ValueError):
    led = Pin(25, Pin.OUT, value=0)


def pullups(on):
    if on:
        pu_dp.init(Pin.OUT, value=1)
        pu_dm.init(Pin.OUT, value=1)
    else:
        pu_dp.init(Pin.IN, pull=None)
        pu_dm.init(Pin.IN, pull=None)


def let_go():
    dp.release()
    dm.release()
    pullups(False)
    # Plain inputs from here on: nothing of ours loads the bus.
    dp.pin.init(Pin.IN, pull=None)
    dm.pin.init(Pin.IN, pull=None)


def send_packet(clk, dat, bits, half):
    sleep_us = time.sleep_us
    for b in bits:
        clk(0)
        dat(b)
        sleep_us(half)
        clk(1)          # rising edge: the chip latches the data line
        sleep_us(half)
    dat(1)


def listen_gap(rd_dp, rd_dm, gap_us, ack_min_us):
    """Both lines released, pull-ups on. Returns (saw_high, saw_ack, all_low)."""
    ticks_us = time.ticks_us
    diff = time.ticks_diff
    t0 = ticks_us()
    low_since = None
    saw_high = False
    all_low = True
    while True:
        now = ticks_us()
        if diff(now, t0) >= gap_us:
            return saw_high, False, all_low
        a = rd_dp()
        b = rd_dm()
        if a or b:
            all_low = False
            low_since = None
            if a and b:
                saw_high = True
        elif low_since is None:
            low_since = now
        elif diff(now, low_since) >= ack_min_us:
            return saw_high, True, False


def chip_attached(rd_dp, rd_dm):
    """With our pull-ups off and the PC's 15k pull-downs on both lines,
    D+ high and D- low means the chip has pulled D+ up: its ROM USB stack
    is running, so the ACK happened even if we missed it."""
    pullups(False)
    time.sleep_us(30)
    a = rd_dp()
    b = rd_dm()
    pullups(True)
    return bool(a) and not b


def monitor(rd_dp, rd_dm, seconds):
    print("Watching the lines for %d s (D+ high = chip attached):" % seconds)
    t0 = time.ticks_ms()
    last = None
    shown = 0
    while time.ticks_diff(time.ticks_ms(), t0) < seconds * 1000:
        state = (rd_dp(), rd_dm())
        if state != last:
            if shown < 20:
                print("  %5d ms  D+=%d D-=%d"
                      % (time.ticks_diff(time.ticks_ms(), t0), state[0], state[1]))
            shown += 1
            last = state
        time.sleep_us(200)
    if shown > 20:
        print("  ... %d changes in all (busy bus = the PC is talking to it)" % shown)


def main():
    if CLOCK_ON_DP:
        clk, dat = dp.drive, dm.drive
    else:
        clk, dat = dm.drive, dp.drive
    rd_dp, rd_dm = dp.read, dm.read
    bits = [(KEY >> i) & 1 for i in range(15, -1, -1)]

    print("Jieli USB_KEY 0x%04X, clock on %s, open drain %s"
          % (KEY, "D+" if CLOCK_ON_DP else "D-",
             "native" if dp.native else "emulated"))

    pullups(True)
    time.sleep_ms(5)
    a, b = rd_dp(), rd_dm()
    print("Lines with pull-ups on, ring off: D+=%d D-=%d" % (a, b))
    if not (a and b):
        print("  (low here usually means the switched-off ring is loading the"
              " lines; that is fine. If it stays low after the ring is on,"
              " check the wiring.)")

    print(">>> Switch the ring ON now (%d s) <<<" % KEY_SECONDS)
    t0 = time.ticks_ms()
    packets = 0
    armed = False      # seen both lines high: the ring is powered
    held_low = 0
    result = "timeout"
    while time.ticks_diff(time.ticks_ms(), t0) < KEY_SECONDS * 1000:
        send_packet(clk, dat, bits, HALF_US)
        packets += 1
        saw_high, saw_ack, all_low = listen_gap(rd_dp, rd_dm, GAP_US, ACK_MIN_US)
        if saw_high:
            armed = True
        if saw_ack and armed:
            result = "ack"
            break
        if all_low:
            held_low += 1
        if HOST_ATTACHED and packets % ATTACH_EVERY == 0 and chip_attached(rd_dp, rd_dm):
            result = "attach"
            break
        if packets % 64 == 0:
            led.toggle()
    elapsed = time.ticks_diff(time.ticks_ms(), t0)
    let_go()

    if result == "ack":
        led.value(1)
        print("ACK after %d packets (%d ms). Lines released." % (packets, elapsed))
    elif result == "attach":
        led.value(1)
        print("Chip attached to USB after %d packets (%d ms); ACK not seen but"
              " it took the key. Lines released." % (packets, elapsed))
    else:
        print("No ACK in %d s (%d packets; lines held low in %d gaps, armed=%s)."
              % (KEY_SECONDS, packets, held_low, armed))
        print("Try: switch on sooner or later; HALF_US = 25; CLOCK_ON_DP = False.")
        for _ in range(20):
            led.toggle()
            time.sleep_ms(100)
        led.value(0)

    monitor(rd_dp, rd_dm, MONITOR_SECONDS)
    if result != "timeout":
        print("On the PC: look for a new USB disk with UBOOT in its name"
              " (Jieli VID 4C4A). Don't format it.")


if __name__ == "__main__":
    main()
