import type { Picture } from './nextPass.ts';

/** Draws a thumbnail turned `turn` degrees clockwise, with the circle of `mark`, which is a share
    of the upright picture's width and height. */
export function drawUpright(canvas: HTMLCanvasElement, image: HTMLImageElement, turn: number, mark: Picture['mark']) {
  const sideways = turn % 180 !== 0;
  const { width, height } = uprightSize(image.naturalWidth, image.naturalHeight, turn);
  canvas.width = width;
  canvas.height = height;
  const g = canvas.getContext('2d')!;
  g.save();
  g.translate(width / 2, height / 2);
  g.rotate((turn * Math.PI) / 180);
  g.drawImage(image, -(sideways ? height : width) / 2, -(sideways ? width : height) / 2);
  g.restore();
  if (!mark) return;
  const r = Math.min(width, height) * 0.15;
  for (const [colour, wide] of [['rgba(0, 0, 0, .6)', r * 0.2], [getComputedStyle(canvas).getPropertyValue('--plan-weak') || '#ffb000', r * 0.1]] as const) {
    g.beginPath();
    g.arc(mark.x * width, mark.y * height, r, 0, Math.PI * 2);
    g.strokeStyle = colour;
    g.lineWidth = wide;
    g.stroke();
  }
}

export const uprightSize = (width: number, height: number, turn: number) =>
  turn % 180 ? { width: height, height: width } : { width, height };
