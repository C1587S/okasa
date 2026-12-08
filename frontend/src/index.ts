import { boot, render } from "./mount";

export { VERSION, PAYLOAD_VERSION, mount, render, boot } from "./mount";
export type { MountOptions, ViewerHandle } from "./mount";

export default { render };

// Standalone HTML: mount when the page carries a viewer element and a payload.
if (typeof document !== "undefined") {
  const run = () => {
    try {
      boot();
    } catch (e) {
      console.error("okasa viewer failed to start", e);
    }
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", run, { once: true });
  else run();
}
