---
title: ARA Robotics quadcopter
when: 2026 – now
role: Co-Project Manager, QMIND × ARA Robotics
order: 20
featured: true
summary: I co-lead a four-person QMIND team building an autonomous quadcopter for ARA Robotics, from our own flight controller to onboard vision that steers around obstacles using a single camera.
image: DepthAnything-Drone.jpg
image_alt: Our quadcopter on a table beside the depth map Depth Anything V2 predicts from the same photo
image_caption: Our drone, and the depth Depth Anything V2 predicts from that one photo. Red is close, blue is far.
og_center: [0.5, 0.5]
---
<div class="toc">
<p>On this page</p>
<ol>
<li><a href="#the-team">The team</a></li>
<li><a href="#what-were-building">What we're building</a></li>
<li><a href="#the-drone">The drone</a></li>
<li><a href="#the-flight-controller">The flight controller</a></li>
<li><a href="#seeing-with-one-camera">Seeing with one camera</a></li>
<li><a href="#running-it-onboard">Running it onboard</a></li>
<li><a href="#avoiding-obstacles">Avoiding obstacles</a></li>
<li><a href="#where-its-at">Where it's at</a></li>
</ol>
</div>

### The team

QMIND is the student AI organization at Queen's. This year our team of four works with ARA Robotics on autonomous drone intelligence. We meet every week for a three-hour build session, with shorter check-ins as needed.

As co-project manager I wrote the interview questions and scoring rubric, hired the team, scoped the goals with ARA, and keep the project moving week to week. I'm also building the obstacle avoidance system myself.

### What we're building

We broke the possibilities into three levels:

- **Control.** A neural network that keeps the drone stable in normal flight and in emergencies like losing a motor, or that recovers from any starting orientation.
- **Vision.** Retracing a flown path using only the camera, no GPS, or building a 3D map of the surroundings from images alone.
- **Inference.** Running vision models on the drone's own NVIDIA Jetson for real-time control.

This year we're focused on mapping and obstacle avoidance, with everything running on the drone itself.

### The drone

A 3D-printed F450-style quadcopter: four arms with a motor and a 30 A electronic speed controller each, a 4500 mAh LiPo battery, and a buck converter that steps the battery voltage down for the electronics. The flight electronics sit in the centre of the frame.

[[pair: Quadcopter-Studio.jpg | The assembled quadcopter. || Quadcopter-Frame-Above.jpeg | From above, with the flight electronics in the centre of the frame.]]

### The flight controller

Instead of buying a flight controller, we're designing our own.

- **Hardware.** A flight controller PCB in KiCad, with an ESP32, an MPU-6050 IMU, and a link to the NVIDIA Jetson for machine learning.
- **Firmware.** An Arduino flight controller sketch, with the open-source ESP-Drone firmware as a reference.
- **Testing.** A four-motor Bluetooth bench test, so the motors run on the bench before anything leaves the ground.
- **Records.** A bill of materials, a supplier list and dated engineering logbooks, so anyone on the team can pick up where someone else left off.

[[pair: DroneProject.jpeg | The first flight controller build on the bench. || Drone-BuckConverter.jpg | A buck converter powering the electronics from the battery.]]

### Seeing with one camera

A drone with one camera has no idea how far away anything is. Lidar and stereo cameras solve that, but they add weight, cost and power. Depth Anything V2 is a neural network that predicts depth from a single image, like the depth map at the top of this page. We use its *metric* checkpoint, so depth comes out in metres, not just "nearer" and "further".

I set up Depth Anything V2 in PyTorch with the small (ViT-S) model and wrote step-by-step setup guides for Mac and Windows, so the rest of the team could reproduce it. I also built a live webcam test that shows the camera feed next to the predicted depth, to get a feel for where the model is confident and where it isn't.

### Running it onboard

Streaming video to a laptop and sending commands back adds latency, and latency is speed. The drone can only fly as fast as it can stop within the distance it can see. Stopping distance is roughly *v·t + v²/2a*, where *t* includes every millisecond of inference. Running the model on the drone's NVIDIA Jetson keeps *t* small and takes the radio link out of the loop.

The plan is to benchmark each model size and input resolution with TensorRT, recording frame rate, latency and memory, and pick the biggest model that still keeps up.

### Avoiding obstacles

1. Every depth pixel becomes a 3D point, first in the camera's frame, then the drone's body frame, then the world frame using the pose from the flight controller.
2. Obstacles go into a local map that remembers them after they leave the camera's view.
3. A path checker only looks at the volume the drone is about to sweep through, so it doesn't swerve for things that aren't in the way.
4. If the path is blocked, the planner picks the smallest change of direction that's clear. It never flies into space it hasn't seen, and if nothing is clear it brakes and hovers.
5. Commands go to the flight controller as velocity setpoints over MAVLink.

The priorities, in order: never collide, always have a safe fallback, avoid unnecessary detours, and keep making progress toward the goal.

### Where it's at

The avoidance code is written in Python. The camera model, the configuration system, the coordinate frames and the depth-to-3D projection are built and covered by 51 pytest tests. Every threshold lives in one config file that rejects missing or misspelled keys, so a typo fails on the ground instead of in the air. Until the flight camera is calibrated against tape-measured distances, the system deliberately treats obstacles as closer than the network says.

Next up are the local map, the path checker, the planner, a speed governor that caps speed from the clear distance and the measured latency, and an independent safety supervisor that can override everything with brake-and-hover.
