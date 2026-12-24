import { test as base, expect, type Page, type Route } from "@playwright/test"

// Deterministic backend stand-in. Every /api call made by the app is answered here,
// so the suite runs without the Python backend or Docker.
export const MOCK_INSTANCES = [
  { id: "alpha", name: "Alpha Server", path: "/servers/alpha", has_compose: false, status: "Valid", group: "No group" },
  { id: "beta", name: "Beta Server", path: "/servers/beta", has_compose: false, status: "Valid", group: "No group" },
]

export const MOCK_SETTINGS = {
  bedrockAddress: "",
  lanAddress: "",
  theme: "Dark",
  language: "en",
  autoRefresh: false,
  showSnapshots: false,
  defaultPort: "25565",
  defaultMemory: "2G",
  defaultLoader: "vanilla",
  defaultWhitelistEnabled: false,
  defaultWhitelistUsers: [],
}

export const MOCK_DISK = {
  disks: [{ name: "servers", total: 500 * 1024 ** 3, free: 200 * 1024 ** 3, low: false, message: "" }],
  max_upload: 100 * 1024 ** 3,
}

export const MOCK_DIAGNOSTICS = {
  isopod: { version: "v0.6.0", uptime: 93_900, restarts: 1 },
  docker: { running: true, error: null, inside_isopod: true, version: "29.0.1", storage_driver: "overlay2", cgroup_version: "2" },
  host: { os: "Debian 13", kernel: "6.12", architecture: "x86_64", cpus: 8, memory: 16 * 1024 ** 3, disk: { free: 200 * 1024 ** 3, total: 500 * 1024 ** 3 } },
  servers: [
    { id: "alpha", name: "Alpha Server", state: "exited", exit_code: 137, oom_killed: true, restarts: 2, started: 1792753200, finished: 1792756800, last_active: 1792756800, reason: "It ran out of memory." },
    { id: "beta", name: "Beta Server", state: null, exit_code: null, oom_killed: false, restarts: null, started: null, finished: null, last_active: null, reason: "It has never been started." },
  ],
}

function jsonFor(path: string, query: URLSearchParams): unknown {
  if (path === "/api/game-ports")
    return query.get("bedrock_server") === "true" ? { port: 19132, min: 1, max: 65535 } : { port: 25565, min: 1, max: 65535 }
  if (path === "/api/auth/status") return { setup_required: false, authenticated: true, username: "admin", role: "admin", access: {} }
  if (path === "/api/auth/users") return [{ id: "owner", username: "admin", owner: true, you: true, role: "admin", access: {}, invited: false, invite_expires: null, last_used: 1792756800 }]
  // Every tour already seen, so the walkthrough offer (#302) stays out of other tests' way
  if (path === "/api/tours") return { seen: ["welcome"], last_version: "v0.6.0", current_version: "v0.6.0" }
  if (path === "/api/instances") return MOCK_INSTANCES
  if (path === "/api/settings") return MOCK_SETTINGS
  if (path === "/api/trash") return { days: 7, servers: [] }
  if (path === "/api/groups") return ["No group"]
  if (path === "/api/files") return { path: ".", items: [] }
  if (path === "/api/meta/latest") return { version: "1.21.1" }
  if (path === "/api/mods/check-compatibility") return { compatible: [], incompatible: [], unchecked: [] }
  if (path === "/api/meta/versions")
    return { versions: [{ id: "1.21.1", type: "release" }, { id: "24w01a", type: "snapshot" }] }
  if (path === "/api/system/check-updates")
    return { current_version: "0.0.0-test", has_update: false }
  if (path === "/api/resources")
    return {
      instances: {},
      total: { cpu_percent: 12.5, memory_used: 3 * 1024 ** 3, memory_allocated: 0, host_memory: 16 * 1024 ** 3, host_cpus: 8 },
    }
  if (path === "/api/system/disk") return MOCK_DISK
  if (path === "/api/system/diagnostics") return MOCK_DIAGNOSTICS
  if (/^\/api\/instances\/[^/]+\/disk$/.test(path)) return { server: 2 * 1024 ** 3, backups: 512 * 1024 ** 2 }
  if (path.endsWith("/status")) return { instance_id: "alpha", is_running: false, is_ready: false, containers: [] }
  if (path.endsWith("/players")) return { available: false, online: 0, max: 0, players: [] }
  if (path.endsWith("/users")) return { whitelist: [], ops: [], banned: [] }
  if (path === "/api/instances/alpha/backups")
    return { backups: [], snapshots: [], worlds: [], settings: {}, deleted_with_server: { backups: 0, snapshots: 0 } }
  if (path.endsWith("/discord"))
    return { mode: "inherit", name: "", avatar_url: "", events: ["starting", "online", "offline", "crashed"], show_address: true, show_log: true, webhook: null, last: null, shared: false }
  if (path === "/api/settings/hostnames")
    return { enabled: false, port: 25565, min: 25565, max: 25585, status: "off", problem: null, default_server: null, servers: [] }
  if (path.endsWith("/hostname")) return { on: false, hostname: "", status: "off", port: 25565 }
  if (path.endsWith("/worlds")) return { worlds: [], bedrock: false, snapshots: true }
  if (path.endsWith("/datapacks")) return { packs: [], state: "stopped" }
  if (path.endsWith("/schedules")) return { server: [], all: [] }
  if (path.endsWith("/mods")) return []
  if (path.endsWith("/mods/updates")) return { check: null, job: null }
  if (path.endsWith("/mods/updates/check")) return { id: "none", mc_version: "1.21.1", checked: 0, updates: [], skipped: [] }
  if (path.endsWith("/config")) return {}
  if (path.endsWith("/notes")) return { text: "", revision: "" }
  return []
}

