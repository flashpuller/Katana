/**
 * The letters of the block logo, as in the terminal (agent/katana/tui/app.py, LOGO_GLYPHS): four rows each,
 * row 0 holds the ascenders, "░" is the dark fill inside a letter.
 */
export const LOGO_GLYPHS: Record<string, string[]> = {
  k: ['▄   ', '█ ▄▀', '█▀▄ ', '▀  ▀'],
  a: ['    ', '▀▀▀█', '█▀▀█', '▀▀▀▀'],
  t: [' ▄  ', '▀█▀▀', ' █  ', ' ▀▀▀'],
  n: ['    ', '█▀▀█', '█░░█', '▀  ▀'],
};
