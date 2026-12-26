---
title: Turning a TikTok Ring into a Real Media Remote
category: Hardware
---

I've got a Yiser-J6. It's a tiny Bluetooth remote you wear on your finger, made for scrolling TikTok without touching your phone. I don't use TikTok. What I wanted was a music and podcast remote for biking, either on my finger or clipped to the handlebars.

It cost me just over C$4 on AliExpress, and at that price I didn't look too closely at how it worked. Out of the box, the main buttons did seemingly random things on my phone. If I held one down for a bit I'd get actual media controls, but having to hold every button isn't great when you're riding a bike.

Before, I would have just said 'oh well', and either tossed it or given it to my kid to play with. It just wouldn't have been worth the effort to try to do anything with it. But today, a lot of that effort can be automated. So I opened up Claude Code and asked:

> I've got a yiser-j6 bluetooth finger ring. I don't use tiktok. Its main buttons do seemingly random things on my phone. Seems like I can hold them for media controls. Any chance we can reprogram this thing to be more useful?

That was 11:10 in the morning on December 24. By 5:00 the next afternoon, every button on it did what I wanted, running a patched version of its own firmware. I was at a Christmas party for most of that - the actual work took maybe 4 or 5 hours. A year ago I wouldn't have believed that was possible. Today it's a piece of cake.

{% include image.html url="tiktok-ring-media-remote/ring.jpg" description="The Yiser-J6" %}

## What it does stock

{% include image.html url="tiktok-ring-media-remote/manual-buttons.jpg" description="The manual, such as it is" %}

The random behaviour turned out to be the ring pretending to be a touchscreen. A short press of an arrow sends a fake swipe, and the center button sends a fake tap in the middle of the screen. That's fine in TikTok. In anything else it swipes and taps whatever happens to be there.

Initially Claude didn't think much could be done. Its first response said:

> You can't reprogram the ring itself, but you can intercept what it sends and remap it on the receiving end. How easy that is depends on the phone.

and

> **Reflashing the ring's firmware: not realistic.** A developer on XDA pulled the HID descriptor from a near-identical ring. Its chip had no external EEPROM, the markings didn't identify it, and the USB data lines were tied together for charging only. Their advice was "get a different device."

Then it suggested some apps that might be able to remap things, most of them relying on root access or wireless ADB. Even if they worked, they'd likely be unreliable at best. I could have stopped there, but since it's of no use to me in this state, I figured I may as well crack it open and see what's inside.

## Opening it up

<div class="gallery">
{% include image.html url="tiktok-ring-media-remote/board-front-penny.jpg" description="The whole thing next to a penny" %}
{% include image.html url="tiktok-ring-media-remote/board-back-penny.jpg" description="The battery and USB-C port on the back" %}
</div>

The case pops open easily with just fingernails, and didn't break any clips. The board inside is tiny, with the back being pretty much all battery and everything else on the front. The manual claims a 40mAh battery, but the one in mine is labelled 30mAh.

From these photos alone Claude learnt a few things and revised its assessment:

* It recognized the JL logo as Jieli, and knew that company publishes data sheets and SDKs for their chips.
* Between the 24MHz crystal, and it being a BT HID keyboard device, it's probably the Jieli AC63 family.
* The USB-C port doesn't have data lines. Ports with only 6 pins are charging only. The chip itself has USB though.

That was enough to know it was worth proceeding. I needed my loupes *plus* a magnifying glass to read the marking on the chip, which is BP3F034-23A4. That's a Jieli AC6323A, a cheap Bluetooth chip with 4 Mbit of flash. But to do anything useful with it, I needed to connect to the data lines somehow. Luckily there are some round test pads on the button side.

{% include image.html url="tiktok-ring-media-remote/board-marked.jpg" description="The test pads, numbered by the chip pin they connect to" %}

* **12** is USB D+
* **11** is USB D-
* **5** is ground
* **1** is the battery and **2** is the 5V input. Leave those alone.

I got one of those wrong at first. My meter probe made a bad connection on an oxidized solder joint, so pad 5 didn't look like ground, and we spent a while trying to work out where ground could possibly be. After some more measurements and double checking I didn't make any mistakes metering the other pads, I was ready to solder some leads on. That's 32ga wire and it still looks huge. Sure am glad I didn't have to try to solder on to the microcontroller's legs directly!

{% include image.html url="tiktok-ring-media-remote/board-wired.jpg" description="Wires soldered on" %}

## Getting in

Jieli chips have a USB download mode built in, but you have to send the chip a special signal on the USB lines right as it powers up. You can buy a dongle that does that. They cost more than the ring did.

It's only a 16 bit code though, and other people have already worked it out, so a Raspberry Pi Pico clone, four resistors and a cut up USB cable did the job instead. Claude wrote the MicroPython script for it and drew me a wiring diagram.

<div class="gallery">
{% include image.html url="tiktok-ring-media-remote/wiring.png" description="The wiring. The USB cable's red wire isn't connected to anything - the ring runs off its own battery." %}
{% include image.html url="tiktok-ring-media-remote/rig.jpg" description="What it looked like in reality" %}
</div>

