/** On a phone the tab bar scrolls sideways: slide it so the chosen tab is fully visible. Only the bar scrolls,
 * never the page (scrollIntoView would also jump the page to the bar). The bar must be the button's offsetParent
 * (`.tabs` is position: relative). */
export function keepTabInView(bar: HTMLElement, button: HTMLElement): void {
  if (bar.scrollWidth <= bar.clientWidth) return;
  const left = button.offsetLeft;
  const right = left + button.offsetWidth;
  const margin = 8;
  if (left - margin < bar.scrollLeft) {
    bar.scrollTo({ left: Math.max(0, left - margin), behavior: "smooth" });
  } else if (right + margin > bar.scrollLeft + bar.clientWidth) {
    bar.scrollTo({ left: right + margin - bar.clientWidth, behavior: "smooth" });
  }
}
