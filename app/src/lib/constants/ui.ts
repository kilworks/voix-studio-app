/**
 * UI layout constants for safe area padding
 */

const isWindows = typeof navigator !== 'undefined' && navigator.userAgent.includes('Windows');

/**
 * Top safe area padding - height of the drag region bar
 * On macOS this accounts for the overlay titlebar (48px).
 * On Windows the native title bar is outside the webview: only the gap the panel has on its other sides.
 */
export const TOP_SAFE_AREA_PADDING = isWindows ? 'pt-3' : 'pt-12';

/** The menu goes up to the edge of the window, over that padding */
export const TOP_SAFE_AREA_BLEED = isWindows ? '-mt-3' : '-mt-12';
