import assert from "node:assert/strict"
import test from "node:test"
import { clockFromCron, cronFromClock, describeTimes, draftOf, newDraft, timesOf } from "../src/lib/schedules.ts"

const cron = (text, timezone = "UTC") => ({ cron: text, timezone, every: null, unit: null })
const all = [0, 1, 2, 3, 4, 5, 6]

test("a time of day and its cron expression are the same thing", () => {
  assert.equal(cronFromClock("04:05", all), "5 4 * * *")
  assert.equal(cronFromClock("23:30", [5, 1]), "30 23 * * 1,5")
  assert.deepEqual(clockFromCron("5 4 * * *"), { time: "04:05", days: all })
  assert.deepEqual(clockFromCron("30 23 * * 7,1"), { time: "23:30", days: [0, 1] })
  for (const other of ["*/5 * * * *", "0 4 1 * *", "0 4 * * 1-5", "0 4 * * mon", "61 4 * * *", "0 24 * * *", "@daily"])
    assert.equal(clockFromCron(other), null, other)
})

test("schedules are described in plain words", () => {
  const say = (times) => describeTimes(times, "UTC").replace(/\s/g, " ")
  assert.equal(say({ cron: null, timezone: null, every: 1, unit: "hours" }), "Every hour")
  assert.equal(say({ cron: null, timezone: null, every: 90, unit: "minutes" }), "Every 90 minutes")
  assert.match(say(cron("0 4 * * *")), /^Every day at 0?4:00/)
  assert.match(say(cron("0 4 * * 1,2,3,4,5")), /^Monday to Friday at/)
  assert.match(say(cron("0 4 * * 0")), /^Every Sunday at/)
  assert.match(say(cron("0 4 * * 1,3")), /^Mon, Wed at/)
  assert.equal(say(cron("*/5 * * * *", "America/New_York")), "Cron: */5 * * * * (America/New York)")
})

test("the form keeps a schedule as it was", () => {
  for (const times of [cron("5 4 * * *", "Asia/Tokyo"), cron("0 4 * * 1,3"), cron("*/5 1-3 * * *"), { cron: null, timezone: null, every: 3, unit: "days" }])
    assert.deepEqual(timesOf(draftOf({ id: "1", name: "", action: "stop", command: "", enabled: true, next_at: null, last: null, ...times })), times)
})

test("what is missing is said before anything is sent", () => {
  const missing = (change) => typeof timesOf({ ...newDraft(), ...change })
  assert.equal(missing({}), "object")
  for (const change of [{ time: "" }, { days: [] }, { when: "cron", cron: " " }, { when: "interval", every: "0" }, { when: "interval", every: "1.5" }, { when: "interval", every: "" }])
    assert.equal(missing(change), "string", JSON.stringify(change))
})
