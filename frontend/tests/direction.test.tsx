import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { cleanup, waitFor } from "@testing-library/react";
import { mount, type ViewerHandle } from "../src/index";
import { installDomMocks, to03 } from "./helpers";
import slurm from "../../tests/fixtures/view/slurm_stages.payload.json";

beforeAll(installDomMocks);
let handle: ViewerHandle | null = null;
afterEach(() => {
  handle?.destroy();
  handle = null;
  cleanup();
  document.body.innerHTML = "";
  delete (globalThis as { __canvasW?: number }).__canvasW;
});

describe("the page opens in the direction of the payload", () => {
  it("slurm_stages says LR and opens left to right, even in a narrow canvas where top to bottom would show more", async () => {
    (globalThis as { __canvasW?: number }).__canvasW = 700;
    const el = document.createElement("div");
    document.body.appendChild(el);
    const payload = to03(slurm);
    expect(payload.options?.direction).toBe("LR");
    handle = mount(el, payload);
    await waitFor(() => expect(el.querySelector('.react-flow__node[data-id="simulate"]')).not.toBeNull(), { timeout: 30000 });
    expect(el.querySelector(".okasa-root")!.getAttribute("data-direction")).toBe("LR");
  }, 60000);
});
