// WhatsApp wants the number with its country code and digits only: 012-345 6789 becomes 60123456789
function international(phone) {
  const text = String(phone).replace(/\(0\)/g, '') // +60 (0)12-345 6789: the zero is only for calls inside the country
  const digits = text.replace(/\D/g, '').replace(/^00/, '')
  if (text.trim().startsWith('+') || digits.startsWith('60')) return digits.replace(/^600/, '60')
  return digits.startsWith('0') ? `6${digits}` : `60${digits}` // 12-345 6789: written without its zero
}
export const whatsapp = (phone, text) => `https://wa.me/${international(phone)}?text=${encodeURIComponent(text)}`
export const tel = (phone) => `tel:+${international(phone)}`
