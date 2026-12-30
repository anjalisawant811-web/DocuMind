import { readFileSync } from "node:fs";
import path from "node:path";
import { expect, test } from "@playwright/test";

// Expects live backend (:8000), Celery worker, Postgres/Redis, Ollama, and Vite (:5173).
const FIXTURE_PDF = path.resolve(__dirname, "fixtures", "e2e_sample.pdf");

test("full user journey: register -> upload PDF -> ready -> search -> RAG citation -> reload history -> delete", async ({
  page,
}) => {
  const uniqueEmail = `e2e.${Date.now()}@example.com`;
  const pdfBuffer = readFileSync(FIXTURE_PDF);

  await page.goto("/");

  // 1. Register a brand-new user account
  await page.getByRole("tab", { name: /^register$/i }).click();
  await page.getByLabel(/full name/i).fill("Playwright E2E");
  await page.getByLabel(/email address/i).fill(uniqueEmail);
  await page.getByLabel(/password/i).fill("PlaywrightPass123");
  await page.getByRole("button", { name: /create account/i }).click();

  await expect(page.getByText("Playwright E2E")).toBeVisible();
  await expect(page.getByRole("heading", { name: /^dashboard$/i })).toBeVisible();

  // 2. Upload real PDF via file input on Dashboard
  await page.locator('input[type="file"]').setInputFiles({
    name: "e2e_sample.pdf",
    mimeType: "application/pdf",
    buffer: pdfBuffer,
  });
  await expect(page.getByText(/accepted:\s*1/i)).toBeVisible();

  // 3. Open Documents page and wait for Celery + BGE embeddings to reach Ready
  await page.getByRole("button", { name: /^documents$/i }).click();
  await expect(page.getByText("e2e_sample.pdf")).toBeVisible();
  await expect(page.getByText(/^ready$/i).first()).toBeVisible({ timeout: 120_000 });

  // 4. Hybrid Search verifies real indexed content & opens PDF preview
  await page.getByRole("button", { name: /hybrid search/i }).click();
  await page.getByPlaceholder(/search concepts/i).fill("DOCU-E2E-774");
  await page.getByRole("button", { name: /^search$/i }).click();
  await expect(page.getByRole("button", { name: /open page 1/i })).toBeVisible();

  // 5. RAG Chat: create conversation, ask grounded question, verify citation pill
  await page.getByRole("button", { name: /rag chat/i }).click();
  await page.getByRole("button", { name: /start conversation/i }).click();
  await page.getByLabel(/e2e_sample\.pdf/i).check();
  await page.getByRole("button", { name: /create chat/i }).click();

  await page
    .getByPlaceholder(/ask a grounded question/i)
    .fill("What is the retention period for encrypted backups mentioned for DOCU-E2E-774?");
  await page.getByRole("button", { name: /send message/i }).click();

  await expect(page.getByText("Grounded")).toBeVisible({ timeout: 120_000 });
  await expect(page.getByText(/90/)).toBeVisible();
  await expect(page.getByRole("button", { name: /\[C1\].*p\.1/i })).toBeVisible();

  // 6. Reload page -> HttpOnly refresh cookie restores session & history persists
  await page.reload();
  await expect(page.getByText("Playwright E2E")).toBeVisible();
  await page.getByRole("button", { name: /rag chat/i }).click();
  await page.getByRole("button", { name: /^e2e_sample\.pdf/i }).click();
  await expect(page.getByText(/90/)).toBeVisible();

  // 7. Delete document cleanly through UI confirmation dialog
  page.on("dialog", (d) => void d.accept());
  await page.getByRole("button", { name: /^documents$/i }).click();
  await page.getByRole("button", { name: /delete e2e_sample\.pdf/i }).click();
  await expect(page.getByText(/no documents found/i)).toBeVisible();
});
