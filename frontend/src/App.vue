<script setup>
import { computed, onMounted, ref } from 'vue'
import {
  deleteDocument,
  fetchDocuments,
  runSearch,
  uploadDocument,
} from './api/documents'

const documents = ref([])
const selectedDocIds = ref([])
const loadingDocuments = ref(false)
const uploading = ref(false)
const searching = ref(false)
const deletingIds = ref([])
const appError = ref('')
const uploadFile = ref(null)
const question = ref('')
const fileInput = ref(null)
const chatHistory = ref([])

const selectedCountLabel = computed(() => {
  if (!documents.value.length) return '还没有文档'
  if (selectedDocIds.value.length === documents.value.length) return '当前检索范围：全部文档'
  if (!selectedDocIds.value.length) return '当前检索范围：未选择文档'
  return `当前检索范围：${selectedDocIds.value.length} 个文档`
})

const canSearch = computed(() => {
  return Boolean(question.value.trim() && selectedDocIds.value.length && !searching.value)
})

function syncSelection(nextDocuments, preserveSelection = true) {
  const nextIds = nextDocuments.map((item) => item.doc_id)

  if (!preserveSelection || !selectedDocIds.value.length) {
    selectedDocIds.value = nextIds
    return
  }

  const kept = selectedDocIds.value.filter((id) => nextIds.includes(id))
  selectedDocIds.value = kept.length ? kept : nextIds
}

async function loadDocuments({ preserveSelection = true } = {}) {
  loadingDocuments.value = true
  appError.value = ''

  try {
    const payload = await fetchDocuments()
    documents.value = payload.documents
    syncSelection(payload.documents, preserveSelection)
  } catch (error) {
    appError.value = error instanceof Error ? error.message : '文档列表加载失败。'
  } finally {
    loadingDocuments.value = false
  }
}

function onFileChange(event) {
  uploadFile.value = event.target.files?.[0] ?? null
}

async function submitUpload() {
  if (!uploadFile.value) {
    appError.value = '先选一个 PDF 或 Markdown 文档。'
    return
  }

  uploading.value = true
  appError.value = ''

  try {
    const uploaded = await uploadDocument(uploadFile.value)
    await loadDocuments({ preserveSelection: true })

    if (!selectedDocIds.value.includes(uploaded.doc_id)) {
      selectedDocIds.value = [uploaded.doc_id, ...selectedDocIds.value]
    }

    chatHistory.value.push({
      role: 'assistant',
      content: `已完成索引：${uploaded.original_name}\n现在可以直接开始提问。`,
      sources: [],
    })
  } catch (error) {
    appError.value = error instanceof Error ? error.message : '上传失败。'
  } finally {
    uploading.value = false
    uploadFile.value = null
    if (fileInput.value) {
      fileInput.value.value = ''
    }
  }
}

function isSelected(docId) {
  return selectedDocIds.value.includes(docId)
}

function toggleDocument(docId) {
  if (isSelected(docId)) {
    selectedDocIds.value = selectedDocIds.value.filter((id) => id !== docId)
    return
  }
  selectedDocIds.value = [...selectedDocIds.value, docId]
}

function toggleAllDocuments() {
  if (selectedDocIds.value.length === documents.value.length) {
    selectedDocIds.value = []
    return
  }
  selectedDocIds.value = documents.value.map((item) => item.doc_id)
}

function markDeleting(docId, active) {
  if (active) {
    deletingIds.value = [...deletingIds.value, docId]
    return
  }
  deletingIds.value = deletingIds.value.filter((id) => id !== docId)
}

function isDeleting(docId) {
  return deletingIds.value.includes(docId)
}

async function removeDocument(doc) {
  if (!window.confirm(`删除 ${doc.original_name} 以及它的索引？`)) {
    return
  }

  markDeleting(doc.doc_id, true)
  appError.value = ''

  try {
    await deleteDocument(doc.doc_id)
    await loadDocuments({ preserveSelection: true })
  } catch (error) {
    appError.value = error instanceof Error ? error.message : '删除失败。'
  } finally {
    markDeleting(doc.doc_id, false)
  }
}

