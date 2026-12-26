"""How alike two pictures are, over the pixels of a mask."""

from __future__ import annotations

import cv2
import numpy as np

# PSNR of pictures that are the same is infinite; this stands for it, so that medians work.
PSNR_CAP_DB = 100.0
SSIM_WINDOW, SSIM_SIGMA = 11, 1.5
_C1, _C2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
# Fewer whole windows than this and SSIM says nothing of the picture.
MIN_PIXELS = 100


def psnr(a: np.ndarray, b: np.ndarray, mask: np.ndarray) -> float | None:
    """Peak 255, over the masked pixels of all channels."""
    if mask.sum() < MIN_PIXELS:
        return None
    mse = float(np.mean((a[mask].astype(float) - b[mask].astype(float)) ** 2))
    return PSNR_CAP_DB if mse == 0 else min(PSNR_CAP_DB, float(10 * np.log10(255**2 / mse)))


def luma(rgb: np.ndarray) -> np.ndarray:
    return rgb.astype(float) @ np.array([0.299, 0.587, 0.114])


def _blur(x: np.ndarray) -> np.ndarray:
    return cv2.GaussianBlur(
        x, (SSIM_WINDOW, SSIM_WINDOW), SSIM_SIGMA, borderType=cv2.BORDER_REFLECT
    )


def ssim(a: np.ndarray, b: np.ndarray, mask: np.ndarray) -> float | None:
    """The mean of the Gaussian-window SSIM map (Wang et al. 2004) of the luminance, over the
    pixels whose whole window lies inside the mask and the picture."""
    kernel = np.ones((SSIM_WINDOW, SSIM_WINDOW), np.uint8)
    whole = cv2.erode(
        mask.astype(np.uint8), kernel, borderType=cv2.BORDER_CONSTANT, borderValue=0
    ).astype(bool)
    if whole.sum() < MIN_PIXELS:
        return None
    x, y = luma(a), luma(b)
    mx, my = _blur(x), _blur(y)
    vx = _blur(x * x) - mx * mx
    vy = _blur(y * y) - my * my
    cov = _blur(x * y) - mx * my
    value = ((2 * mx * my + _C1) * (2 * cov + _C2)) / ((mx**2 + my**2 + _C1) * (vx + vy + _C2))
    return float(value[whole].mean())


def fit_gain_offset(
    render: np.ndarray, photo: np.ndarray, mask: np.ndarray
) -> tuple[np.ndarray, list[float], list[float]]:
    """The render after the gain and offset per channel that bring it nearest the photograph
    (least squares over the masked pixels), with those gains and offsets."""
    out = np.zeros_like(render)
    gains, offsets = [], []
    for channel in range(3):
        x = render[..., channel][mask].astype(float)
        y = photo[..., channel][mask].astype(float)
        spread = float(x.var()) if x.size else 0.0
        gain = float(np.mean((x - x.mean()) * (y - y.mean())) / spread) if spread > 0 else 1.0
        offset = float(y.mean() - gain * x.mean()) if x.size else 0.0
        fitted = gain * render[..., channel].astype(float) + offset
        out[..., channel] = np.clip(np.rint(fitted), 0, 255)
        gains.append(round(gain, 4))
        offsets.append(round(offset, 2))
    return out, gains, offsets
