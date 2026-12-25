// WhatsApp wants the number with its country code and digits only: 012-345 6789 becomes 60123456789
export function whatsapp(phone, text) {
  const digits = String(phone).replace(/\D/g, '').replace(/^00/, '')
  return `https://wa.me/${digits.startsWith('0') ? `6${digits}` : digits}?text=${encodeURIComponent(text)}`
}
export const tel = (phone) => `tel:${String(phone).replace(/[^\d+]/g, '')}`
