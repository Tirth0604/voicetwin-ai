import { expect, test, type Page } from "@playwright/test"
import path from "node:path"

// One account walks through every page and presses every control, in order, against the real stack.
test.describe.configure({ mode: "serial" })

const FIX = path.resolve(__dirname, "../../benchmarks/fixtures")
const email = `e2e-${Date.now()}@example.com`
const password = "correct-horse-battery"
let page: Page

async function pick(label: string, option: string | RegExp) {
  await page.getByRole("combobox", { name: label }).click()
  await page.getByRole("option", { name: option }).click()
}

// Next keeps recently visited pages mounted but hidden, so only look at what is on screen.
const tid = (id: string) => page.getByTestId(id).filter({ visible: true })
const lbl = (l: string | RegExp) => page.getByLabel(l).filter({ visible: true })
const txt = (t: string | RegExp) => page.getByText(t).filter({ visible: true })

async function nav(title: string) {
  await page.getByRole("link", { name: title, exact: true }).click()
  await expect(page.getByRole("heading", { level: 1, name: title, exact: false })).toBeVisible()
}

test.beforeAll(async ({ browser }) => {
  page = await browser.newPage()
})

test("unauthenticated users are sent to sign in", async () => {
  await page.goto("/")
  await expect(page).toHaveURL(/\/login$/)
})

test("register and land on the dashboard", async () => {
  await page.getByRole("tab", { name: "Create account" }).click()
  await lbl("Email").fill(email)
  await lbl("Password").fill(password)
  await page.getByRole("button", { name: "Create account" }).click()
  await expect(page.getByRole("heading", { name: "Dashboard" })).toBeVisible()
  await expect(txt("Give consent and create a voice profile")).toBeVisible()
  await expect(txt(/ready · cpu/).first()).toBeVisible()
})

test("enrollment: consent, profile, recording, upload, verification, representative consent", async () => {
  await nav("Enrollment")
  const give = page.getByRole("button", { name: "Give consent" })
  await expect(give).toBeDisabled()
  await lbl("Your full name").fill("E2E Tester")
  await page.getByRole("checkbox", { name: "I agree to the statement" }).click()
  await give.click()
  await expect(page.getByRole("button", { name: "Revoke" }).first()).toBeVisible()

  await lbl("New profile name").fill("E2E voice")
  await page.getByRole("button", { name: "New profile" }).click()
  await expect(tid("script")).toBeVisible()
  await pick("Script", /professional/)

  // the fake microphone plays a tone, so the take must be rejected for lack of speech
  await page.getByRole("button", { name: "Record" }).click()
  await page.waitForTimeout(2500)
  await page.getByRole("button", { name: "Stop and upload" }).click()
  await expect(page.getByRole("cell", { name: "rejected" }).first()).toBeVisible({ timeout: 60_000 })

  // a real speech file is accepted and analysed
  await page.locator('input[accept="audio/*"]').setInputFiles(path.join(FIX, "librispeech/1272-128104-0000.flac"))
  await expect(page.getByRole("cell", { name: "accepted" })).toBeVisible({ timeout: 90_000 })
  await page.getByRole("button", { name: "Play sample" }).first().click()

  const keep = page.getByRole("switch", { name: "Keep for evaluation only" })
  await keep.click()
  await expect(keep).toBeChecked()
  await keep.click()

  await page.getByRole("button", { name: "Get a phrase" }).click()
  await expect(txt(/My voice, my consent:/)).toBeVisible()
  await page.getByRole("button", { name: "Record phrase" }).click()
  await page.waitForTimeout(2000)
  await page.getByRole("button", { name: "Stop and check" }).click()
  await expect(txt(/Not verified\. Words/)).toBeVisible({ timeout: 60_000 })

  await page.getByRole("checkbox", { name: /I authorize disclosed representative mode/ }).click()
  await page.getByRole("button", { name: "Authorize" }).click()
  await expect(txt("authorized")).toBeVisible()
})

test("voice analysis shows measured features", async () => {
  await nav("Voice analysis")
  await pick("Voice profile", /E2E voice/)
  await expect(txt(/From 1 accepted sample/)).toBeVisible()
  await expect(page.getByRole("cell", { name: /pitch|Pitch/ }).first()).toBeVisible()
})

