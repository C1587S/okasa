// Development page only. It is not part of the built module.
import sample from "../../tests/fixtures/view/sample.payload.json";
import { mount } from "./mount";
import type { ViewPayload } from "./payload";

const el = document.getElementById("app");
if (el) {
  const handle = mount(el, sample as unknown as ViewPayload, { urlHash: true });
  (window as unknown as { okasa: unknown }).okasa = handle;
}
