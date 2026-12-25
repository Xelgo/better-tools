/** At a scale of 200 % a common screen has fewer points than the usual smallest window needs. */
export function windowSize(screen: { width: number; height: number }) {
  // On Linux the frame and the title bar are added to the size of the window.
  const frame = 40;
  const width = Math.min(1480, screen.width - frame);
  const height = Math.min(940, screen.height - frame);
  return { width, height, minWidth: Math.min(850, width), minHeight: Math.min(520, height) };
}
