import { execFileSync } from "node:child_process";
import fs from "node:fs";
import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

const ids = JSON.parse(
  fs.readFileSync("/tmp/dnalinux-e2e/ids.json", "utf8"),
) as {
  username: string;
  password: string;
  workspace_id: string;
  conversation_id: string;
  plan_id: string;
  reply_plan_id: string;
};

async function login(page: Page) {
  await page.goto("/");
  await page.getByLabel("Username").fill(ids.username);
  await page.getByLabel("Password").fill(ids.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("combobox", { name: "Current workspace" })).toHaveValue(
    ids.workspace_id,
  );
  await expect(
    page
      .getByRole("link", { name: "DNALinux home" })
      .locator('img[src="/dnalinux-logo.png"]'),
  ).toBeVisible();
}

test("explorer upload and streaming chat", async ({ page }) => {
  await login(page);

  await page.getByText("data", { exact: true }).first().dblclick();
  await expect(page.getByText("r1.fastq")).toBeVisible();

  await page.locator('input[type="file"]').setInputFiles({
    name: "e2e-upload.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("hello from playwright"),
  });
  await expect(page.getByText("e2e-upload.txt")).toBeVisible();

  await expect(page.getByPlaceholder("Message the assistant…")).toBeVisible();
  await expect(page.getByText("connected", { exact: true })).toBeVisible();
  await page.getByPlaceholder("Message the assistant…").fill("hello");
  await page.getByPlaceholder("Message the assistant…").press("Enter");
  await expect(page.getByText("E2E reply")).toBeVisible({ timeout: 20_000 });
});

test("plan review approves and queues a run", async ({ page }) => {
  await login(page);
  await page.goto(`/plans?plan=${ids.plan_id}`);
  await expect(page.getByText("E2E FastQC plan").first()).toBeVisible();
  await page.getByRole("button", { name: /Approve and queue run/ }).click();
  await expect(page.getByText(/queued/)).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/Run [0-9a-f]{8}/).first()).toBeVisible();
  await expect(page.getByRole("link", { name: "Open run" })).toBeVisible();

  await page.goto("/runs");
  await expect(page.getByText("E2E FastQC plan").first()).toBeVisible();
  await expect(page.getByText("Queued").first()).toBeVisible();
});

test("tool catalog shows the pinned FastQC version and closes back to chat", async ({
  page,
}) => {
  await login(page);
  await page.goto("/tools");
  await expect(page.getByText("FastQC 0.13.0")).toBeVisible();
  await expect(page.getByText("Available").first()).toBeVisible();

  await page.getByRole("link", { name: "Close tool catalog" }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByPlaceholder("Message the assistant…")).toBeVisible();
});

test("plans and runs close back to chat", async ({ page }) => {
  await login(page);
  await page.goto("/plans");
  await page.getByRole("link", { name: "Close plans" }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByPlaceholder("Message the assistant…")).toBeVisible();

  await page.goto("/runs");
  await page.getByRole("link", { name: "Close runs" }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByPlaceholder("Message the assistant…")).toBeVisible();
});

test("conversation selector opens from the top header", async ({ page }) => {
  await login(page);
  await page.getByRole("button", { name: "Conversations" }).click();
  await expect(page.getByPlaceholder("Search conversations")).toBeVisible();
  await expect(
    page.getByRole("button", { name: /New conversation/ }),
  ).toBeVisible();
  await expect(page.getByText("E2E Chat").first()).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByPlaceholder("Search conversations")).toBeHidden();
});

test("the assistant replies in the chat when a run ends", async ({ page }) => {
  await login(page);
  await page.goto(`/plans?plan=${ids.reply_plan_id}`);
  await page.getByRole("button", { name: /Approve and queue run/ }).click();
  await expect(
    page.getByText(/will reply in the chat when this run ends/),
  ).toBeVisible();
  await page.getByRole("link", { name: "Open chat" }).click();
  await expect(page.getByRole("heading", { name: "E2E Runs" })).toBeVisible();
  await expect(page.getByText("connected", { exact: true })).toBeVisible();

  // The Runtime Service does not run here, so end the run in its place.
  execFileSync("bash", ["e2e/finish_run.sh", ids.reply_plan_id]);

  await expect(page.getByText("Run completed: E2E reply plan")).toBeVisible();
  await expect(page.getByText("E2E reply", { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "View run" }).first()).toBeVisible();
});

test("the automatic reply can be turned off in Settings", async ({ page }) => {
  await login(page);
  const option = page.getByRole("checkbox", {
    name: /The assistant replies in the chat/,
  });
  await page.goto("/settings");
  await expect(option).toBeChecked();
  await option.uncheck();
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  await page.reload();
  await expect(option).not.toBeChecked();
});
