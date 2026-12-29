import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import {
  Button,
  Card,
  Checkbox,
  Dialog,
  Input,
  ProgressBar,
  RadioGroup,
  SegmentedControl,
  Select,
  Slider,
  Switch,
  Tabs,
  Toast,
  Tooltip,
  clampSliderValue,
} from "../components/ui";

describe("Saathi UI Primitives", () => {
  describe("Slider", () => {
    it("renders current value, detents, and aria-valuetext", () => {
      const detents = [
        { value: 0.75, label: "Slow", testId: "detent-slow" },
        { value: 1.0, label: "Normal", testId: "detent-normal" },
        { value: 1.3, label: "Fast", testId: "detent-fast" },
      ];
      render(
        <Slider
          label="Speech speed"
          testId="speed-slider"
          min={0.75}
          max={1.3}
          step={0.05}
          value={1.0}
          detents={detents}
          formatValue={(v) => `${v.toFixed(2)}×`}
          ariaValueText="Normal speed, 1.00 times"
          onChange={() => {}}
        />
      );

      const slider = screen.getByTestId("speed-slider");
      expect(slider).toHaveAttribute("role", "slider");
      expect(slider).toHaveAttribute("aria-valuemin", "0.75");
      expect(slider).toHaveAttribute("aria-valuemax", "1.3");
      expect(slider).toHaveAttribute("aria-valuenow", "1");
      expect(slider).toHaveAttribute("aria-valuetext", "Normal speed, 1.00 times");
      expect(screen.getByText("1.00×")).toBeInTheDocument();
      expect(screen.getByTestId("detent-slow")).toHaveAttribute("aria-pressed", "false");
      expect(screen.getByTestId("detent-normal")).toHaveAttribute("aria-pressed", "true");
      expect(screen.getByTestId("detent-fast")).toHaveAttribute("aria-pressed", "false");
    });

    it("handles Arrow, Page, Home, End keys and detent clicks", () => {
      const onChange = vi.fn();
      const onChangeEnd = vi.fn();

      function Controlled() {
        const [val, setVal] = useState(1.0);
        return (
          <Slider
            label="Voice rate"
            min={0.75}
            max={1.3}
            step={0.05}
            value={val}
            detents={[
              { value: 0.75, label: "0.75×" },
              { value: 1.0, label: "1.00×" },
              { value: 1.3, label: "1.30×" },
            ]}
            onChange={(next) => {
              setVal(next);
              onChange(next);
            }}
            onChangeEnd={onChangeEnd}
          />
        );
      }

      render(<Controlled />);
      const slider = screen.getByRole("slider", { name: "Voice rate" });

      fireEvent.keyDown(slider, { key: "ArrowRight" });
      expect(slider).toHaveAttribute("aria-valuenow", "1.05");

      fireEvent.keyDown(slider, { key: "ArrowUp" });
      expect(slider).toHaveAttribute("aria-valuenow", "1.1");

      fireEvent.keyDown(slider, { key: "ArrowLeft" });
      expect(slider).toHaveAttribute("aria-valuenow", "1.05");

      fireEvent.keyDown(slider, { key: "ArrowDown" });
      expect(slider).toHaveAttribute("aria-valuenow", "1");

      fireEvent.keyDown(slider, { key: "PageUp" });
      expect(slider).toHaveAttribute("aria-valuenow", "1.25");

      fireEvent.keyDown(slider, { key: "PageDown" });
      expect(slider).toHaveAttribute("aria-valuenow", "1");

      fireEvent.keyDown(slider, { key: "End" });
      expect(slider).toHaveAttribute("aria-valuenow", "1.3");

      fireEvent.keyDown(slider, { key: "Home" });
      expect(slider).toHaveAttribute("aria-valuenow", "0.75");

      fireEvent.click(screen.getByRole("button", { name: "1.30×" }));
      expect(slider).toHaveAttribute("aria-valuenow", "1.3");
      expect(onChange).toHaveBeenCalled();
      expect(onChangeEnd).toHaveBeenCalledWith(1.3);
    });

    it("blocks keyboard and detent updates when disabled", () => {
      const onChange = vi.fn();
      render(
        <Slider
          label="Disabled speed"
          min={0.5}
          max={1.5}
          step={0.1}
          value={1.0}
          disabled
          detents={[{ value: 1.5, label: "Max" }]}
          onChange={onChange}
        />
      );

      const slider = screen.getByRole("slider", { name: "Disabled speed" });
      expect(slider).toHaveAttribute("aria-disabled", "true");
      expect(slider).toHaveAttribute("tabindex", "-1");

      fireEvent.keyDown(slider, { key: "ArrowRight" });
      fireEvent.keyDown(slider, { key: "End" });
      fireEvent.click(screen.getByRole("button", { name: "Max" }));
      expect(onChange).not.toHaveBeenCalled();
    });

    it("snaps decimal step values cleanly without float drift", () => {
      expect(clampSliderValue(0.8000000000000001, 0.75, 1.3, 0.05)).toBe(0.8);
      expect(clampSliderValue(2.5, 0.75, 1.3, 0.05)).toBe(1.3);
      expect(clampSliderValue(0.1, 0.75, 1.3, 0.05)).toBe(0.75);
    });
  });

  describe("Button", () => {
    it("sets aria-busy and disables interaction when loading", () => {
      const onClick = vi.fn();
      render(
        <Button variant="primary" loading onClick={onClick}>
          Saving…
        </Button>
      );
      const btn = screen.getByRole("button", { name: "Saving…" });
      expect(btn).toHaveAttribute("aria-busy", "true");
      expect(btn).toBeDisabled();
      fireEvent.click(btn);
      expect(onClick).not.toHaveBeenCalled();
    });

    it("renders variants and respects disabled state", () => {
      const onClick = vi.fn();
      const { rerender } = render(
        <Button variant="tonal" size="lg" onClick={onClick}>
          Continue
        </Button>
      );
      const btn = screen.getByRole("button", { name: "Continue" });
      expect(btn.className).toContain("s-btn--tonal");
      expect(btn.className).toContain("s-btn--lg");
      fireEvent.click(btn);
      expect(onClick).toHaveBeenCalledTimes(1);

      rerender(
        <Button variant="destructive" disabled onClick={onClick}>
          Delete
        </Button>
      );
      const del = screen.getByRole("button", { name: "Delete" });
      expect(del).toBeDisabled();
      fireEvent.click(del);
      expect(onClick).toHaveBeenCalledTimes(1);
    });
  });

  describe("Switch", () => {
    it("toggles aria-checked and ignores clicks when disabled", () => {
      const onChange = vi.fn();
      const { rerender } = render(
        <Switch
          label="Reduced motion"
          description="Minimize animations"
          checked={false}
          onChange={onChange}
        />
      );
      const sw = screen.getByRole("switch", { name: "Reduced motion" });
      expect(sw).toHaveAttribute("aria-checked", "false");
      fireEvent.click(sw);
      expect(onChange).toHaveBeenCalledWith(true);

      rerender(<Switch label="Reduced motion" checked={true} disabled onChange={onChange} />);
      const disabledSw = screen.getByRole("switch", { name: "Reduced motion" });
      expect(disabledSw).toHaveAttribute("aria-checked", "true");
      expect(disabledSw).toBeDisabled();
      fireEvent.click(disabledSw);
      expect(onChange).toHaveBeenCalledTimes(1);
    });
  });

  describe("Checkbox", () => {
    it("supports checked, indeterminate, and disabled states", () => {
      const onChange = vi.fn();
      const { rerender } = render(
        <Checkbox label="Allow voice previews" checked={false} onChange={onChange} />
      );
      const cb = screen.getByRole("checkbox", { name: "Allow voice previews" }) as HTMLInputElement;
      expect(cb.checked).toBe(false);
      fireEvent.click(cb);
      expect(onChange).toHaveBeenCalledWith(true);

      rerender(
        <Checkbox
          label="Allow voice previews"
          checked={false}
          indeterminate
          onChange={onChange}
        />
      );
      expect(cb.indeterminate).toBe(true);

      rerender(
        <Checkbox label="Allow voice previews" checked disabled onChange={onChange} />
      );
      expect(cb).toBeDisabled();
    });
  });

  describe("RadioGroup", () => {
    it("supports click selection and arrow-key navigation skipping disabled options", () => {
      function Controlled() {
        const [val, setVal] = useState("light");
        return (
          <RadioGroup
            label="Theme"
            value={val}
            onChange={setVal}
            options={[
              { value: "light", label: "Light" },
              { value: "auto", label: "Auto (locked)", disabled: true },
              { value: "dark", label: "Dark" },
            ]}
          />
        );
      }
      render(<Controlled />);
      const group = screen.getByRole("radiogroup", { name: "Theme" });
      const light = screen.getByRole("radio", { name: "Light" }) as HTMLInputElement;
      const dark = screen.getByRole("radio", { name: "Dark" }) as HTMLInputElement;
      expect(light.checked).toBe(true);

      fireEvent.keyDown(group, { key: "ArrowDown" });
      expect(dark.checked).toBe(true);

      fireEvent.keyDown(group, { key: "ArrowUp" });
      expect(light.checked).toBe(true);
    });
  });

  describe("SegmentedControl", () => {
    it("marks active option with aria-pressed and switches selection", () => {
      function Controlled() {
        const [val, setVal] = useState<"100" | "150" | "200">("100");
        return (
          <SegmentedControl
            ariaLabel="Text size"
            value={val}
            onChange={setVal}
            options={[
              { value: "100", label: "100%" },
              { value: "150", label: "150%" },
              { value: "200", label: "200%" },
            ]}
          />
        );
      }
      render(<Controlled />);
      expect(screen.getByRole("group", { name: "Text size" })).toBeInTheDocument();
      const b100 = screen.getByRole("button", { name: "100%" });
      const b200 = screen.getByRole("button", { name: "200%" });
      expect(b100).toHaveAttribute("aria-pressed", "true");
      expect(b200).toHaveAttribute("aria-pressed", "false");

      fireEvent.click(b200);
      expect(b100).toHaveAttribute("aria-pressed", "false");
      expect(b200).toHaveAttribute("aria-pressed", "true");
    });
  });

  describe("Dialog", () => {
    it("closes on ESC and backdrop click and restores focus to trigger", () => {
      function Harness() {
        const [open, setOpen] = useState(false);
        return (
          <>
            <button type="button" onClick={() => setOpen(true)}>
              Open settings
            </button>
            <Dialog
              open={open}
              onClose={() => setOpen(false)}
              title="Privacy check"
              description="Sensitive screens pause guidance automatically."
            >
              <p>Dialog body content</p>
            </Dialog>
          </>
        );
      }

      render(<Harness />);
      const trigger = screen.getByRole("button", { name: "Open settings" });
      trigger.focus();
      fireEvent.click(trigger);

      const dialog = screen.getByRole("dialog", { name: "Privacy check" });
      expect(dialog).toHaveAttribute("aria-modal", "true");
      expect(screen.getByText("Dialog body content")).toBeInTheDocument();

      fireEvent.keyDown(document, { key: "Escape" });
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(document.activeElement).toBe(trigger);

      // Reopen and close via backdrop click
      fireEvent.click(trigger);
      const backdrop = screen.getByRole("dialog").parentElement!;
      fireEvent.click(backdrop);
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });

  describe("Tabs", () => {
    it("switches panels with clicks and Arrow/Home/End keys skipping disabled tabs", () => {
      function Controlled() {
        const [tab, setTab] = useState("voice");
        return (
          <Tabs
            ariaLabel="Preferences"
            value={tab}
            onChange={setTab}
            items={[
              { id: "voice", label: "Voice", panel: <p>Voice panel</p> },
              { id: "locked", label: "Locked", disabled: true, panel: <p>Locked panel</p> },
              { id: "display", label: "Display", panel: <p>Display panel</p> },
            ]}
          />
        );
      }

      render(<Controlled />);
      const tablist = screen.getByRole("tablist", { name: "Preferences" });
      expect(screen.getByRole("tab", { name: "Voice" })).toHaveAttribute("aria-selected", "true");
      expect(screen.getByText("Voice panel")).toBeInTheDocument();

      fireEvent.keyDown(tablist, { key: "ArrowRight" });
      expect(screen.getByRole("tab", { name: "Display" })).toHaveAttribute("aria-selected", "true");
      expect(screen.getByText("Display panel")).toBeInTheDocument();

      fireEvent.keyDown(tablist, { key: "Home" });
      expect(screen.getByRole("tab", { name: "Voice" })).toHaveAttribute("aria-selected", "true");

      fireEvent.keyDown(tablist, { key: "End" });
      expect(screen.getByRole("tab", { name: "Display" })).toHaveAttribute("aria-selected", "true");
    });
  });

  describe("Input, Select, Card, Tooltip, Toast, ProgressBar", () => {
    it("renders Input clear button and error alert", () => {
      const onClear = vi.fn();
      render(
        <Input
          label="Search language"
          search
          clearable
          value="Hindi"
          error="Please pick a supported language"
          onChange={() => {}}
          onClear={onClear}
        />
      );
      const input = screen.getByRole("textbox", { name: "Search language" });
      expect(input).toHaveAttribute("aria-invalid", "true");
      expect(screen.getByRole("alert")).toHaveTextContent("Please pick a supported language");
      fireEvent.click(screen.getByRole("button", { name: "Clear input" }));
      expect(onClear).toHaveBeenCalledTimes(1);
    });

    it("renders Select, Card, Tooltip, Toast, and ProgressBar with accessible roles", () => {
      render(
        <Card variant="glass">
          <Select
            label="Voice"
            defaultValue="aoede"
            options={[
              { value: "aoede", label: "Aoede (Warm)" },
              { value: "kore", label: "Kore (Calm)" },
            ]}
          />
          <Tooltip content="Adjust guidance speed" delayMs={0}>
            <button type="button">Hint</button>
          </Tooltip>
          <Toast tone="success" message="Saved voice settings" ariaLive="polite" />
          <ProgressBar label="Setup" value={60} max={100} />
        </Card>
      );

      expect(screen.getByRole("combobox", { name: "Voice" })).toBeInTheDocument();
      const hint = screen.getByRole("button", { name: "Hint" });
      fireEvent.focus(hint);
      expect(screen.getByRole("tooltip")).toHaveTextContent("Adjust guidance speed");
      fireEvent.blur(hint);
      expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();

      const toast = screen.getByRole("status");
      expect(toast).toHaveAttribute("aria-live", "polite");
      expect(toast).toHaveTextContent("Saved voice settings");

      const progress = screen.getByRole("progressbar", { name: "Setup" });
      expect(progress).toHaveAttribute("aria-valuenow", "60");
      expect(screen.getByText("60%")).toBeInTheDocument();
    });
  });
});