/** A 1x1 PNG standing in for the player avatar services. */
const AVATAR_PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==",
  "base64",
)

export function consoleStream(run: string, status: "running" | "stopped", output = "") {
  const events = ["retry: 60000", `event: reset\ndata: ${run}`, `event: status\ndata: ${status}`]
  if (output) events.push(output.split("\n").map(line => `data: ${line}`).join("\n"))
  return { contentType: "text/event-stream", body: events.join("\n\n") + "\n\n" }
}

async function handleApi(route: Route) {
  const url = new URL(route.request().url())
  if (url.pathname.endsWith("/console/stream")) return route.fulfill(consoleStream("run1", "stopped"))
  const body = jsonFor(url.pathname, url.searchParams)
  await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) })
}

/** Collects uncaught exceptions and console errors so every test can assert they never happen. */
export class ErrorCollector {
  readonly problems: string[] = []
  private readonly expected: RegExp[] = []

  /** Tests of failure paths call this for the console errors they cause on purpose. */
  expect(...patterns: RegExp[]) {
    this.expected.push(...patterns)
  }

  attach(page: Page) {
    page.on("pageerror", (err) => this.problems.push(`pageerror: ${err.message}`))
    page.on("console", (msg) => {
      const text = msg.text()
      if (msg.type() === "error" && !this.expected.some((p) => p.test(text))) this.problems.push(`console.error: ${text}`)
    })
  }
}

const field = (key: string, env: string, label: string, type: string, def: string, options: string[] | null = null, min: number | null = null, max: number | null = null) =>
  ({ key, env, label, type, default: def, help: "", options, min, max, max_length: type === "text" ? 512 : null })

const DIFFICULTIES = ["peaceful", "easy", "normal", "hard"]

/** Mocks the Server Settings tab's fields (#89), a subset of backend/server_properties.py. */
export async function routeServerProperties(page: Page, bedrock = false, current: Record<string, string> = {}) {
  const fields = bedrock
    ? [field("max-players", "MAX_PLAYERS", "Max players", "number", "10", null, 1, 10000),
       field("difficulty", "DIFFICULTY", "Difficulty", "select", "easy", DIFFICULTIES),
       field("gamemode", "GAMEMODE", "Game mode", "select", "survival", ["survival", "creative", "adventure"])]
    : [field("max-players", "MAX_PLAYERS", "Max players", "number", "20", null, 1, 10000),
       field("view-distance", "VIEW_DISTANCE", "View distance", "number", "10", null, 2, 32),
       field("difficulty", "DIFFICULTY", "Difficulty", "select", "easy", DIFFICULTIES),
       field("gamemode", "MODE", "Game mode", "select", "survival", ["survival", "creative", "adventure", "spectator"])]
  await page.route("**/api/instances/*/server-properties", (route) => route.fulfill({ json: { bedrock, fields, current } }))
}

type Fixtures = {
  mockApi: void
  errors: ErrorCollector
}

export const test = base.extend<Fixtures>({
  mockApi: [async ({ page }, use) => {
    await page.route("**/api/**", handleApi)
    // External lookups (player/mod metadata) should never leave the test run.
    await page.route(/^https?:\/\/(playerdb\.co|api\.modrinth\.com|piston-meta\.mojang\.com)\/.*/, (route) =>
      route.fulfill({ status: 200, contentType: "application/json", body: "{}" }),
    )
    await page.route(/^https:\/\/(crafthead\.net|minotar\.net)\/.*/, (route) =>
      route.fulfill({ status: 200, contentType: "image/png", body: AVATAR_PNG }),
    )
    await use()
  }, { auto: true }],
  errors: [async ({ page }, use) => {
    const collector = new ErrorCollector()
    collector.attach(page)
    await use(collector)
    expect(collector.problems, "unexpected runtime errors").toEqual([])
  }, { auto: true }],
})

export { expect }