test("knowledge base: upload, re-upload unchanged, search, keep", async () => {
  await nav("Knowledge base")
  await pick("Category", "resume")
  await page.locator('input[accept*=".md"]').setInputFiles(path.join(FIX, "kb/resume.md"))
  await expect(page.getByRole("cell", { name: "resume", exact: true }).first()).toBeVisible({ timeout: 60_000 })
  await page.locator('input[accept*=".md"]').setInputFiles(path.join(FIX, "kb/resume.md"))
  await expect(txt(/is unchanged/)).toBeVisible()
  await lbl("Search question").fill("Where did Alex work?")
  await page.getByRole("button", { name: "Search" }).click()
  await expect(tid("hits")).toBeVisible()
})

test("voice studio generates a labelled clip and saves a rating", async () => {
  await nav("Voice studio")
  await pick("Voice profile", /E2E voice/)
  await pick("Engine", /Chatterbox/)
  await lbl("Text to speak").fill("This is a short test of my cloned voice.")
  await page.getByRole("button", { name: "Generate" }).click()
  await expect(lbl("chatterbox-turbo output").filter({ visible: true })).toBeVisible({ timeout: 150_000 })
  await expect(txt("Real-time factor")).toBeVisible()
  await page.getByRole("button", { name: "Save rating" }).click()
  await expect(page.getByRole("button", { name: "Rated" })).toBeVisible()
  await expect(page.getByRole("link", { name: /Download \(labelled AI-generated\)/ })).toBeVisible()
})

test("comparison lab runs every running engine", async () => {
  test.setTimeout(400_000)
  await nav("Comparison lab")
  await pick("Voice profile", /E2E voice/)
  await lbl("Sentence to compare").fill("Quick comparison.")
  await page.getByRole("button", { name: "Compare engines" }).click()
  // the default setup runs Chatterbox only; Qwen3-TTS is the optional `qwen3` profile
  await expect(lbl("chatterbox-turbo output").filter({ visible: true })).toBeVisible({ timeout: 300_000 })
})

async function liveSession(opts: { mic: boolean }) {
  if (!opts.mic) await page.getByRole("switch", { name: /Use microphone/ }).click()
  await page.getByRole("button", { name: "Start session" }).click()
  await expect(tid("conn")).toHaveText("live")
}

test("live agent: microphone streams levels and the waveform", async () => {
  await nav("Live agent")
  await liveSession({ mic: true })
  await expect(tid("metrics")).not.toContainText("-90 dB", { timeout: 15_000 })
  await page.getByRole("button", { name: "End session" }).click()
  await expect(tid("conn")).toHaveText("off")
})

test("live agent: typed question answered from the knowledge base, all controls", async () => {
  // microphone off: the fake device's test tone would otherwise barge in on the answer
  await pick("Answer style", "short")
  await lbl("Your name").fill("Alex")
  await liveSession({ mic: false })
  await lbl("Type a question").fill("Where did you work most recently?")
  await page.getByRole("button", { name: "Ask" }).click()
  await expect(tid("question")).toContainText("Where did you work")
  await expect(tid("answer")).toContainText(/Sources:/, { timeout: 60_000 })
  await expect(tid("metrics")).toContainText(/gpt-oss|ollama/)
  await expect(tid("transcript")).toContainText("agent")

  await page.getByRole("button", { name: "Pause" }).click()
  await expect(tid("fsm")).toHaveText("paused")
  await page.getByRole("button", { name: "Resume" }).click()
  await expect(tid("fsm")).toHaveText("listening")
  await page.getByRole("button", { name: "Stop speaking" }).click()
  await page.getByRole("button", { name: "Take over" }).click()
  await expect(txt("you have control")).toBeVisible()
  await page.getByRole("button", { name: "Hand back to AI" }).click()
  await expect(txt("you have control")).toBeHidden()
  await page.getByRole("button", { name: "End session" }).click()
  await expect(tid("conn")).toHaveText("off")
})

test("live agent: representative mode without a verified voice says why it didn't start", async () => {
  await page.reload()
  await pick("Voice profile", /E2E voice/)
  await liveSession({ mic: false })
  await expect(tid("agent-error")).toContainText(/verified owner voice/)
  await page.getByRole("button", { name: "End session" }).click()
})

test("live agent speaks an approved meeting answer in the cloned voice", async () => {
  test.setTimeout(300_000)
  await page.reload()
  await pick("Mode", /approve/i)
  await pick("Answer style", "short")
  await pick("Voice profile", /E2E voice/)
  await pick("Voice engine", /Chatterbox/)
  await liveSession({ mic: false })
  await lbl("Type a question").fill("What is a hash map? Answer in one sentence.")
  await page.getByRole("button", { name: "Ask" }).click()
  await expect(txt("Draft waiting for your approval")).toBeVisible({ timeout: 120_000 })
  await page.getByRole("button", { name: "Approve and speak" }).click()
  await expect(tid("speaking")).toBeVisible({ timeout: 180_000 })
  await page.getByRole("button", { name: "Stop speaking" }).click()
  await expect(tid("speaking")).toBeHidden()
  await page.getByRole("button", { name: "End session" }).click()
})

