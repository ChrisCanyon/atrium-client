// Runs inside the consumer machine's OpenCode process.
const broker = process.env.ATRIUM_APP_BROKER_URL
const token = process.env.ATRIUM_APP_BROKER_TOKEN

async function request(path, method = "GET", value) {
  if (!broker || !token) throw new Error("Atrium simple-session policy is unavailable.")
  const response = await fetch(broker + path, {
    method,
    headers: {
      Authorization: "Bearer " + token,
      "Content-Type": "application/json",
    },
    body: value === undefined ? undefined : JSON.stringify(value),
  })
  const result = await response.json()
  if (!response.ok) throw new Error(result.error || "Session policy request failed.")
  return result
}

export default {
  id: "atrium.simple-session-policy",
  async setup(context) {
    await context.session.hook("context", async (event) => {
      if (event.agent !== "external-app") return
      const manifest = await request("/session/" + encodeURIComponent(event.sessionID))
      const allowed = new Set(manifest.names)
      for (const name of Object.keys(event.tools)) {
        if (!allowed.has(name)) delete event.tools[name]
      }
    })

    await context.session.hook("http.request", async (event) => {
      if (event.kind !== "primary" || event.model.providerID !== "atrium") return
      const manifest = await request("/session/" + encodeURIComponent(event.sessionID))
      const overrides = manifest.turn_options
      if (!overrides || Object.keys(overrides).length === 0) return
      const body = await event.request.clone().json()
      Object.assign(body, overrides)
      const headers = new Headers(event.request.headers)
      headers.delete("content-length")
      event.request = new Request(event.request.url, {
        method: event.request.method,
        headers,
        body: JSON.stringify(body),
        signal: event.request.signal,
      })
    })

    await context.tool.hook("execute.before", async (event) => {
      if (event.agent !== "external-app") return
      const manifest = await request("/session/" + encodeURIComponent(event.sessionID))
      if (!manifest.names.includes(event.tool)) {
        throw new Error("Tool is not enabled for this app session.")
      }
    })
  },
}