function formatBytes(bytes) {
  if (!bytes) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB']
  let size = bytes
  let index = 0

  while (size >= 1024 && index < units.length - 1) {
    size /= 1024
    index += 1
  }

  return `${size.toFixed(size >= 10 || index === 0 ? 0 : 1)} ${units[index]}`
}

function describeDocument(doc) {
  if (doc.kind === 'pdf' && doc.page_count) {
    return `${doc.page_count} 页`
  }
  if (doc.kind === 'md' && doc.line_count) {
    return `${doc.line_count} 行`
  }
  return doc.kind.toUpperCase()
}

async function submitQuestion() {
  const prompt = question.value.trim()
  if (!prompt) return
  if (!selectedDocIds.value.length) {
    appError.value = '至少选择一个文档再检索。'
    return
  }

  appError.value = ''
  question.value = ''
  chatHistory.value.push({ role: 'user', content: prompt, sources: [] })
  searching.value = true

  try {
    const result = await runSearch({
      question: prompt,
      doc_ids: selectedDocIds.value,
      messages: chatHistory.value.map((message) => ({
        role: message.role,
        content: message.content,
      })),
    })

    chatHistory.value.push({
      role: 'assistant',
      content: result.answer,
      sources: result.sources ?? [],
      searchedDocuments: result.searched_documents ?? [],
    })
  } catch (error) {
    chatHistory.value.push({
      role: 'assistant',
      content: `搜索失败：${error instanceof Error ? error.message : '未知错误'}`,
      sources: [],
    })
  } finally {
    searching.value = false
  }
}

onMounted(() => {
  loadDocuments({ preserveSelection: false })
})
</script>

