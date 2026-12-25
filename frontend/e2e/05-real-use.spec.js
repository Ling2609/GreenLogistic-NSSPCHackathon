// Setting up, planning ahead, and driving without signal. Runs after 04, when every earlier run is finished.
import { test, expect } from '@playwright/test'
import { signIn, signOut, watchErrors } from './helpers'

test.describe.configure({ mode: 'serial' })

const go = (page, name) => page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name, exact: true }).click()
const day = (ahead) => new Date(Date.now() + ahead * 86_400_000).toLocaleDateString('en-CA', { timeZone: 'Asia/Kuala_Lumpur' })

test('dispatcher adds a farm and a product, sets the supply and the diesel price', async ({ page }) => {
  const errors = watchErrors(page)
  await signIn(page, 'dispatcher@demo.local')
  await go(page, 'Setup')
  await page.getByRole('button', { name: 'Products', exact: true }).click()
  await page.getByLabel('Product name').fill('Broccoli')
  await page.getByLabel('Keeps cold for (hours)').fill('120')
  await page.getByLabel('Keeps without cooling for (hours)').fill('24')
  await page.getByRole('button', { name: 'Add product' }).click()
  await expect(page.getByRole('status')).toContainText('Added Broccoli')
  await page.getByRole('button', { name: 'Farms', exact: true }).click()
  await page.getByLabel('Farm name').fill('Kea Farm')
  await page.getByLabel('Latitude').fill('4.5')
  await page.getByLabel('Longitude').fill('101.41')
  await page.getByRole('button', { name: 'Add farm' }).click()
  await expect(page.getByRole('status')).toContainText('Added Kea Farm')
  await page.getByLabel('Farm', { exact: true }).selectOption({ label: 'Kea Farm' })
  await page.getByLabel('Broccoli').fill('300')
  await page.getByRole('button', { name: 'Save Broccoli' }).click()
  await expect(page.getByText('Kea Farm can send 300 boxes of Broccoli a day')).toBeVisible()
  await page.getByRole('button', { name: 'Vehicle costs' }).click()
  await page.getByLabel('RM a litre').fill('2.75')
  await page.getByRole('button', { name: 'Save price' }).click()
  await expect(page.getByRole('status')).toContainText('RM 2.75 a litre')
  expect(errors).toEqual([])
})

test('an order for tomorrow is changed, waits for its day, and is planned ahead', async ({ page }) => {
  const errors = watchErrors(page)
  page.on('dialog', d => d.accept())
  await signIn(page, 'dispatcher@demo.local')
  await go(page, 'Orders')
  await page.getByRole('combobox', { name: 'Customer' }).selectOption({ label: 'Bentong Fresh Market, Pahang' })
  await page.getByLabel('Product').selectOption({ label: 'Broccoli' })
  await page.getByLabel('Boxes').fill('30')
  await page.getByLabel('Delivery day').fill(day(1))
  await page.getByRole('button', { name: 'Add order' }).click()
  await expect(page.getByRole('status')).toContainText('for tomorrow')
  const row = page.locator('tbody tr', { hasText: 'Broccoli' })
  await row.getByRole('button', { name: 'Change' }).click()
  await page.getByLabel('Boxes').fill('45')
  await page.getByRole('button', { name: 'Save changes' }).click()
  await expect(page.getByRole('status')).toContainText('Order changed: 45 boxes of Broccoli')
  await expect(row).toContainText('45')
  await row.getByRole('button', { name: 'Confirm' }).click()
  await go(page, "Today's dispatch")
  await expect(page.getByText(/more for later days|for later days: pick a later day/)).toBeVisible()
  await page.getByLabel('Trucks leave on').fill(day(1))
  await page.getByRole('button', { name: /^Plan \d+ orders/ }).click()
  await expect(page.getByRole('status')).toContainText(/is ready for tomorrow/)
  await expect(page.getByRole('heading', { name: /, for tomorrow$/ })).toBeVisible()
  // Give every run to the demo driver's truck, for the next test
  await page.evaluate(async () => {
    const api = 'http://127.0.0.1:8765'
    const headers = { Authorization: `Bearer ${localStorage.getItem('gl-token')}`, 'Content-Type': 'application/json' }
    const get = async (p) => (await fetch(api + p, { headers })).json()
    const driver = (await get('/api/users')).find(u => u.email === 'driver@demo.local')
    for (const r of await get('/api/runs/open')) {
      const truck_id = `E2E ${r.id}`
      await fetch(`${api}/api/trucks`, { method: 'POST', headers, body: JSON.stringify({ truck_id, vehicle_type_id: r.vehicle_type_id, driver_id: driver.id }) })
      await fetch(`${api}/api/runs/${r.id}/truck`, { method: 'PUT', headers, body: JSON.stringify({ truck_id }) })
    }
  })
  expect(errors).toEqual([])
})

test('driver finishes a run without signal, and it is sent later', async ({ page, context }) => {
  page.on('dialog', d => d.accept()) // the run is for tomorrow, so the app asks before it starts
  await signIn(page, 'driver@demo.local')
  await expect(page.locator('.driver-run').first()).toBeVisible()
  await page.evaluate(() => navigator.serviceWorker.ready)
  await context.setOffline(true)
  await page.reload() // the app opens from the phone
  const cards = page.locator('.driver-run')
  await expect(cards.first()).toBeVisible()
  const code = (await cards.first().locator('h2').innerText()).split(' ')[0]
  const card = page.locator('.driver-run', { has: page.getByRole('heading', { name: new RegExp(`^${code} from`) }) })
  const stops = await card.locator('.driver-stops li').count()
  await card.getByRole('button', { name: 'Start this run' }).click()
  for (let i = 0; i < stops; i++) await card.locator('.driver-stops li.is-next').getByRole('button', { name: /^(Delivered|Picked up|Arrived)$/ }).click()
  await expect(page.getByText(`Run ${code} is finished.`)).toBeVisible()
  await expect(page.getByText(`${stops + 1} updates are saved on this phone`)).toBeVisible()
  await page.reload() // nothing is lost when the app is closed
  await expect(page.getByText(`${stops + 1} updates are saved on this phone`)).toBeVisible()
  await context.setOffline(false)
  await expect(page.getByText(/saved on this phone/)).toHaveCount(0)
  await expect.poll(() => page.evaluate(async (c) => {
    const headers = { Authorization: `Bearer ${localStorage.getItem('gl-token')}` }
    const runs = await (await fetch('http://127.0.0.1:8765/api/runs/mine', { headers })).json()
    return runs.find(r => r.run_code === c).status
  }, code)).toBe('COMPLETED')
  await signOut(page)
})

test.describe('phone', () => {
  test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true })
  test('order status and buttons are on the screen, and every page is in the menu', async ({ page }) => {
    await signIn(page, 'dispatcher@demo.local')
    await go(page, 'Orders')
    await page.getByRole('button', { name: /^All/ }).click()
    const row = page.locator('tbody tr').first()
    for (const part of [row.locator('.pill').first(), row.getByRole('button').first()]) {
      if (!await part.count()) continue
      const box = await part.boundingBox()
      expect(box.x + box.width).toBeLessThanOrEqual(390)
    }
    await page.getByRole('button', { name: 'More' }).click()
    await go(page, 'What-if')
    await expect(page.getByRole('heading', { name: 'What-if' })).toBeVisible()
    await expect(page.getByRole('link', { name: 'Accounts', exact: true })).toBeHidden()
  })
})
