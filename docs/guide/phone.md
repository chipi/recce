# The iPhone app

The capture app takes photographs with the phone's position and, on an iPhone with LiDAR, depth.
It sends each one to your Studio as you take it.

It is not in the App Store. You build it from source on a Mac.

## Install it on your iPhone

You need a Mac with Xcode 16 or later and an iPhone with iOS 17 or later.

1. Open `apps/ios/Recce.xcodeproj` in Xcode.
2. In the project's signing settings, choose your own team.
3. Select your iPhone as the destination and press Run.

## Pair it with the Studio

The Studio must be reachable from the phone:

```sh
uv run recon studio --ui apps/studio/build --host 0.0.0.0
```

1. In the Studio, open **Pair a phone** and press **Start pairing**. The code works once and
   expires after five minutes.
2. On the phone, on the same Wi-Fi or with Tailscale on both devices, scan the QR code with the
   Camera app. Without a camera scan, type one of the addresses and the six-digit code in the app
   and press **Pair**.

**Paired phones** on the same page lists phones and removes them.

## Which address the phone uses

The app connects over HTTPS only and pins the Studio's key at pairing. With the certificate the
Studio makes for itself, an iPhone accepts it only on a home network or over Tailscale. A router's
or your own domain name, or a public IP address, cannot be paired.

The **Pair a phone** page lists the Studio's addresses under **Which address the phone uses**,
with **Use this one** on the recommended one and a reason beside each.

## A certificate of your own

To reach the Studio by a public name, give it a certificate that covers that name:

```sh
uv run recon studio --ui apps/studio/build --host 0.0.0.0 \
  --tls-cert fullchain.pem --tls-key privkey.pem --public-name studio.example.net
```

The key must be ECDSA P-256, and all three options go together. `--network-port` sets the HTTPS
port phones reach. This option is tested with a test authority only: it has not been tried with a
certificate from a public authority on a real domain and iPhone.

## Capture and results

- Pairing opens **Projects**. Open one or make one, then choose **Capture**.
- **Video** (the default) keeps frames as you move; **Photo** takes one still per tap.
- While you capture, the next gap of the live preview shows on screen. **End** closes the run after
  the last photograph is sent or queued.
- Photographs stay on the phone until the Studio confirms them, so a lost connection loses
  nothing.
- **Photographs** and **Video** in a project send files you already have, from the photo library
  or from Files, including a card reader.

## The results

A project's screen says how its newest pass went: how many photographs were placed, **Partial
result** or **Poor result**, whether photographs are newer than the pass, and a pass that is
running or failed, with the reason.

**View results** opens the finished pass: the mesh, the points or the splat, what the model does
not know and the photographs that were not placed. A cameras-only pass shows where the photographs
were taken and the points they share. The Studio must be started with `--ui`.

<!-- screenshot: iPhone, a project's screen with Results, a partial pass -->

## Start and stop passes from the phone

This is off until you allow it: in the Studio, open **Pair a phone** and switch on **Phones may
start and stop passes**. It then applies to every paired phone.

<!-- screenshot: Pair a phone page with a made-up address and the switch "Phones may start and stop passes" -->

On a project's screen, under **Results**:

| When | Buttons |
| --- | --- |
| Photographs and no pass, or photographs added since the last | **Make a first look** (cameras only; not for photographs with depth) and **Full pass** (the project's workflow) |
| A pass waits or runs | **Stop** |
| A pass is done | **+ Dense mesh**, **+ Splat**, **+ Points** or **Make the splat again**, as they apply |

Each button asks once and says what will run and on which node, and whether all of the pass is made
again. An offer that cannot be taken is greyed, with the reason under it. Earlier passes, settings
and the choice of nodes stay in the Studio. A pass started from the phone runs on the
computer [chosen for the project](render-nodes.md#pick-the-computer-yourself).

<!-- screenshot: iPhone, a project's screen with a pass running and Stop -->

## Before the next pass

After a full pass, the project's screen shows the same
[Before the next pass](quality-report.md#before-the-next-pass) list as the Studio, with a plan from
above. Open the plan to turn the rough surface with one finger and step through the items with
**Next**. From the list you can capture, add photographs and, where the switch above is on, start a
full pass. Without a finished pass the screen shows the preview's **Next capture** instead.

<!-- screenshot: iPhone, a project's screen with Before the next pass -->

## Mobile data

Photographs and videos go over Wi-Fi only. They wait on the phone otherwise, and the app says
**Waiting for Wi-Fi**, how many and how much. A phone's hotspot counts as mobile data. The rest
does not wait: lists, advice, results and starting a pass work over any network, and a large model
you open uses your data.

- **Send now over mobile data** lets what waits go: that send, or that capture. It does not change
  the setting.
- **Settings**, **Send photographs over mobile data** (off by default) sends over mobile data from
  then on.
- In Low Data Mode photographs wait even with the setting on. The app says **Waiting: Low Data Mode
  is on** and offers **Send now despite Low Data Mode**.
- When you start a capture that cannot send, the app asks once: **Send as I capture** or **Keep for
  Wi-Fi**. Until the photographs reach the Studio it builds no preview and shows no gaps.

## Try it without a Studio

On a phone that is not paired, **Try without a Studio** opens a demo with one sample model.
Capture works, and nothing is kept or sent.

## Limits

The app is checked in the iOS simulator. Several behaviours, among them connecting over Wi-Fi or
Tailscale with the pinned key, sending with the phone locked, keeping to Wi-Fi and reading a card,
are not yet verified on a real phone.
