// The parts of a day that go wrong, and the report at the end of it. Runs after 01-day, on the same plan.
import { test, expect } from '@playwright/test'
import { allSent, signIn, signOut, watchErrors } from './helpers'

test.describe.configure({ mode: 'serial' })

const go = (page, name) => page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name, exact: true }).click()

test('driver notes who received a stop and reports one that failed', async ({ page }) => {
  const errors = watchErrors(page)
  await signIn(page, 'driver@demo.local')
  const card = page.locator('.driver-run').first()
  await card.getByRole('button', { name: 'Start this run' }).click()
  const stops = await card.locator('.driver-stops li').count()
  const next = card.locator('.driver-stops li.is-next')
  if (stops > 1) {
    await next.getByText('Add who received it').click()
    await next.getByLabel('Received by').fill('Aminah')
    await next.getByRole('button', { name: 'Delivered to them' }).click()
    await expect(card.getByText('received by Aminah')).toBeVisible()
  }
  await next.getByText('report a problem').click()
  await next.getByLabel("Couldn't deliver").selectOption('Shop was closed')
  await next.getByRole('button', { name: 'Not delivered' }).click()
  if (stops > 2) await expect(card.getByText('Not delivered: Shop was closed')).toBeVisible()
  else await expect(page.getByText(/2 completed runs/)).toBeVisible()
  await allSent(page)
  expect(errors).toEqual([])
})

test('dispatcher sees the failed order, tries it again, and undoes the new plan', async ({ page }) => {
  const errors = watchErrors(page)
  page.on('dialog', d => d.accept())
  await signIn(page, 'dispatcher@demo.local')
  await expect(page.getByText(/couldn't be delivered/)).toBeVisible()
  await go(page, 'Orders')
  await page.getByRole('button', { name: /Needs attention/ }).click()
  const failed = page.locator('tbody tr', { hasText: 'Shop was closed' })
  const n = await failed.count()
  await failed.first().getByRole('button', { name: 'Try again' }).click()
  await expect(failed).toHaveCount(n - 1)
  await go(page, "Today's dispatch")
  await page.getByRole('button', { name: /^Plan 1 orders/ }).click()
  await expect(page.getByRole('status')).toContainText(/Plan 2 is ready/)
  await expect(page.getByRole('heading', { name: /^Plan 2/ })).toBeVisible()
  await expect(page.getByRole('heading', { name: /^Plan 1/ })).toBeVisible()
  await page.locator('.card', { has: page.getByRole('heading', { name: /^Plan 2/ }) }).getByRole('combobox', { name: /^Truck for run/ }).first().selectOption('')
  await expect(page.getByText(/run has no truck|runs have no truck/)).toBeVisible()
  await page.getByRole('button', { name: 'Undo plan' }).click()
  await expect(page.getByRole('status')).toContainText('Plan 2 is undone')
  await expect(page.getByText('1 confirmed order to plan')).toBeVisible()
  expect(errors).toEqual([])
})

test('trucks go out in turns until the plan is finished, and the report adds it up', async ({ page }) => {
  test.setTimeout(120_000)
  const errors = watchErrors(page)
  page.on('dialog', d => d.accept())
  await signIn(page, 'dispatcher@demo.local')
  await go(page, 'Reports')
  await expect(page.getByText(/plan is still under way/)).toBeVisible()
  await go(page, "Today's dispatch")
  const send = page.getByRole('button', { name: /^Send out all that can leave/ })
  await send.click()
  await expect(page.getByRole('status')).toContainText(/Sent out \d+ runs?\./)
  await expect(page.getByRole('status')).toContainText(/still out on run/)

  // Finish the rest through the API the page uses; one click per run would only repeat the check above
  await page.evaluate(async () => {
    const api = 'http://127.0.0.1:8765'
    const headers = { Authorization: `Bearer ${localStorage.getItem('gl-token')}`, 'Content-Type': 'application/json' }
    for (let i = 0; i < 60; i++) {
      const open = await (await fetch(`${api}/api/runs/open`, { headers })).json()
      if (!open.length) return
      for (const r of open.filter(x => x.status === 'DISPATCHED')) await fetch(`${api}/api/runs/${r.id}`, { method: 'PATCH', headers, body: '{"status":"COMPLETED"}' })
      await fetch(`${api}/api/dispatch/${open[0].plan_id}/send`, { method: 'POST', headers })
    }
  })
  await go(page, 'Reports')
  await expect(page.getByText('Boxes delivered')).toBeVisible()
  await expect(page.getByText(/less than direct shipping/).first()).toBeVisible()
  await expect(page.getByText('Mostly: Shop was closed')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Expected orders, next 7 days' })).toBeVisible()
  const saved = page.waitForEvent('download')
  await page.getByRole('button', { name: /Deliveries/ }).click()
  expect((await saved).suggestedFilename()).toBe('greenlogistics-deliveries.csv')
  await signOut(page)

  await signIn(page, 'buyer@demo.local')
  await page.getByRole('button', { name: /Delivered or cancelled/ }).click()
  await page.getByRole('button', { name: 'Order again' }).first().click()
  await expect(page.getByLabel('Boxes')).toBeFocused()
  await expect(page.getByLabel('Boxes')).not.toHaveValue('')
  expect(errors).toEqual([])
})
