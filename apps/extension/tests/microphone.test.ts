import { afterEach, describe, expect, it, vi } from "vitest";
import { meetingMicrophone } from "../src/shared/microphone";

class FakeControl {
  clicks = 0;
  textContent = "";
  constructor(private label: string, private pressed: string | null = null) {}

  getAttribute(name: string): string | null {
    if (name === "aria-label") return this.label;
    if (name === "aria-pressed") return this.pressed;
    return null;
  }

  hasAttribute(): boolean { return false; }

  click(): void {
    this.clicks += 1;
    if (this.label === "Выключить микрофон") this.label = "Включить микрофон";
    else if (this.label === "Включить микрофон") this.label = "Выключить микрофон";
    else if (this.pressed !== null) this.pressed = this.pressed === "true" ? "false" : "true";
  }
}

function useDocument(controls: FakeControl[]): void {
  vi.stubGlobal("document", { querySelectorAll: () => controls });
}

afterEach(() => vi.unstubAllGlobals());

describe("meeting microphone control", () => {
  it("reads the microphone state and ignores device settings", async () => {
    const settings = new FakeControl("Настройки микрофона");
    const microphone = new FakeControl("Выключить микрофон");
    useDocument([settings, microphone]);
    expect(await meetingMicrophone("status")).toEqual(expect.objectContaining({ found: true, enabled: true, clicked: false }));
    expect(microphone.clicks).toBe(0);
  });

  it("clicks the actual meeting control and reports its new state", async () => {
    const microphone = new FakeControl("Выключить микрофон");
    useDocument([microphone]);
    expect(await meetingMicrophone("toggle")).toEqual(expect.objectContaining({ found: true, enabled: false, clicked: true, unconfirmed: false }));
    expect(microphone.clicks).toBe(1);
  });

  it("supports a generic microphone button with aria-pressed", async () => {
    const microphone = new FakeControl("Microphone", "false");
    useDocument([microphone]);
    expect(await meetingMicrophone("toggle")).toEqual(expect.objectContaining({ found: true, enabled: true, clicked: true, unconfirmed: false }));
  });

  it("waits until the meeting service updates the label asynchronously", async () => {
    const microphone = new FakeControl("Выключить микрофон");
    microphone.click = function (this: FakeControl) {
      this.clicks += 1;
      setTimeout(() => { (this as any).label = "Включить микрофон"; }, 150);
    };
    useDocument([microphone]);
    expect(await meetingMicrophone("toggle")).toEqual(expect.objectContaining({ found: true, enabled: false, clicked: true, unconfirmed: false }));
  });

  it("reports an unconfirmed toggle when the label never changes", async () => {
    const microphone = new FakeControl("Выключить микрофон");
    microphone.click = function (this: FakeControl) { this.clicks += 1; };
    useDocument([microphone]);
    expect(await meetingMicrophone("toggle", 200)).toEqual(expect.objectContaining({ found: true, enabled: true, clicked: true, unconfirmed: true }));
  });

  it("ignores hidden duplicates and clicks the visible control", async () => {
    const hidden = new FakeControl("Выключить микрофон");
    (hidden as any).checkVisibility = () => false;
    const visible = new FakeControl("Выключить микрофон");
    useDocument([hidden, visible]);
    expect(await meetingMicrophone("toggle")).toEqual(expect.objectContaining({ enabled: false, unconfirmed: false }));
    expect(hidden.clicks).toBe(0);
    expect(visible.clicks).toBe(1);
  });

  it("keeps reading the same control while it is temporarily disabled", async () => {
    const microphone = new FakeControl("Выключить микрофон");
    let disabled = false;
    microphone.hasAttribute = (name?: string) => name === "disabled" && disabled;
    microphone.click = function (this: FakeControl) {
      this.clicks += 1;
      disabled = true;
      setTimeout(() => { (this as any).label = "Включить микрофон"; disabled = false; }, 120);
    };
    useDocument([microphone]);
    expect(await meetingMicrophone("toggle")).toEqual(expect.objectContaining({ enabled: false, unconfirmed: false }));
  });

  it("returns not found when the meeting has no accessible microphone control", async () => {
    useDocument([new FakeControl("Включить камеру")]);
    expect(await meetingMicrophone("toggle")).toEqual(expect.objectContaining({ found: false, clicked: false }));
  });
});
