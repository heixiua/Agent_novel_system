/**
 * HTTP surface of dsh-novel-studio.
 *
 * Connection mounts this Fetch route behind its Host/Origin and browser-session
 * checks, so the browser half never needs a bespoke RPC channel: it posts JSON
 * to a document-relative `api/novel-studio` URL.
 */
import { execFile } from 'node:child_process'

/** Absolute path Connection registers. */
export const API_PATH = '/api/novel-studio'

const MAX_BODY_BYTES = 256 * 1024

/**
 * @param {import('./service.js').NovelService} service
 * @param {{ log: (m: string, e?: unknown) => void }} deps
 */
export function createRoute(service, deps) {
  return {
    path: API_PATH,
    methods: ['GET', 'POST'],
    requestBody: 'buffered',
    fetch: request => handle(service, deps, request),
  }
}

async function handle(service, deps, request) {
  try {
    if (request.method === 'GET' || request.method === 'HEAD') {
      const url = new URL(request.url)
      const action = url.searchParams.get('action') ?? 'ping'
      const params = Object.fromEntries(url.searchParams.entries())
      // `await` is load-bearing: returning the promise unawaited lets every
      // rejection escape this try/catch and surface as an unhandled rejection
      // instead of a 400 the client can read.
      return await respond(service, deps, action, params)
    }
    if (request.method !== 'POST') {
      return json({ ok: false, error: 'method not allowed' }, 405)
    }
    const body = await readJsonBody(request)
    const action = typeof body?.action === 'string' ? body.action : 'ping'
    return await respond(service, deps, action, body ?? {})
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error)
    deps.log(`request failed: ${message}`, error)
    return json({ ok: false, error: message, code: error?.code }, 400)
  }
}

async function respond(service, deps, action, input) {
  const handlers = service.handlers()
  const handler = handlers[action]
  if (!handler) return json({ ok: false, error: `unknown action: ${action}` }, 400)
  const data = await handler(input)
  return json({ ok: true, data })
}

function json(payload, status = 200) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { 'content-type': 'application/json; charset=utf-8' },
  })
}

async function readJsonBody(request) {
  const text = await request.text()
  if (text.length > MAX_BODY_BYTES) throw new Error('请求体过大')
  if (!text) return {}
  try {
    return JSON.parse(text)
  } catch {
    throw new Error('请求体不是合法 JSON')
  }
}
