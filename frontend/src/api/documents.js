async function readJson(response) {
  const payload = await response.json().catch(() => ({}))
  if (!response.ok) {
    throw new Error(payload.detail || '请求失败。')
  }
  return payload
}

export async function fetchDocuments() {
  const response = await fetch('/api/documents')
  return readJson(response)
}

export async function uploadDocument(file) {
  const formData = new FormData()
  formData.append('file', file)

  const response = await fetch('/api/documents/upload', {
    method: 'POST',
    body: formData,
  })

  return readJson(response)
}

export async function deleteDocument(docId) {
  const response = await fetch(`/api/documents/${docId}`, {
    method: 'DELETE',
  })

  return readJson(response)
}

export async function runSearch(payload) {
  const response = await fetch('/api/search', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(payload),
  })

  return readJson(response)
}
