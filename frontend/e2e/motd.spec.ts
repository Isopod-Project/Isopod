import type { Page } from "@playwright/test"
import { test, expect, MOCK_INSTANCES } from "./fixtures"

type Env = Record<string, string>
const FIELDS = [
  { key: "motd", env: "MOTD", label: "MOTD", type: "text", default: "A Minecraft Server", help: "", options: null, min: null, max: null, max_length: 512 },
  { key: "max-players", env: "MAX_PLAYERS", label: "Max players", type: "number", default: "20", help: "", options: null, min: 1, max: 100, max_length: null },
]

async function openSettings(page: Page, environment: Env, icon = false) {
  const puts: { environment: Env }[] = []
  await page.route("**/api/instances", (route) => route.fulfill({ json: [{ ...MOCK_INSTANCES[0], has_compose: true, icon_url: icon ? "/api/instances/alpha/icon" : null }] }))
  await page.route("**/api/instances/*/server-properties", (route) => route.fulfill({ json: { bedrock: false, current: {}, fields: FIELDS } }))
  await page.route("**/api/instances/*/config", (route) => {
    if (route.request().method() === "PUT") {
      puts.push(route.request().postDataJSON())
      return route.fulfill({ json: { message: "Config updated" } })
    }
    return route.fulfill({ json: { image: "itzg/minecraft-server", environment } })
  })
  await page.goto("/")
  await page.getByRole("main").getByText("Alpha Server").click()
  await page.getByRole("button", { name: "Edit" }).first().click()
  await page.getByRole("button", { name: "Server Settings", exact: true }).click()
  return puts
}

const motd = (page: Page) => page.getByLabel("MOTD", { exact: true })
const preview = (page: Page) => page.getByTestId("motd-preview")
const select = (page: Page, start: number, end: number) =>
  motd(page).evaluate((area: HTMLTextAreaElement, [from, to]) => { area.focus(); area.setSelectionRange(from, to) }, [start, end])

test("selected text is colored and styled, shown in the preview, and saved with codes (#65)", async ({ page }) => {
  const puts = await openSettings(page, { TYPE: "PAPER", VERSION: "latest", MOTD: "Hello world", MAX_PLAYERS: "8" })
  await expect(page.getByLabel("Preview of the server list")).toContainText("Alpha Server")
  await expect(page.getByLabel("Preview of the server list")).toContainText("0/8")
  await select(page, 6, 11)
  await page.getByRole("button", { name: "Gold", exact: true }).click()
  await expect(motd(page)).toHaveValue("Hello §6world")
  // The text is still selected, so styles can be put on top
  await page.getByRole("button", { name: "Bold" }).click()
  await expect(motd(page)).toHaveValue("Hello §6§lworld")
  await expect(preview(page).getByText("w", { exact: true })).toHaveCSS("color", "rgb(255, 170, 0)")
  await expect(preview(page).getByText("w", { exact: true })).toHaveCSS("font-weight", "700")
  await expect(preview(page).getByText("H", { exact: true })).toHaveCSS("color", "rgb(128, 128, 128)")

  // Without a selection the code goes where the cursor is
  await select(page, 15, 15)
  await page.getByRole("button", { name: "Clear formatting" }).click()
  await motd(page).pressSequentially("!")
  await motd(page).press("Enter")
  await motd(page).pressSequentially("Second")
  await expect(preview(page)).toHaveText("Hello world!\nSecond", { useInnerText: true })

  await page.getByRole("button", { name: "Save Changes" }).click()
  await page.getByRole("alertdialog").getByRole("button", { name: "Save", exact: true }).click()
  await expect.poll(() => puts.length).toBe(1)
  expect(puts[0].environment.MOTD).toBe("Hello §6§lworld§r!\\nSecond")
})

test("custom colors are only offered where the server knows them", async ({ page }) => {
  await openSettings(page, { TYPE: "PAPER", VERSION: "1.21.4", MOTD: "Hi" })
  await page.getByLabel("Pick a custom color").fill("#12abef")
  await select(page, 0, 2)
  await page.getByRole("button", { name: "Use custom color #12ABEF" }).click()
  await expect(motd(page)).toHaveValue("§x§1§2§a§b§e§fHi")
  await expect(preview(page).getByText("H", { exact: true })).toHaveCSS("color", "rgb(18, 171, 239)")
  await expect(page.getByText("doesn't know custom colors")).toHaveCount(0)
})

test("a vanilla server shows what its players see of a custom color", async ({ page }) => {
  await openSettings(page, { TYPE: "VANILLA", VERSION: "1.21.4", MOTD: "§x§1§2§a§b§e§aHi" })
  await expect(page.getByLabel("Pick a custom color")).toHaveCount(0)
  await expect(page.getByText("This server doesn't know custom colors.")).toBeVisible()
  await expect(preview(page).getByText("H", { exact: true })).toHaveCSS("color", "rgb(85, 255, 85)")
})

