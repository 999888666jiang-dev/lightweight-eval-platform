async function parseJsonResponse(response) {
  const contentType = response.headers.get('content-type') || ''
  if (!contentType.includes('application/json')) {
    if (!response.ok) {
      throw new Error('请求失败：HTTP ' + response.status)
    }
    return response
  }
  const body = await response.json()
  if (!response.ok || body.code !== 0) {
    throw new Error(body.message || '请求失败')
  }
  return body.data
}

async function request(path, options = {}) {
  const response = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  })
  return parseJsonResponse(response)
}

export function query(params) {
  const search = new URLSearchParams()
  Object.entries(params || {}).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') search.set(key, value)
  })
  const text = search.toString()
  return text ? '?' + text : ''
}

export const api = {
  get: (path) => request(path),
  post: (path, data) => request(path, { method: 'POST', body: data === undefined ? undefined : JSON.stringify(data) }),
  put: (path, data) => request(path, { method: 'PUT', body: JSON.stringify(data) }),
  patch: (path, data) => request(path, { method: 'PATCH', body: JSON.stringify(data) }),
  del: (path) => request(path, { method: 'DELETE' }),
}

export async function downloadFile(path, fallbackName) {
  const response = await fetch(path)
  if (!response.ok) {
    let message = '下载失败：HTTP ' + response.status
    try {
      const body = await response.json()
      if (body && body.message) message = body.message
    } catch (error) {
      // 非 JSON 错误体，保留 HTTP 文案
    }
    throw new Error(message)
  }
  const blob = await response.blob()
  const disposition = response.headers.get('content-disposition') || ''
  let filename = fallbackName
  const encoded = disposition.match(/filename\*=UTF-8''([^;]+)/i)
  if (encoded && encoded[1]) {
    try {
      filename = decodeURIComponent(encoded[1])
    } catch (error) {
      filename = fallbackName
    }
  } else {
    const plain = disposition.match(/filename="([^"]+)"/i)
    if (plain && plain[1]) filename = plain[1]
  }
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
  return filename
}

export function saveText(filename, text, mime) {
  const blob = new Blob([text], { type: mime || 'text/plain;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

export function fmt(value, digits = 2) {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'number') return value.toFixed(digits)
  return String(value)
}

export function fmtTime(value) {
  if (!value) return '—'
  return String(value).replace('T', ' ').slice(0, 19)
}
