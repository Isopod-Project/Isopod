import { test, expect } from "./fixtures"
import type { Page } from "@playwright/test"

type Status = { role: string; access: Record<string, string[]>; language: string | null; authenticated: boolean }

/** A backend that keeps the language of one user. `asked` has every choice that was sent. */
async function backend(page: Page, start: Partial<Status> = {}) {
  const status: Status = { role: "admin", access: {}, language: null, authenticated: true, ...start }
  const asked: unknown[] = []
  let broken = false
  await page.route("**/api/auth/status", (route) => route.fulfill({ json: { setup_required: false, username: "kim", ...status } }))
  await page.route("**/api/auth/language", (route) => {
    const { language } = route.request().postDataJSON()
    asked.push(language)
    if (broken) return route.fulfill({ status: 500, json: { detail: "The disk is full." } })
    status.language = language
    return route.fulfill({ json: { language } })
  })
  return { status, asked, break: () => { broken = true } }
}

const openLanguage = async (page: Page) => {
  await page.goto("/")
  await page.getByRole("button", { name: "Settings", exact: true }).click()
  await page.getByTestId("settings-tabs").getByRole("button", { name: "Language" }).click()
}
const lang = (page: Page) => page.locator("html").getAttribute("lang")

test("choosing Spanish changes the dashboard right away, and it's still there after a reload", async ({ page }) => {
  const { asked } = await backend(page)
  await openLanguage(page)
  await expect(page.getByRole("button", { name: "Same as the browser" })).toHaveAttribute("aria-pressed", "true")
  await page.getByRole("button", { name: "Español" }).click()

  // The open window, and the page behind it
  await expect(page.getByRole("button", { name: "Español" })).toHaveAttribute("aria-pressed", "true")
  await expect(page.getByTestId("settings-tabs").getByRole("button", { name: "Idioma" })).toBeVisible()
  await expect(page.getByText("Añadir instancia").first()).toBeAttached()
  expect(await lang(page)).toBe("es")
  expect(asked).toEqual(["es"])

  await page.reload()
  await expect(page.getByRole("button", { name: "Ajustes", exact: true })).toBeVisible()
  await expect(page.getByRole("button", { name: "Settings", exact: true })).toHaveCount(0)

  await page.getByRole("button", { name: "Ajustes", exact: true }).click()
  await page.getByTestId("settings-tabs").getByRole("button", { name: "Idioma" }).click()
  await page.getByRole("button", { name: "Igual que el navegador" }).click()
  await expect(page.getByTestId("settings-tabs").getByRole("button", { name: "Language" })).toBeVisible()
  expect(asked).toEqual(["es", null])
})

test("a language that can't be saved isn't shown, and the reason is", async ({ page, errors }) => {
  errors.expect(/500/)
  const api = await backend(page)
  api.break()
  await openLanguage(page)
  await page.getByRole("button", { name: "Español" }).click()
  await expect(page.getByRole("alert")).toHaveText("The disk is full.")
  await expect(page.getByRole("button", { name: "Same as the browser" })).toHaveAttribute("aria-pressed", "true")
  expect(await lang(page)).toBe("en")
})

test("someone who can only look can choose a language too", async ({ page }) => {
  const { asked } = await backend(page, { role: "viewer" })
  await openLanguage(page)
  await page.getByRole("button", { name: "Español" }).click()
  await expect(page.getByRole("button", { name: "Ajustes", exact: true })).toBeAttached()
  expect(asked).toEqual(["es"])
})

test("the login page is in the last language used in this browser", async ({ page }) => {
  const { status } = await backend(page, { language: "es" })
  await page.goto("/")
  await expect(page.getByRole("button", { name: "Ajustes", exact: true })).toBeVisible()
  status.authenticated = false
  await page.reload()
  await expect(page.getByLabel("Contraseña", { exact: true })).toBeVisible()
  expect(await lang(page)).toBe("es")
})

test("a language this Isopod doesn't have shows the browser's", async ({ page }) => {
  await backend(page, { language: "tlh" })
  await openLanguage(page)
  await expect(page.getByRole("button", { name: "Same as the browser" })).toHaveAttribute("aria-pressed", "true")
})

test.describe("in a Spanish browser", () => {
  test.use({ locale: "es-ES", timezoneId: "UTC" })

  test("the dashboard is in Spanish, with its statuses, numbers and dates", async ({ page }) => {
    await backend(page)
    await page.route("**/api/instances/alpha/backups", (route) => route.fulfill({ json: {
      backups: [{ name: "backup-1.zip", size: 1024, created: 1792756800 }], snapshots: [{ name: "s.zip", size: 1024, created: 1792756800, reason: "Before changing mods, Minecraft version" }] } }))
    await page.goto("/")
    await page.getByRole("main").getByText("Alpha Server").click()
    await page.getByRole("complementary").getByRole("button", { name: "Editar", exact: true }).click()
    await page.locator(".modal-nav").getByRole("button", { name: "Copias de seguridad" }).click()
    await expect(page.getByText("Antes de cambiar mods, versión de Minecraft")).toBeVisible()
    await expect(page.getByText(/23\/10\/2026/).first()).toBeVisible()
    await expect(page.getByTestId("resource-totals")).toContainText("12,5%")
    await page.locator(".modal-nav").getByRole("button", { name: "Versiones" }).click()
    await expect(page.getByText("Estable", { exact: true }).first()).toBeVisible()
  })

  test("English can still be chosen", async ({ page }) => {
    await backend(page, { language: "en" })
    await page.goto("/")
    await expect(page.getByRole("button", { name: "Settings", exact: true })).toBeVisible()
  })
})