/** A PNG whose left half is red and right half is blue. */
const picture = async (page: Page, width: number, height: number) => Buffer.from(await page.evaluate(([w, h]) => {
  const canvas = Object.assign(document.createElement("canvas"), { width: w, height: h })
  const context = canvas.getContext("2d")!
  context.fillStyle = "#FF0000"; context.fillRect(0, 0, w / 2, h)
  context.fillStyle = "#0000FF"; context.fillRect(w / 2, 0, w / 2, h)
  return canvas.toDataURL("image/png").split(",")[1]
}, [width, height]), "base64")

/** Size, and the color in the middle, of the picture in an upload's form data. */
const uploaded = (page: Page, body: Buffer) => page.evaluate(async (data) => {
  const bytes = Uint8Array.from(atob(data), (c) => c.charCodeAt(0))
  const start = bytes.findIndex((b, i) => b === 0x89 && bytes[i + 1] === 0x50 && bytes[i + 2] === 0x4e)
  const bitmap = await createImageBitmap(new Blob([bytes.slice(start)], { type: "image/png" }))
  const canvas = Object.assign(document.createElement("canvas"), { width: bitmap.width, height: bitmap.height })
  const context = canvas.getContext("2d")!
  context.drawImage(bitmap, 0, 0)
  return [bitmap.width, bitmap.height, ...context.getImageData(bitmap.width / 2 + 5, bitmap.height / 2, 1, 1).data.slice(0, 3)]
}, body.toString("base64"))

