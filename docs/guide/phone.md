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
- The next gap to fill shows on screen. **End** closes the run after the last photograph is sent
  or queued.
- Photographs stay on the phone until the Studio confirms them, so a lost connection loses
  nothing.
- **Photographs** and **Video** in a project send files you already have, from the photo library
  or from Files, including a card reader.
- **Results** shows a finished full pass. It needs the Studio started with `--ui`.

## Mobile data

Photographs and videos go over Wi-Fi only. They wait on the phone otherwise, and the app says how
many and how much. A phone's hotspot counts as mobile data. Small things do not wait: lists,
advice and starting a pass work over any network.

- **Send now over mobile data** sends what waits, and only that.
- **Settings**, **Send photographs over mobile data** sends over mobile data from then on.
- In Low Data Mode photographs wait either way, until you send them now.
- When you start a capture with only mobile data, the app asks once. Without the photographs the
  Studio builds no preview, and shows no gaps.

## Try it without a Studio

On a phone that is not paired, **Try without a Studio** opens a demo with one sample model.
Capture works, and nothing is kept or sent.

## Limits

The app is checked in the iOS simulator. Several behaviours, among them connecting over Wi-Fi or
Tailscale with the pinned key, sending with the phone locked, keeping to Wi-Fi and reading a card,
are not yet verified on a real phone.