test("meeting copilot drafts and waits for approval", async () => {
  await nav("Meeting copilot")
  await liveSession({ mic: false })
  await lbl("Type a question").fill("Can you summarize your main project?")
  await page.getByRole("button", { name: "Ask" }).click()
  await expect(txt("Draft waiting for your approval")).toBeVisible({ timeout: 60_000 })
  await lbl("Draft answer").fill("Edited draft.")
  await page.getByRole("button", { name: "Discard" }).click()
  await expect(txt("Draft waiting for your approval")).toBeHidden()
  await page.getByRole("button", { name: "End session" }).click()
})

test("practice asks a question, coaches a typed answer, and emergency stop", async () => {
  await nav("Practice")
  await lbl("Practice topic").fill("ML engineer")
  await liveSession({ mic: false })
  await expect(tid("question")).toContainText("?", { timeout: 60_000 })
  await lbl("Type your answer").fill("I built a voice agent that answers in my own voice.")
  await page.getByRole("button", { name: "Ask" }).click()
  await expect(tid("feedback")).toContainText(/\/10|improve/i, { timeout: 60_000 })
  await expect(tid("answer")).not.toContainText("Nothing yet")
  await page.getByRole("button", { name: "Emergency stop" }).click()
  await expect(txt(/Stopped 1 live session/)).toBeVisible()
  await expect(tid("conn")).toHaveText("off")
})

test("history lists sessions and their conversation", async () => {
  await nav("History")
  const rows = page.getByRole("button", { name: /\d/ })
  await expect(rows).toHaveCount(5) // mic check, typed Q&A, spoken answer, meeting, practice (newest first)
  await rows.nth(3).click() // the typed Q&A session
  await expect(tid("conversation")).toContainText(/Where did you work/)
})

test("benchmarks show objective scores, latency and ratings", async () => {
  await nav("Benchmarks")
  await expect(txt("Similarity to real voice (ECAPA) ↑")).toBeVisible()
  await expect(txt(/question to first token/)).toBeVisible()
  await expect(page.getByRole("cell", { name: "chatterbox-turbo", exact: true })).toBeVisible()
})

test("cost analytics shows metered usage", async () => {
  await nav("Cost analytics")
  await expect(txt(/gpt-oss|qwen2\.5/).first()).toBeVisible()
  await pick("Period", "7 days")
  await expect(txt(/gpt-oss|qwen2\.5/).first()).toBeVisible()
})

test("settings save spending limits", async () => {
  await nav("Settings")
  await lbl("Daily limit (USD)").fill("2.5")
  await lbl("Monthly limit (USD)").fill("20")
  await page.getByRole("button", { name: "Save limits" }).click()
  await expect(txt("Limits saved")).toBeVisible()
  await page.reload()
  await expect(lbl("Daily limit (USD)")).toHaveValue("2.5")
})

test("privacy: retention, export, delete account", async () => {
  await nav("Privacy")
  await pick("Retention", "30 days")
  await expect(txt("Retention saved")).toBeVisible()
  const dl = page.waitForEvent("download")
  await page.getByRole("button", { name: "Export my data" }).click()
  expect((await dl).suggestedFilename()).toBe("voicetwin-export.zip")

  await page.getByRole("button", { name: "Delete everything" }).click()
  const confirm = page.getByRole("button", { name: "Delete permanently" })
  await expect(confirm).toBeDisabled()
  await page.getByRole("button", { name: "Cancel" }).click()
  await page.getByRole("button", { name: "Delete everything" }).click()
  await lbl("Type DELETE to confirm").fill("DELETE")
  await page.getByRole("button", { name: "Delete permanently" }).click()
  await expect(page).toHaveURL(/\/login$/)

  // the account is really gone
  await lbl("Email").fill(email)
  await lbl("Password").fill(password)
  await page.getByRole("button", { name: "Sign in" }).click()
  await expect(txt("Invalid credentials")).toBeVisible()
})

test("sign out returns to the login page", async () => {
  await page.getByRole("tab", { name: "Create account" }).click()
  await lbl("Email").fill(`x${email}`)
  await lbl("Password").fill(password)
  await page.getByRole("button", { name: "Create account" }).click()
  await expect(page.getByRole("heading", { name: "Dashboard" })).toBeVisible()
  await page.getByRole("button", { name: "Sign out" }).click()
  await expect(page).toHaveURL(/\/login$/)
})