test("a picture that isn't square is cropped before it's uploaded, and the icon can be removed", async ({ page }) => {
  await openSettings(page, { TYPE: "PAPER", MOTD: "Hi" }, true)
  const uploads: Buffer[] = []
  let removed = 0
  await page.route("**/api/instances", (route) => route.fulfill({ json: [{ ...MOCK_INSTANCES[0], has_compose: true, icon_url: removed ? null : "/api/instances/alpha/icon" }] }))
  await page.route("**/api/instances/alpha/icon*", (route) => {
    const method = route.request().method()
    if (method === "POST") uploads.push(route.request().postDataBuffer()!)
    if (method === "DELETE") removed++
    return method === "GET" ? route.fulfill({ status: 200, contentType: "image/png", body: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64") })
      : route.fulfill({ json: { message: "ok" } })
  })
  const choose = async (width: number, height: number) => {
    const chooser = page.waitForEvent("filechooser")
    await page.getByRole("button", { name: "Change Icon", exact: true }).click()
    await (await chooser).setFiles({ name: "wide.png", mimeType: "image/png", buffer: await picture(page, width, height) })
  }
  const dialog = page.getByRole("dialog", { name: "Crop icon" })

  await choose(400, 200)
  await dialog.getByRole("button", { name: "Cancel" }).click()
  await expect(dialog).toHaveCount(0)
  expect(uploads).toHaveLength(0)

  // All the way to the left it's red, also in the middle
  await choose(400, 200)
  await expect(dialog.getByLabel("Top to bottom")).toBeDisabled()
  await dialog.getByLabel("Left to right").fill("0")
  await dialog.getByRole("button", { name: "Use Icon" }).click()
  await expect.poll(() => uploads.length).toBe(1)
  expect(await uploaded(page, uploads[0])).toEqual([200, 200, 255, 0, 0])

  // Dragging the picture to the left brings its right half in
  await choose(400, 200)
  const box = (await dialog.getByLabel("What the icon will show").boundingBox())!
  await page.mouse.move(box.x + 200, box.y + 100)
  await page.mouse.down()
  await page.mouse.move(box.x + 20, box.y + 100, { steps: 4 })
  await page.mouse.up()
  await expect(dialog.getByLabel("Left to right")).toHaveValue("1")
  await dialog.getByRole("button", { name: "Use Icon" }).click()
  await expect.poll(() => uploads.length).toBe(2)
  expect(await uploaded(page, uploads[1])).toEqual([200, 200, 0, 0, 255])

  // A square one needs no questions
  await choose(64, 64)
  await expect.poll(() => uploads.length).toBe(3)
  await expect(dialog).toHaveCount(0)

  await page.getByRole("button", { name: "Remove Icon" }).click()
  await page.getByRole("alertdialog").getByRole("button", { name: "Remove", exact: true }).click()
  await expect.poll(() => removed).toBe(1)
  await expect(page.getByRole("button", { name: "Remove Icon" })).toHaveCount(0)
})

test("a third line that's pasted in becomes a space right away", async ({ page }) => {
  await openSettings(page, { TYPE: "PAPER", MOTD: "Hi" })
  await motd(page).fill("one\\ntwo\\nthree")
  await expect(motd(page)).toHaveValue("one\ntwo three")
})

test("a message changed in server.properties isn't put back by saving another setting", async ({ page }) => {
  const puts = await openSettings(page, { TYPE: "PAPER", MOTD: "Old", MAX_PLAYERS: "8" })
  await expect(motd(page)).toHaveValue("Old")
  await page.getByLabel("Max players").fill("9")
  await page.route("**/api/instances/alpha/files?**", (route) =>
    route.fulfill({ json: { path: ".", items: [{ name: "server.properties", is_dir: false, size: 12, modified: 0, ext: ".properties" }] } }))
  await page.route("**/api/instances/alpha/file/content**", (route) => route.fulfill({ json: route.request().method() === "PUT"
    ? { message: "Saved", restart_required: false, synced_env: ["MOTD"], environment: { MOTD: "New\\nSecond" } }
    : { content: "motd=Old" } }))
  await page.getByRole("button", { name: "Files", exact: true }).last().click()
  await page.getByText("server.properties", { exact: true }).dblclick()
  await page.locator(".cm-content").click()
  await page.keyboard.press("ControlOrMeta+a")
  await page.keyboard.type("motd=New\\nSecond")
  await page.getByRole("button", { name: "Save", exact: true }).click()
  await expect(page.getByText(/Also updated in the server's settings: MOTD/)).toBeVisible()
  await page.getByRole("button", { name: "Server Settings", exact: true }).click()
  await expect(motd(page)).toHaveValue("New\nSecond")
  await page.getByRole("button", { name: "Save Changes" }).click()
  await page.getByRole("alertdialog").getByRole("button", { name: "Save", exact: true }).click()
  await expect.poll(() => puts.length).toBe(1)
  expect(puts[0].environment).toMatchObject({ MOTD: "New\\nSecond", MAX_PLAYERS: "9" })
})

test("the preview for a new server shows the message it gets by default", async ({ page }) => {
  await page.route("**/api/server-properties/fields*", (route) => route.fulfill({ json: { fields: FIELDS } }))
  await page.goto("/")
  await page.getByRole("button", { name: /Add Instance/ }).click()
  await page.getByPlaceholder("e.g. My Modded World").fill("Cave")
  await page.getByRole("button", { name: /Next/ }).click()
  await page.getByRole("button", { name: /Advanced: server settings/ }).click()
  await expect(preview(page)).toHaveText("Cave Hosted by Isopod")
  await expect(motd(page)).toHaveAttribute("placeholder", "Default: Cave Hosted by Isopod")
})

test("a picture that takes long to read doesn't arrive in a New Instance opened later, or replace a newer one", async ({ page }) => {
  // Reading a picture waits until the test lets it go on
  await page.addInitScript(() => {
    const decode = HTMLImageElement.prototype.decode
    const waiting: (() => void)[] = []
    Object.assign(window, { waiting })
    HTMLImageElement.prototype.decode = function () {
      const read = decode.call(this)
      return new Promise<void>((go) => waiting.push(go)).then(() => read)
    }
  })
  await page.goto("/")
  const open = () => page.getByRole("button", { name: /Add Instance/ }).click()
  const icon = page.getByRole("button", { name: "Choose an icon" })
  const choose = async (width: number, height: number) => {
    const before = await page.evaluate(() => (window as unknown as { waiting: unknown[] }).waiting.length)
    const chooser = page.waitForEvent("filechooser")
    await icon.click()
    await (await chooser).setFiles({ name: "a.png", mimeType: "image/png", buffer: await picture(page, width, height) })
    await page.waitForFunction((n) => (window as unknown as { waiting: unknown[] }).waiting.length > n, before)
  }
  const letGo = (which: number) => page.evaluate(async (n) => {
    (window as unknown as { waiting: (() => void)[] }).waiting[n]()
    await new Promise((done) => setTimeout(done, 200))
  }, which)

  await open()
  await choose(64, 64)
  await page.getByRole("button", { name: "Cancel" }).click()
  await expect(icon).toHaveCount(0)
  await open()
  await letGo(0)
  await expect(icon.locator("img")).toHaveCount(0)

  // The first of two is ready last
  await choose(400, 200)
  await choose(64, 64)
  await letGo(2)
  await expect(icon.locator("img")).toHaveCount(1)
  await letGo(1)
  await expect(page.getByRole("dialog", { name: "Crop icon" })).toHaveCount(0)
})

test("on a phone the preview keeps both lines, and scrolls instead of the page", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await openSettings(page, { TYPE: "PAPER", MOTD: "A first line that's 40 characters long!!\\nSecond" })
  const box = (await preview(page).boundingBox())!
  const second = (await preview(page).getByText("S", { exact: true }).boundingBox())!
  expect(second.y + second.height).toBeLessThanOrEqual(box.y + box.height + 1)
  const list = page.getByLabel("Preview of the server list")
  expect(await list.evaluate((e) => e.scrollWidth > e.clientWidth && e.getBoundingClientRect().right <= innerWidth)).toBe(true)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
})
