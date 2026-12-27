---
title: Stadium Sync
when: 2026 – 2027
role: Capstone, ELEC 490/498, with DA-Integrated and the Ottawa Senators
order: 10
featured: true
summary: A lanyard-worn puck that lights up, buzzes and listens. Hundreds of them organize themselves into one crowd-wide light show without any equipment in the venue.
image: StadiumSync-PCB-3D.png
image_alt: 3D render of the Stadium Sync puck circuit board with its microcontroller, USB-C port and test points
image_caption: The puck's circuit board, rendered from our KiCad design.
og_center: [0.5, 0.45]
gallery:
  - image: StadiumSync-PCB-Top.png
    caption: Top of the board. The nRF54L SoC sits in the middle, with USB-C on the right and the LED connector on the left.
---
### The idea

The light-up wristbands you see at concerts and games are centrally controlled. Infrared transmitters in the venue send one-way commands, and the bands know nothing about each other or where they are. Anything that looks coordinated only works because the building has the gear to drive it.

Stadium Sync turns that around. Each puck has LEDs, a haptic motor, a microphone, an IMU and a Bluetooth Low Energy radio. The pucks find their neighbours, measure the distance to them with Bluetooth Channel Sounding, and decide what to do from what's around them: how crowded it is, how loud the crowd is, and triggers passed from puck to puck. Before a game they react to how many people are nearby. In the arena they react to crowd noise and big moments with synchronized light shows.

### Targets

- A triggered effect starting within **50 ms** across a 15–20 puck testbed
- A trigger reaching a simulated crowd of **20,000** in under 5 seconds
- At least **4 hours** per charge
- Distance between pucks accurate to about **50 cm**

### The hardware

A custom board around a Nordic nRF54L-series system-on-chip, with USB-C charging, buck-boost 3.3 V and 5 V rails for the LED strip, a PDM MEMS microphone, an LSM6DS3TR-C IMU and a haptic motor. JLCPCB assembles the boards and the case is 3D printed in PLA. I worked on the multi-sheet KiCad schematic (power, antenna and MCU sheets) and the layout, then ran ERC and DRC and produced the Gerbers, pick-and-place files and the JLCPCB quote.

### My part of the build

Each of the four of us leads milestones. Mine are:

- **Proximity sensing.** Neighbour discovery with BLE beacons, and puck-to-puck distance with Channel Sounding.
- **In-game mode.** Every puck reacting to crowd-noise cues, with the full firmware integrated across the testbed.

The firmware runs on Zephyr through the nRF Connect SDK. We picked it because Nordic's Bluetooth controller is the one that supports Channel Sounding on the nRF54L.

### Testing

Testing happens in levels. First, component checks on five first-revision boards. Then two pucks have to sync a light show ten cycles in a row without an error. Then comes the full 15–20 puck testbed, alongside a crowd-scale simulator calibrated against RF measurements from the real boards.
