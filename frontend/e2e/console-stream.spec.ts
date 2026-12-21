import { createServer, type ServerResponse } from "node:http"
import type { AddressInfo } from "node:net"
import type { Page } from "@playwright/test"
import { test, expect, consoleStream, MOCK_INSTANCES } from "./fixtures"

const stream = "**/api/instances/alpha/console/stream"

async function openConsole(page: Page) {
  await page.goto("/")
  await page.getByRole("main").getByText("Alpha Server").click()
  await page.locator("aside").getByRole("button", { name: "Edit", exact: true }).click()
}

async function mockRunning(page: Page, ready: boolean) {
  await page.route("**/api/instances", route =>
    route.fulfill({ json: MOCK_INSTANCES.map(inst => ({ ...inst, has_compose: true })) }))
  await page.route("**/api/instances/alpha/status", route =>
    route.fulfill({ json: { instance_id: "alpha", is_running: true, is_ready: ready, containers: [] } }))
}

test("reconnecting replays the run and only a new run clears command output", async ({ page }) => {
  let run = "first"
  let log = "Alex joined the game\nSteve joined the game"
  await mockRunning(page, true)
  await page.route(stream, route => route.fulfill(consoleStream(run, "running", log)))
  await page.route("**/api/instances/alpha/command", route => route.fulfill({ json: { success: true, output: "command reply" } }))
  await openConsole(page)
  const output = page.getByTestId("console-output")
  await expect(output).toContainText("Alex joined the game")
  await expect(output).toContainText("Steve joined the game")
  const command = page.getByRole("textbox", { name: "Console command" })
  await command.fill("list")
  await command.press("Enter")
  await expect(output).toContainText("command reply")
  const refresh = page.getByTitle("Reconnect to the server's live output")
  log += "\nAlex left the game"
  await refresh.click()
  await expect(output).toContainText("Alex left the game")
  await expect(output).toContainText("command reply")

  run = "second"
  log = "Robin joined the game"
  await refresh.click()
  await expect(output).toContainText(log)
  await expect(output).not.toContainText("Alex")
  await expect(output).not.toContainText("command reply")
})

test("scrolling up keeps the reading position until Jump to latest", async ({ page }) => {
  const lines = Array.from({ length: 150 }, (_, i) => `Player${i} joined the game`).join("\n")
  // Keep the response open so the next line arrives on the original connection.
  let writer: ServerResponse
  const server = createServer((_, response) => {
    writer = response
    response.writeHead(200, { "Content-Type": "text/event-stream", "Access-Control-Allow-Origin": "*" })
    response.write(consoleStream("first", "running", lines).body)
  })
  await new Promise<void>(resolve => server.listen(0, "127.0.0.1", resolve))
  try {
    const { port } = server.address() as AddressInfo
    await page.route(stream, route => route.fulfill({ status: 307, headers: { Location: `http://127.0.0.1:${port}/stream` } }))
    await openConsole(page)
    const output = page.getByTestId("console-output")
    const distance = () => output.evaluate(el => el.scrollHeight - el.clientHeight - el.scrollTop)
    await expect(output).toContainText("Player149")
    await expect.poll(distance).toBeLessThanOrEqual(1)
    await output.evaluate(el => { el.scrollTop = 100 })
    const jump = page.getByRole("button", { name: "Jump to latest" })
    await expect(jump).toBeVisible()
    const position = await output.evaluate(el => el.scrollTop)
    writer!.write("data: Late arrival joined the game\n\n")
    await expect(output).toContainText("Late arrival")
    expect(await output.evaluate(el => el.scrollTop)).toBe(position)
    await jump.click()
    await expect(jump).toBeHidden()
    await expect.poll(distance).toBeLessThanOrEqual(1)
  } finally {
    server.closeAllConnections()
    await new Promise<void>(resolve => server.close(() => resolve()))
  }
})

test("a starting server enables commands when the stream reports RCON", async ({ page }) => {
  let log = ""
  await mockRunning(page, false)
  await page.route(stream, route => route.fulfill(consoleStream("first", "running", log)))
  await openConsole(page)
  const command = page.getByRole("textbox", { name: "Console command" })
  const send = page.getByRole("button", { name: "Send", exact: true })
  await expect(page.getByTestId("command-unavailable")).toHaveText("Server starting")
  await expect(command).toBeDisabled()
  await expect(send).toBeDisabled()
  log = "RCON running on 0.0.0.0:25575"
  await page.getByTitle("Reconnect to the server's live output").click()
  await expect(command).toBeEnabled()
  await expect(send).toBeEnabled()
  await expect(page.getByTestId("command-unavailable")).toBeHidden()
})

test("an offline server disables commands", async ({ page }) => {
  await openConsole(page)
  await expect(page.getByTestId("command-unavailable")).toHaveText("Server offline")
  await expect(page.getByRole("textbox", { name: "Console command" })).toBeDisabled()
  await expect(page.getByRole("button", { name: "Send", exact: true })).toBeDisabled()
})
