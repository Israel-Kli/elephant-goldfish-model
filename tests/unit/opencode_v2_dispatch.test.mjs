// Copyright 2026 Google LLC.
// SPDX-License-Identifier: Apache-2.0

import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { fileURLToPath } from "node:url"
import test from "node:test"
import guard from "../../adapters/opencode/plugin/index.ts"

const persona = fileURLToPath(new URL("../../agents/style.md", import.meta.url))
const lines = readFileSync(persona, "utf8").trimEnd().split("\n").length

async function fixture() {
  const tool = {}, session = {}
  const options = { primary: "egm", bundle: process.cwd(), reviewers: { reviewer: persona }, agents: { reviewer: {} } }
  await guard.setup({
    options,
    location: { directory: process.cwd() },
    agent: { transform() {} }, permission: { hook() {} },
    tool: { hook(name, fn) { tool[name] = fn } },
    session: {
      hook(name, fn) { session[name] = fn }, get: async () => ({}),
      context: async () => [{ type: "assistant", content: [
        { type: "text", text: "Review complete" },
        { type: "tool", name: "read", state: { status: "completed", input: { path: persona },
          content: [{ type: "text", text: `Read file ${persona}, lines 1-${lines}` }] } },
      ] }],
    },
  })
  const parent = { agent: "egm", sessionID: "parent" }
  return {
    async start(id, status = "running") {
      const event = { ...parent, id, tool: "subagent", input: { agent: "reviewer", prompt: "EGM required reads:" } }
      await tool["execute.before"](event)
      const after = { ...event, status: "completed", result: { metadata: { sessionID: `ses_${id}`, status } } }
      await tool["execute.after"](after)
      return after.result
    },
    async finish(id, state = "completed") {
      const content = `<background-result kind="subagent" sessionID="ses_${id}" state="${state}">\nreview\n</background-result>`
      await session.context({ ...parent, messages: [{ role: "user", content }] })
    },
    write: (name) => tool["execute.before"]({ ...parent, tool: name }),
    // Both hooks start before either settles, as for parallel tool calls in one model turn.
    parallel(id, prompt = "EGM required reads:") {
      const dispatch = tool["execute.before"]({ ...parent, id, tool: "subagent", input: { agent: "reviewer", prompt } })
      return [dispatch, tool["execute.before"]({ ...parent, tool: "write" })]
    },
  }
}

for (const [first, last] of [["a", "b"], ["b", "a"]]) {
  test(`overlapping reviews, ${first} completes first`, async () => {
    const guard = await fixture()
    await guard.start("a")
    await guard.start("b")
    await guard.finish(first)
    await guard.finish(first)
    for (const tool of ["write", "edit"]) await assert.rejects(guard.write(tool), /reviewer is running/)
    await guard.finish(last)
    await guard.write("write")
  })
}

test("a sibling's success does not clear an incomplete review; a later retry can", async () => {
  const guard = await fixture()
  await guard.start("a")
  await guard.start("b")
  await guard.finish("a", "failed")
  await guard.finish("b")
  await assert.rejects(guard.write("write"), /reviewer is incomplete/)
  await guard.start("retry")
  await guard.finish("a", "failed")
  await guard.finish("retry")
  await guard.write("write")
})

test("a dispatch that does not return a running reviewer is incomplete", async () => {
  const guard = await fixture()
  const result = await guard.start("a", "completed")
  assert.match(result.content[0].text, /^EGM: incomplete review\. reviewer did not start as a background reviewer/)
  await assert.rejects(guard.write("write"), /reviewer is incomplete/)
})

test("a write sent in parallel with a dispatch is held", async () => {
  const guard = await fixture()
  const [dispatch, write] = guard.parallel("a")
  await assert.rejects(write, /reviewer is running/)
  await dispatch
})

test("a rejected dispatch leaves no hold", async () => {
  const guard = await fixture()
  const [dispatch, write] = guard.parallel("a", "EGM required reads:\n- /nonexistent/egm-required.md")
  await assert.rejects(dispatch, /required read is missing/)
  // The parallel write was held while the dispatch was being checked.
  await assert.rejects(write, /reviewer is running/)
  await guard.write("write")
})
