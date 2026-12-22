import { expect } from '@playwright/test'

export const PASSWORD = 'greenlogistics'

export async function signIn(page, email, password = PASSWORD) {
  await page.goto('/')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('button', { name: 'Sign out' })).toBeVisible()
}

export async function signOut(page) {
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()
}

// Fail a test on any script error; map tiles from the internet are allowed to fail offline
export function watchErrors(page) {
  const errors = []
  page.on('pageerror', e => errors.push(e.message))
  page.on('console', m => {
    if (m.type() === 'error' && !/Failed to load resource|ERR_TUNNEL|ERR_NAME|basemaps/i.test(m.text())) errors.push(m.text())
  })
  return errors
}