With the ring off, start the script, then turn the ring on. It worked on the first real try, and the ring showed up on the PC as a USB disk called `BD19 UBOOT1.00`. Don't format it.

From there, [jl-uboot-tool](https://github.com/kagaimiq/jl-uboot-tool) can read and write the flash. The first thing we did was read the whole chip twice and make sure both copies matched, so there was a backup of the original firmware.

## Reverse engineering the firmware

The original plan was to write new firmware using Jieli's SDK, which meant I'd have to trace which chip pin every button was connected to. Before doing that, I asked Claude to try reverse engineering the existing firmware. I figured it might turn up something interesting we wouldn't find just by probing.

It loaded the dump into Ghidra with a community made module for this processor, and about 7 minutes later it had the button code figured out and a patch ready to try. I did not expect that. I thought maybe it would be able to extract the pin to button mapping, see if any other pins were used, and then we'd be writing our own firmware.

It turns out the ring already had everything I needed. Every button action is just an entry in a table: a list of steps like "touch here", "move there", "let go" or "send play/pause". The short presses had touch steps and the long presses had media keys. So there was no need to write new firmware at all, just copy the media keys over to the short presses. The first patch was 116 bytes.

It also found a few things I'd never have figured out from the outside:

* Button 1 works as a camera shutter by sending volume down, then volume up the next time you press it. That explained why my volume kept moving one step and back.
* Button 2 is a fake tap near the bottom of the screen, where the shutter button usually is. If you hold it and press the arrows, you can move where it taps.
* It turns itself off after an hour without a button press.
* Play/pause was slow because it waits a third of a second to see if you're double tapping, which likes a video on TikTok.

Before writing anything important, we tested writing to a blank part of the flash and reading it back. Then it wrote the patch and read the entire chip again to make sure it matched. Less than an hour after we first read the chip, I had short presses that worked.

## Making it better

Once we proved it worked, I got pickier about what each button should do. I wanted the play/pause delay gone, rewind and fast forward for podcasts, and no fake touches left anywhere. Those fake touches mess with apps in weird and unexpected ways.

The delay was a single number in the code. Rewind was harder, because a Bluetooth remote tells the phone up front which keys it has, and rewind wasn't on the list. Claude swapped out a few keys the ring never used for the ones I wanted.

I'd also noticed that my on screen keyboard hid itself whenever the ring was connected, because the ring claims to be a full keyboard. That got patched out too.

It didn't all work the first time. I wanted button 2 to open the voice assistant, and the first version popped up a box asking if I wanted to use Bixby or Google, and then did nothing whichever one I picked. Claude went and read the Android source code, and it turns out there are two different assistant keys. The one we'd used (0xCF, named 'Voice Command') opens a web search with nothing to search for. The other (0x1CB, 'AL Context-aware desktop assistant') opens your default assistant, which for me is Home Assistant.

One of the flashing attempts also failed when the USB connection dropped, but that was before it had written anything. We tried again and it was fine. Most likely something loose or picking up interference from the extremely janky wiring situation.

Here's where it ended up:

| Button | Press | Hold |
|---|---|---|
| Center | Play/pause | Play/pause |
| Up / Down | Volume | Volume, repeating |
| Left / Right | Back / forward (rewind/fast forward in podcast and audiobook apps) | Rewind x3 / fast forward x3 |
| 1 | Camera shutter | Power off |
| 2 | Voice assistant | Answer a call |

{% include image.html url="tiktok-ring-media-remote/ring-on-finger.jpg" description="Back together and on my finger" %}

## Who did what

I did the parts that need hands: reading the chip, probing, soldering, pressing buttons and complaining about how they worked. Claude did the research, the Pico script, the reverse engineering and the patches. I made the decisions about what the buttons should do and when it was OK to write to the chip.

A lot of the credit belongs to the people who worked out these chips in the first place. [kagaimiq](https://github.com/kagaimiq) wrote the flashing tool, the unpacker, the Ghidra module and most of the documentation this depended on, and [Tom-Rfid's jieli-usbkey-unbrick](https://github.com/Tom-Rfid/jieli-usbkey-unbrick) showed that a Pico could stand in for the dongle.

## If you want to try it

[This is the listing I bought mine from](https://www.aliexpress.com/item/1005012392939765.html). It's listed for a lot more than I paid at the moment, but it shows up in bundle and coin deals.

There are lots of rings that look just like this one, and even one with the same case might not have the same board inside. Mine says `Yiser-J6-V1` and 2023-05-30 on the back of the board. Check yours before you plan on any of this working.

* [jl_usb_key.py](/files/tiktok-ring-media-remote/jl_usb_key.py) - the MicroPython script for the Pico
* [patch_media_keys.py](/files/tiktok-ring-media-remote/patch_media_keys.py) - makes the patched image from your own backup

I'm not posting the firmware itself, since it isn't mine to share. The patch script needs a dump of your ring and the chip key that jl-uboot-tool shows you, and it stops if it doesn't find the exact firmware it expects. Make a backup, make a second one, and compare them before you write anything. You can brick it.

If I do another one, I'll get some pogo pins and 3D print a little jig, so I don't have to solder anything to a board that small.
