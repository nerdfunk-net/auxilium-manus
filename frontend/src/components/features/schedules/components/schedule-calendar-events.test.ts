import { describe, expect, it } from "vitest";

import {
  eventTitle,
  toCalendarEvent,
  variantOf,
} from "@/components/features/schedules/components/schedule-calendar-events";
import type { ScheduleCalendarEvent } from "@/components/features/schedules/types/schedule-calendar";

const BASE: ScheduleCalendarEvent = {
  id: "run-1",
  kind: "run",
  target: "workflow",
  workflow_id: 3,
  workflow_name: "backup",
  schedule_id: 7,
  schedule_name: "nightly",
  start: "2030-03-14T02:00:00Z",
  end: "2030-03-14T02:12:00Z",
  status: "success",
  run_id: 1,
};

describe("toCalendarEvent", () => {
  it("keeps the real start and stop of a past run", () => {
    const input = toCalendarEvent(BASE);
    expect(input.start).toBe(BASE.start);
    expect(input.end).toBe(BASE.end);
    expect(input.classNames).toEqual(["manus-event", "manus-event--success"]);
  });

  it("gives a planned fire a start but no end", () => {
    const input = toCalendarEvent({
      ...BASE,
      id: "planned-7-x",
      kind: "planned",
      end: null,
      status: null,
      run_id: null,
    });
    expect(input.start).toBe(BASE.start);
    expect(input.end).toBeUndefined();
    expect(input.classNames).toContain("manus-event--planned");
  });
});

describe("variantOf", () => {
  it("maps run statuses to a colour variant", () => {
    expect(variantOf({ ...BASE, status: "failed" })).toBe("failed");
    expect(variantOf({ ...BASE, status: "running", end: null })).toBe("running");
    expect(variantOf({ ...BASE, status: "paused" })).toBe("running");
    expect(variantOf({ ...BASE, status: "cancelled" })).toBe("neutral");
  });
});

describe("eventTitle", () => {
  it("appends the schedule name when there is one", () => {
    expect(eventTitle(BASE)).toBe("backup · nightly");
    expect(eventTitle({ ...BASE, schedule_name: null })).toBe("backup");
  });
});