<template>
  <div class="min-h-screen px-4 py-5 sm:px-6 lg:px-8">
    <div class="mx-auto max-w-7xl space-y-6">
      <header
        class="overflow-hidden rounded-shell border border-white/80 bg-white/85 shadow-soft backdrop-blur"
      >
        <div
          class="grid gap-5 px-5 py-6 sm:px-8 sm:py-8 lg:grid-cols-[minmax(0,1.2fr)_minmax(260px,0.8fr)] lg:items-end"
        >
          <div class="space-y-3">
            <p class="text-[11px] font-medium uppercase tracking-[0.28em] text-muted">CodeIndex</p>
            <h1 class="max-w-3xl text-3xl font-slim tracking-calm text-ink sm:text-4xl">
              上传文档，交给 PageIndex 建树，再直接做 RAG 检索
            </h1>
            <p class="max-w-2xl text-sm leading-7 text-muted sm:text-[15px]">
              这次保留的是一套真正能用的文档问答流程：前端上传文件，后端按 PageIndex
              的树结构方法解析，再基于命中的章节和页码组织回答。
            </p>
          </div>

          <div class="grid gap-3 sm:grid-cols-2">
            <div class="rounded-[24px] border border-line bg-[#faf8f2] p-4 shadow-mist">
              <p class="text-[11px] uppercase tracking-[0.24em] text-muted">Supported</p>
              <p class="mt-2 text-xl font-slim text-ink">PDF / Markdown</p>
            </div>
            <div class="rounded-[24px] border border-line bg-[#f2f5ff] p-4 shadow-mist">
              <p class="text-[11px] uppercase tracking-[0.24em] text-muted">Workspace</p>
              <p class="mt-2 text-xl font-slim text-ink">{{ documents.length }} 个已索引文档</p>
            </div>
          </div>
        </div>
      </header>

      <div class="grid gap-6 xl:grid-cols-[360px_minmax(0,1fr)]">
        <aside class="space-y-5">
          <section class="rounded-shell border border-white/80 bg-white/88 p-5 shadow-soft">
            <div class="space-y-2">
              <p class="text-[11px] font-medium uppercase tracking-[0.24em] text-muted">Upload</p>
              <h2 class="text-2xl font-slim tracking-calm text-ink">上传并建立索引</h2>
              <p class="text-sm leading-7 text-muted">
                选择一个文档后，后端会同步完成存储和 PageIndex 索引。
              </p>
            </div>

            <div class="mt-5 rounded-[24px] border border-dashed border-line bg-canvas/70 p-4">
              <input
                ref="fileInput"
                accept=".pdf,.md,.markdown"
                class="block w-full text-sm text-muted file:mr-4 file:rounded-full file:border-0 file:bg-ink file:px-4 file:py-2 file:text-sm file:text-white hover:file:bg-[#262626]"
                type="file"
                @change="onFileChange"
              />
              <p class="mt-3 text-xs leading-6 text-muted">
                需要先配置 `OPENAI_API_KEY` 或 `DASHSCOPE_API_KEY`。
              </p>
            </div>

            <button
              :disabled="uploading"
              class="mt-4 inline-flex h-11 w-full items-center justify-center rounded-full bg-ink px-5 text-sm text-white transition hover:bg-[#262626] disabled:cursor-not-allowed disabled:bg-[#a8a8a4]"
              type="button"
              @click="submitUpload"
            >
              {{ uploading ? '正在索引中...' : '上传并开始索引' }}
            </button>
          </section>

          <section class="rounded-shell border border-white/80 bg-white/88 p-5 shadow-soft">
            <div class="flex items-center justify-between gap-3">
              <div>
                <p class="text-[11px] font-medium uppercase tracking-[0.24em] text-muted">Documents</p>
                <h2 class="mt-2 text-2xl font-slim tracking-calm text-ink">文档列表</h2>
              </div>
              <button
                :disabled="!documents.length"
                class="rounded-full border border-line px-3 py-2 text-xs text-muted transition hover:border-ink hover:text-ink disabled:cursor-not-allowed disabled:opacity-40"
                type="button"
                @click="toggleAllDocuments"
              >
                {{ selectedDocIds.length === documents.length ? '取消全选' : '全选' }}
              </button>
            </div>

            <p class="mt-3 text-sm text-muted">{{ selectedCountLabel }}</p>

            <div v-if="loadingDocuments" class="mt-5 text-sm text-muted">正在读取文档列表...</div>
            <div v-else-if="!documents.length" class="mt-5 rounded-[24px] bg-canvas/70 p-4 text-sm text-muted">
              还没有文档。先上传一个 PDF 或 Markdown 文件。
            </div>

            <div v-else class="mt-5 space-y-3">
              <article
                v-for="doc in documents"
                :key="doc.doc_id"
                :class="[
                  'rounded-[24px] border p-4 transition',
                  isSelected(doc.doc_id)
                    ? 'border-ink bg-[#f7f4ea] shadow-mist'
                    : 'border-line bg-white hover:border-ink/50',
                ]"
              >
                <div class="flex items-start justify-between gap-3">
                  <button
                    class="min-w-0 flex-1 text-left"
                    type="button"
                    @click="toggleDocument(doc.doc_id)"
                  >
                    <p class="truncate text-sm font-medium text-ink">{{ doc.original_name }}</p>
                    <p class="mt-2 text-xs text-muted">
                      {{ describeDocument(doc) }} · {{ formatBytes(doc.file_size) }}
                    </p>
                    <p v-if="doc.doc_description" class="mt-3 text-xs leading-6 text-muted">
                      {{ doc.doc_description }}
                    </p>
                  </button>

                  <button
                    :disabled="isDeleting(doc.doc_id)"
                    class="rounded-full border border-line px-3 py-2 text-xs text-muted transition hover:border-red-400 hover:text-red-500 disabled:cursor-not-allowed disabled:opacity-40"
                    type="button"
                    @click="removeDocument(doc)"
                  >
                    {{ isDeleting(doc.doc_id) ? '删除中...' : '删除' }}
                  </button>
                </div>
              </article>
            </div>
          </section>
        </aside>

        <section class="flex min-h-[720px] flex-col rounded-shell border border-white/80 bg-white/88 p-5 shadow-soft">
          <div class="flex flex-wrap items-start justify-between gap-4">
            <div class="space-y-2">
              <p class="text-[11px] font-medium uppercase tracking-[0.24em] text-muted">Search</p>
              <h2 class="text-2xl font-slim tracking-calm text-ink">RAG 问答工作台</h2>
              <p class="text-sm leading-7 text-muted">
                问题会先在 PageIndex 树上定位章节，再拉取相关页内容组织回答。
              </p>
            </div>

            <div class="rounded-full border border-line bg-canvas/70 px-4 py-2 text-xs text-muted">
              {{ selectedCountLabel }}
            </div>
          </div>

          <p v-if="appError" class="mt-4 rounded-[20px] border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-500">
            {{ appError }}
          </p>

          <div
            class="mt-5 flex-1 space-y-4 overflow-y-auto rounded-[28px] border border-line bg-[#fbfbf9] p-4 sm:p-5"
          >
            <div
              v-if="!chatHistory.length"
              class="flex h-full min-h-[320px] items-center justify-center rounded-[24px] border border-dashed border-line bg-white/75 p-6 text-center text-sm leading-7 text-muted"
            >
              上传文档后直接提问，例如“这份文档的核心结论是什么？”或者“第 3 章关于风险控制写了什么？”
            </div>

            <article
              v-for="(message, index) in chatHistory"
              :key="`${message.role}-${index}`"
              :class="[
                'max-w-4xl rounded-[24px] px-4 py-4 shadow-mist',
                message.role === 'user'
                  ? 'ml-auto border border-ink bg-ink text-white'
                  : 'border border-line bg-white text-ink',
              ]"
            >
              <p class="text-[11px] uppercase tracking-[0.24em] opacity-70">
                {{ message.role === 'user' ? 'You' : 'Assistant' }}
              </p>
              <pre class="mt-3 whitespace-pre-wrap break-words font-sans text-sm leading-7">{{ message.content }}</pre>

              <div
                v-if="message.searchedDocuments?.length"
                class="mt-4 rounded-[18px] bg-canvas/70 px-3 py-2 text-xs text-muted"
              >
                检索文档：{{ message.searchedDocuments.join('、') }}
              </div>

              <div v-if="message.sources?.length" class="mt-4 grid gap-2">
                <div
                  v-for="source in message.sources"
                  :key="`${source.doc_id}-${source.node_id}`"
                  class="rounded-[18px] border border-line bg-canvas/70 px-3 py-3 text-xs leading-6 text-muted"
                >
                  <p class="font-medium text-ink">{{ source.document_name }} · {{ source.locator }}</p>
                  <p>{{ source.title }}</p>
                </div>
              </div>
            </article>
          </div>

          <form class="mt-5 space-y-3" @submit.prevent="submitQuestion">
            <textarea
              v-model="question"
              :disabled="!documents.length || searching"
              class="min-h-[120px] w-full rounded-[28px] border border-line bg-[#fffefb] px-5 py-4 text-sm leading-7 text-ink outline-none transition placeholder:text-muted/80 focus:border-ink"
              placeholder="输入你的问题。比如：这份文档的关键结论是什么？"
            />
            <div class="flex flex-wrap items-center justify-between gap-3">
              <p class="text-xs text-muted">回答会尽量附上命中的章节与页码。</p>
              <button
                :disabled="!canSearch"
                class="inline-flex h-11 items-center justify-center rounded-full bg-[#d9a441] px-5 text-sm text-white transition hover:bg-[#c18b25] disabled:cursor-not-allowed disabled:bg-[#d6cab1]"
                type="submit"
              >
                {{ searching ? '检索中...' : '开始检索' }}
              </button>
            </div>
          </form>
        </section>
      </div>
    </div>
  </div>
</template>
